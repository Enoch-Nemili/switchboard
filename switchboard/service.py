"""The real thing: an OpenAI-compatible front door that passes each request to one of several AI servers."""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import time
from collections import deque
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from .policies import POLICIES, Ask, Policy

CHARS, PER_TOKEN = 256, 4.0  # one block is 256 characters of prompt, about 64 tokens


def blocks(body: dict[str, Any]) -> tuple[tuple[int, ...], int]:
    """Fingerprints of the prompt so far, one every 256 characters. Equal numbers mean identical text up to there."""
    parts = [json.dumps(body.get("tools"), sort_keys=True)] if body.get("tools") else []
    for m in body.get("messages") or [{"role": "", "content": body.get("prompt", "")}]:
        c = m.get("content")
        parts.append(f"<{m.get('role')}>{c if isinstance(c, str) else json.dumps(c, sort_keys=True)}{json.dumps(m['tool_calls'], sort_keys=True) if m.get('tool_calls') else ''}")
    text = f"{body.get('model', '')}|" + "".join(parts)
    h, out = hashlib.blake2b(digest_size=8), []
    for i in range(0, len(text) - CHARS + 1, CHARS):  # a part-filled last block can't be reused, so it's left out
        h.update(text[i : i + CHARS].encode())
        out.append(int.from_bytes(h.digest(), "big"))
    return tuple(out), len(text)


def cached_tokens(d: dict[str, Any]) -> tuple[int | None, int | None]:
    """(already remembered, whole prompt) from a reply. llama.cpp and vLLM say it in different places."""
    t, u = d.get("timings") or {}, d.get("usage") or {}
    if "cache_n" in t:
        return int(t["cache_n"]), int(t["cache_n"]) + int(t.get("prompt_n", 0))
    c = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    return (None if c is None else int(c)), u.get("prompt_tokens")


class Router:
    def __init__(self, servers: list[str], policy: str = "Switchboard", wait: float = 600, sharing: int = 1) -> None:
        self.servers, self.name, self.wait = [s.rstrip("/") for s in servers], policy, wait
        self.up = [True] * len(servers)
        self.policy: Policy = POLICIES[policy](len(servers))
        if hasattr(self.policy, "greed"):
            self.policy.greed = float(sharing)
        self.policy.block, self.policy.slack, self.policy.learn_from = int(CHARS / PER_TOKEN), 0.15, 300
        self.ids, self.log = itertools.count(), deque[dict[str, Any]](maxlen=5000)
        self.http: ClientSession | None = None

    def app(self) -> web.Application:
        app = web.Application(client_max_size=64 * 1024**2)
        app.router.add_post("/v1/chat/completions", self.handle)
        app.router.add_post("/v1/completions", self.handle)
        app.router.add_get("/v1/models", self.models)
        app.router.add_get("/health", self.health)
        app.router.add_get("/stats", self.stats)
        app.cleanup_ctx.append(self.life)
        return app

    async def life(self, _: web.Application) -> Any:
        self.http = ClientSession(timeout=ClientTimeout(total=self.wait, sock_connect=3))
        nurse = asyncio.create_task(self.check())
        yield
        nurse.cancel()
        await self.http.close()

    async def check(self) -> None:
        """Brings a server back once it answers again."""
        assert self.http
        while True:
            for i, s in enumerate(self.servers):
                if not self.up[i]:
                    try:
                        async with self.http.get(f"{s}/health", timeout=ClientTimeout(total=2)) as r:
                            self.up[i] = r.status == 200
                    except (ClientError, TimeoutError, OSError):
                        pass
            await asyncio.sleep(1)

    def choose(self, a: Ask) -> int | None:
        live = [i for i, ok in enumerate(self.up) if ok]
        if not live:
            return None
        s = self.policy.pick(a, time.monotonic())
        if s in live:
            return s
        cost = getattr(self.policy, "cost", None)
        return min(live, key=lambda i: cost(a, i, time.monotonic()) if cost else self.policy.waiting[i] + self.policy.running[i])

    async def handle(self, req: web.Request) -> web.StreamResponse:
        assert self.http
        try:
            body = await req.json()
            prompt, chars = blocks(body)
        except (ValueError, AttributeError, TypeError):
            return web.json_response({"error": {"message": "The request body isn't valid.", "type": "invalid_request_error"}}, status=400)
        raw = body
        if body.get("stream"):  # ask for the totals at the end, which include how much was remembered
            raw = {**body, "stream_options": {**(body.get("stream_options") or {}), "include_usage": True}}
        a, arrived = Ask(next(self.ids), time.monotonic(), prompt, max(1, int(chars / PER_TOKEN)), 0), time.monotonic()
        for _ in range(len(self.servers)):
            s = self.choose(a)
            if s is None:
                break
            self.policy.sent(a, s, time.monotonic())
            begun = False
            out: web.StreamResponse | None = None
            try:
                async with self.http.post(self.servers[s] + req.path, json=raw) as r:
                    if r.status >= 500 or r.status == 429:
                        self.policy.lost(a, s, r.status not in (429, 503))
                        self.up[s] = self.up[s] and r.status in (429, 503)
                        if sum(self.up) and r.status != 429:
                            continue
                        return web.Response(status=r.status, body=await r.read(), content_type=r.content_type)
                    first, last, tail = 0.0, b"", b""
                    if body.get("stream") and r.status == 200:
                        out = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Server": str(s)})
                        async for chunk in r.content.iter_any():
                            if not begun:
                                begun, first = True, time.monotonic()
                                self.policy.started(a, s, first, None, first - arrived)
                                await out.prepare(req)
                            tail = (tail + chunk)[-8192:]
                            await out.write(chunk)
                        got = [x[6:] for x in tail.split(b"\n") if x.startswith(b"data: {")]
                        seen = [cached_tokens(json.loads(x)) for x in got if x.endswith(b"}")]
                        cached, total = next((c for c in reversed(seen) if c[0] is not None), (None, None))
                    else:
                        last = await r.read()
                        begun, first = True, time.monotonic()
                        self.policy.started(a, s, first, None, first - arrived)
                        try:
                            cached, total = cached_tokens(json.loads(last))
                        except ValueError:
                            cached, total = None, None
                    if cached is not None:
                        # Servers count real tokens. Turn that back into our 256-character blocks.
                        share = min(1.0, cached / total) if total else 0.0
                        self.policy.reported(a, s, int(share * chars / CHARS + 0.5) * self.policy.block)
                    self.log.append({"id": a.id, "server": s, "wait": first - arrived, "cached": cached, "tokens": total})
                    if out is not None:
                        await out.write_eof()
                        return out
                    return web.Response(status=r.status, body=last, content_type=r.content_type, headers={"X-Server": str(s)})
            except asyncio.CancelledError:  # the person gave up waiting
                if not begun:
                    self.policy.lost(a, s, False)
                raise
            except (ClientError, TimeoutError, OSError) as e:
                if begun:  # part of the answer has already gone out, so it can't be retried
                    if not isinstance(e, ConnectionResetError):
                        self.up[s] = False
                    raise
                self.policy.lost(a, s, True)
                self.up[s] = False
            finally:
                if begun:
                    self.policy.finished(a, s, time.monotonic())
        return web.json_response({"error": {"message": "None of the AI servers are answering.", "type": "server_error"}}, status=503)

    async def models(self, _: web.Request) -> web.Response:
        assert self.http
        for i, s in enumerate(self.servers):
            if self.up[i]:
                try:
                    async with self.http.get(f"{s}/v1/models", timeout=ClientTimeout(total=5)) as r:
                        return web.Response(status=r.status, body=await r.read(), content_type=r.content_type)
                except (ClientError, TimeoutError, OSError):
                    continue
        return web.json_response({"object": "list", "data": []}, status=503)

    async def health(self, _: web.Request) -> web.Response:
        return web.json_response({"up": self.up}, status=200 if any(self.up) else 503)

    async def stats(self, _: web.Request) -> web.Response:
        p = self.policy
        return web.json_response(
            {
                "policy": self.name,
                "up": self.up,
                "waiting": p.waiting,
                "running": p.running,
                "speed": getattr(p, "speed", None),
                "room": [b.room for b in getattr(p, "beliefs", [])],
                "log": list(self.log),
            }
        )
