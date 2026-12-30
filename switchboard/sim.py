"""Pretend servers, for replaying an hour of real traffic in seconds.

Each one reads prompts one at a time (that's most of the wait before a reply starts), skips whatever it
still remembers, and forgets the oldest text when it runs out of room. Writing the reply takes a share of
its attention, so a server with many replies in progress reads more slowly.
"""

from __future__ import annotations

import heapq
import json
from collections import OrderedDict, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .policies import BLOCK, AllSeeing, Ask, Policy


def load(path: Path, start: float = 0, end: float = 1e9, faster: float = 1.0) -> list[Ask]:
    """Real traffic from Mooncake (FAST '25). ``faster`` squeezes the same requests into less time."""
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    return [Ask(i, r["timestamp"] / 1000 / faster, tuple(r["hash_ids"]), r["input_length"], r["output_length"]) for i, r in enumerate(rows) if start <= r["timestamp"] / 1000 < end]


@dataclass
class Server:
    room: int = 800  # blocks it can remember: 800 is about 50 GB for an 8B model
    speed: float = 8000  # tokens read per second
    write: float = 40  # tokens written per second, for each reply
    drag: float = 0.01  # reading slows by this much for each reply being written
    memory: OrderedDict[int, None] = field(default_factory=OrderedDict)
    queue: deque[Ask] = field(default_factory=deque)
    reading: Ask | None = None
    writing: int = 0

    def has(self, prompt: Sequence[int]) -> int:
        n = 0
        for b in prompt:
            if b not in self.memory:
                break
            n += 1
        return n

    def will_have(self, prompt: Sequence[int]) -> int:
        """Counting what's about to be read as well."""
        coming = {b for a in (*self.queue, *([self.reading] if self.reading else [])) for b in a.prompt}
        n = 0
        for b in prompt:
            if b not in self.memory and b not in coming:
                break
            n += 1
        return n

    def keep(self, prompt: Sequence[int]) -> None:
        for b in reversed(prompt):
            self.memory[b] = None
            self.memory.move_to_end(b)
        while len(self.memory) > self.room:
            self.memory.popitem(last=False)


def run(asks: list[Ask], policy: Policy, servers: list[Server], crash: tuple[float, int] | None = None) -> dict[str, np.ndarray]:
    if isinstance(policy, AllSeeing):
        policy.look = lambda s, prompt: servers[s].will_have(prompt)
    events: list[tuple[float, int, str, Any]] = []
    tick = 0

    def add(t: float, kind: str, what: Any) -> None:
        nonlocal tick
        tick += 1
        heapq.heappush(events, (t, tick, kind, what))

    for a in asks:
        add(a.t, "ask", a)
    if crash:
        add(crash[0], "crash", crash[1])
    wait, skipped, where = {}, {}, {}
    cached: dict[int, int] = {}

    def begin(s: int, now: float) -> None:
        v = servers[s]
        if v.reading or not v.queue:
            return
        a = v.reading = v.queue.popleft()
        cached[a.id] = min(v.has(a.prompt) * BLOCK, a.tokens - 1)  # always reads at least one token
        add(now + (a.tokens - cached[a.id]) / (v.speed / (1 + v.drag * v.writing)), "started", (a, s))

    while events:
        now, _, kind, what = heapq.heappop(events)
        if kind == "ask":
            s = policy.pick(what, now)
            policy.sent(what, s, now)
            where[what.id] = s
            servers[s].queue.append(what)
            begin(s, now)
        elif kind == "started":
            a, s = what
            v = servers[s]
            v.reading, v.writing = None, v.writing + 1
            v.keep(a.prompt)
            wait[a.id], skipped[a.id] = now - a.t, cached[a.id]
            policy.started(a, s, now, cached[a.id], now - a.t)
            add(now + a.reply / v.write, "finished", (a, s))
            begin(s, now)
        elif kind == "finished":
            a, s = what
            servers[s].writing -= 1
            policy.finished(a, s, now)
        else:  # the server restarts and has forgotten everything; the router isn't told
            servers[what].memory.clear()
    ids = [a.id for a in asks]
    return {
        "wait": np.array([wait[i] for i in ids]),
        "skipped": np.array([skipped[i] for i in ids]),
        "tokens": np.array([a.tokens for a in asks]),
        "where": np.array([where[i] for i in ids]),
        "t": np.array([a.t for a in asks]),
    }


def score(r: dict[str, np.ndarray], promise: float = 2.0) -> dict[str, float]:
    w = r["wait"]
    return {
        "half": float(np.median(w)),
        "p90": float(np.percentile(w, 90)),
        "p99": float(np.percentile(w, 99)),
        "on_time": float((w <= promise).mean()),
        "skipped": float(r["skipped"].sum() / r["tokens"].sum()),
    }
