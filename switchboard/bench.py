"""The same chats through real AI servers, once for each way of routing. Measures the wait for the first word."""

from __future__ import annotations

import asyncio
import json
import random
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import ClientSession, ClientTimeout, web

from .pretend import Pretend
from .service import Router

WAYS = ["least busy", "cache first", "Switchboard"]
PACES = {"calm": 2.0, "busy": 0.6}  # seconds between new chats
# The first three were written before the second run on a Mac, the last before the third. See the README.
# All three servers share one chip here, so a tie with "cache first" is the best Switchboard can hope for.
RULE = [
    ("Nothing breaks", "no failed requests"),
    ("Much better than ignoring memory", "slowest 1 in 10 at least 30% shorter than least busy, at both paces"),
    ("Keeps up with the usual recipe", "slowest 1 in 10 no more than 15% longer than cache first, at both paces"),
    ("No false alarms about memory", "at most 2 of its 24 guesses under 150 blocks (it was 18 of 24 in the second run)"),
]
FACTS = [
    "account",
    "card",
    "payment",
    "branch",
    "travel",
    "refund",
    "limit",
    "statement",
    "transfer",
    "fee",
    "savings",
    "loan",
    "address",
    "security",
    "password",
    "balance",
    "dispute",
    "merchant",
    "receipt",
    "deposit",
]
ASKS = [
    "What should I check first?",
    "Can you put that more simply?",
    "What happens if I do nothing?",
    "Is there a deadline?",
    "What do you need from me?",
    "Give me one example.",
    "Who should I call?",
]


def handbook(rng: random.Random, lines: int) -> str:
    """Long made-up instructions, like the ones real assistants carry around on every request."""
    return "\n".join(
        f"Rule {i + 1}. When a customer mentions their {rng.choice(FACTS)}, check the {rng.choice(FACTS)} and the {rng.choice(FACTS)} before you discuss the {rng.choice(FACTS)}. Note {rng.randint(1000, 9999)} applies."
        for i in range(lines)
    )


def chats(seed: int, n: int, turns: int, every: float) -> list[dict[str, Any]]:
    """Four assistants with their own handbooks, and people who arrive at random and come back a few times."""
    rng, t, out = random.Random(seed), 0.0, []
    books = [handbook(rng, k) for k in (30, 30, 45, 20)]
    for i in range(n):
        t += rng.expovariate(1 / every)
        book = rng.choices(books, (4, 3, 2, 1))[0]
        story = f"Chat {seed}-{i}. " + " ".join(rng.choice(FACTS) for _ in range(rng.randint(30, 260)))
        out.append(
            {
                "at": t,
                "system": "You are a helpful bank assistant. Answer in one short sentence.\n" + book,
                "first": f"{story}\n{rng.choice(ASKS)}",
                "next": [rng.choice(ASKS) for _ in range(rng.randint(1, turns) - 1)],
                "think": [rng.expovariate(1 / 4) for _ in range(turns)],
            }
        )
    return out


async def talk(http: ClientSession, url: str, c: dict[str, Any], t0: float, out: list[dict[str, Any]]) -> None:
    await asyncio.sleep(max(0, t0 + c["at"] - time.monotonic()))
    said = [{"role": "system", "content": c["system"]}, {"role": "user", "content": c["first"]}]
    for i, more in enumerate([*c["next"], None]):
        sent, first, reply = time.monotonic(), None, ""
        async with http.post(url + "/v1/chat/completions", json={"model": "local", "messages": said, "stream": True, "max_tokens": 40, "temperature": 0, "seed": 1}) as r:
            if r.status != 200:
                out.append({"error": (await r.text())[:200]})
                return
            async for line in r.content:
                if line.startswith(b"data: {"):
                    d = json.loads(line[6:])
                    word = ((d.get("choices") or [{}])[0].get("delta") or {}).get("content")
                    if word:
                        first = first or time.monotonic()
                        reply += word
        out.append({"turn": i, "wait": (first or time.monotonic()) - sent, "server": r.headers.get("X-Server")})
        if more is None:
            return
        said += [{"role": "assistant", "content": reply}, {"role": "user", "content": more}]
        await asyncio.sleep(c["think"][i])


async def serve(app: web.Application, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner


async def once(way: str, seed: int, servers: int, model: str | None, folder: Path, n: int, turns: int, pace: str) -> dict[str, Any]:
    """Fresh servers with empty memories, one way of routing, one set of chats."""
    ports, procs, runners = [8461 + i for i in range(servers)], [], []
    try:
        for p in ports:
            if model:
                log = (folder / f"server-{p}.log").open("w")
                cmd = ["llama-server", "-hf", model, "--port", str(p), "--host", "127.0.0.1", "-np", "2", "-c", "16384", "--cache-ram", "512", "-ngl", "99", "--no-webui"]
                procs.append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT))
            else:
                runners.append(await serve(Pretend(room=400, speed=30_000).app(), p))
        async with ClientSession(timeout=ClientTimeout(total=600)) as http:
            await ready(http, ports, procs, folder)
            router = Router([f"http://127.0.0.1:{p}" for p in ports], way, sharing=servers)
            runners.append(await serve(router.app(), 8460))
            # Warm the engines up on text nobody will ask for again.
            for p in ports:
                async with http.post(f"http://127.0.0.1:{p}/v1/chat/completions", json={"model": "local", "messages": [{"role": "user", "content": f"warm up {p}"}], "max_tokens": 4}) as r:
                    await r.read()
            rows: list[dict[str, Any]] = []
            t0 = time.monotonic()
            await asyncio.gather(*[talk(http, "http://127.0.0.1:8460", c, t0, rows) for c in chats(seed, n, turns, PACES[pace])])
            log_rows = [r for r in router.log if r["cached"] is not None and r["tokens"]]
        bad = [r for r in rows if "error" in r]
        waits = [r["wait"] for r in rows if "wait" in r]
        return {
            "way": way,
            "pace": pace,
            "seed": seed,
            "waits": waits,
            "errors": len(bad),
            "first_error": bad[0]["error"] if bad else "",
            "read": sum(r["tokens"] - r["cached"] for r in log_rows),
            "tokens": sum(r["tokens"] for r in log_rows),
            "seconds": time.monotonic() - t0,
            "learned_speed": getattr(router.policy, "speed", None),
            "learned_room": [b.room for b in getattr(router.policy, "beliefs", [])],
        }
    finally:
        for runner in reversed(runners):
            await runner.cleanup()
        for q in procs:
            q.terminate()
        for q in procs:
            try:
                q.wait(10)
            except subprocess.TimeoutExpired:
                q.kill()


async def ready(http: ClientSession, ports: list[int], procs: list[Any], folder: Path) -> None:
    for p in ports:
        for _ in range(1800):
            if any(q.poll() is not None for q in procs):
                tail = (folder / f"server-{ports[0]}.log").read_text()[-1500:]
                raise RuntimeError(f"An AI server stopped while starting. The end of its log:\n{tail}")
            try:
                async with http.get(f"http://127.0.0.1:{p}/health", timeout=ClientTimeout(total=2)) as r:
                    if r.status == 200:
                        break
            except (OSError, TimeoutError, Exception):  # noqa: B014
                pass
            await asyncio.sleep(0.5)
        else:
            raise RuntimeError(f"The AI server on port {p} never became ready.")


def pool(runs: list[dict[str, Any]], pace: str, way: str) -> tuple[float, float, float]:
    mine = [r for r in runs if r["way"] == way and r["pace"] == pace]
    w = [x for r in mine for x in r["waits"]]
    return float(np.median(w)), float(np.percentile(w, 90)), sum(r["read"] for r in mine) / max(1, sum(r["tokens"] for r in mine))


def summary(runs: list[dict[str, Any]]) -> str:
    lines = []
    for pace in PACES:
        lines += [
            f"**{pace.capitalize()}: a new chat about every {PACES[pace]:.1f} seconds**",
            "",
            "| | Usual wait for the first word | Slowest 1 in 10 | Each round | Prompt text it had to read |",
            "|---|---|---|---|---|",
        ]
        for way in WAYS:
            half, slow, read = pool(runs, pace, way)
            each = ", ".join(f"{np.percentile(r['waits'], 90):.2f}" for r in sorted(runs, key=lambda r: r["seed"]) if r["way"] == way and r["pace"] == pace)
            lines.append(f"| {way} | {half:.2f} s | {slow:.2f} s | {each} | {100 * read:.0f}% |")
        lines.append("")
    p = {pace: {way: pool(runs, pace, way)[1] for way in WAYS} for pace in PACES}
    errors = sum(r["errors"] for r in runs)
    less, usual = [1 - v["Switchboard"] / v["least busy"] for v in p.values()], [v["Switchboard"] / v["cache first"] - 1 for v in p.values()]
    said = lambda v: " calm, ".join(f"{100 * x:+.0f}%" for x in v) + " busy"  # noqa: E731
    checks = [(errors == 0, f"{errors} failed"), (min(less) >= 0.3, f"shorter by {said(less)}"), (max(usual) <= 0.15, f"longer by {said(usual)}")]
    rooms = [x for q in runs if q["way"] == "Switchboard" for x in q.get("learned_room", [])]
    low = sum(x < 150 for x in rooms)
    checks.append((low <= 2, f"{low} of {len(rooms)}"))
    lines += [f"- {'PASS' if ok else 'FAIL'}: {name} ({why})" for (name, _), (ok, why) in zip(RULE, checks, strict=True)]
    return "\n".join(lines)


async def bench(model: str | None, folder: Path, rounds: int, servers: int = 3, n: int = 30, turns: int = 6) -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    runs = []
    for k in range(rounds):
        for pace in PACES:
            for way in WAYS[k % 3 :] + WAYS[: k % 3]:  # a different order each round, in case the laptop warms up
                r = await once(way, 200 + k, servers, model, folder, n, turns, pace)
                runs.append(r)
                print(
                    f"  round {k + 1} {pace}, {way}: usual {np.median(r['waits']):.2f} s, slowest 1 in 10 {np.percentile(r['waits'], 90):.2f} s, read {100 * r['read'] / max(1, r['tokens']):.0f}% ({r['seconds']:.0f} s)"
                    + (f", {r['errors']} errors: {r['first_error']}" if r["errors"] else ""),
                    flush=True,
                )
                (folder / "runs.json").write_text(json.dumps(runs))
    return runs
