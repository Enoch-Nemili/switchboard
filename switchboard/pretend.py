"""A pretend AI server that speaks the same language as llama.cpp, for tests. It reads slowly and forgets."""

from __future__ import annotations

import asyncio
import json
import re
from collections import OrderedDict
from typing import Any

from aiohttp import web

from .service import CHARS, blocks


def tokens(text: str) -> int:
    """Roughly how a real model splits text: a word, a digit or a mark each count as one."""
    return len(re.findall(r"\d|[A-Za-z]+|[^\sA-Za-z\d]", text))


class Pretend:
    def __init__(self, room: int = 200, speed: float = 20_000, words: int = 5) -> None:
        self.room, self.speed, self.words = room, speed, words
        self.memory: OrderedDict[int, None] = OrderedDict()
        self.turn = asyncio.Lock()
        self.served, self.fail = 0, 0

    async def chat(self, req: web.Request) -> web.StreamResponse:
        if self.fail:
            return web.json_response({"error": "broken"}, status=self.fail)
        body: dict[str, Any] = await req.json()
        prompt, _ = blocks(body)
        text = f"{body.get('model', '')}|" + "".join(f"<{m['role']}>{m['content']}" for m in body["messages"])
        async with self.turn:
            n = 0
            while n < len(prompt) and prompt[n] in self.memory:
                n += 1
            total = tokens(text) + 5 * len(body["messages"])
            cached = min(tokens(text[: n * CHARS]), total - 1)
            await asyncio.sleep((total - cached) / self.speed)
            for b in reversed(prompt):
                self.memory[b] = None
                self.memory.move_to_end(b)
            while len(self.memory) > self.room:
                self.memory.popitem(last=False)
        self.served += 1
        end = {"timings": {"cache_n": cached, "prompt_n": total - cached}, "usage": {"prompt_tokens": total}}
        if not body.get("stream"):
            return web.json_response({"choices": [{"message": {"role": "assistant", "content": "ok"}}], **end})
        out = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await out.prepare(req)
        for i in range(self.words):
            await out.write(b"data: " + json.dumps({"choices": [{"delta": {"content": f"w{i} "}}]}).encode() + b"\n\n")
            await asyncio.sleep(0.002)
        await out.write(b"data: " + json.dumps({"choices": [], **end}).encode() + b"\n\ndata: [DONE]\n\n")
        await out.write_eof()
        return out

    async def health(self, _: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self.chat)
        app.router.add_get("/health", self.health)
        return app
