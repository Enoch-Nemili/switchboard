"""Pretend servers that share one chip, like three on a laptop. Reading on one slows the others down."""

from __future__ import annotations

import heapq
from collections import deque
from typing import Any

import numpy as np

from .bench import chats
from .policies import Ask, Policy
from .pretend import tokens
from .service import CHARS, PER_TOKEN, blocks
from .sim import Server

STEP = 0.004


def replay(
    policy: Policy, seed: int, n: int = 30, turns: int = 6, every: float = 2.0, servers: int = 3, speed: float = 2300, room: int = 310, own_chip: bool = False, reply: float = 0.45, slack: float = 0.15
) -> dict[str, Any]:
    policy.block, policy.slack, policy.learn_from = int(CHARS / PER_TOKEN), slack, 300
    v = [Server(room=room) for _ in range(servers)]
    todo: list[tuple[float, int, dict[str, Any], int, list[dict[str, str]]]] = []
    for i, c in enumerate(chats(seed, n, turns, every)):
        heapq.heappush(todo, (c["at"], i, c, 0, [{"role": "system", "content": c["system"]}, {"role": "user", "content": c["first"]}]))
    queue: list[deque[Any]] = [deque() for _ in v]
    busy: list[list[Any]] = [[] for _ in v]  # up to two at once on each server
    ends: list[tuple[float, int, Any, int]] = []
    now, k, waits, read, total = 0.0, 0, [], 0, 0
    while todo or ends or any(queue) or any(busy):
        while todo and todo[0][0] <= now:
            _, i, c, turn, said = heapq.heappop(todo)
            prompt, chars = blocks({"model": "local", "messages": said})
            a = Ask(k, now, prompt, int(chars / PER_TOKEN), 40)
            k += 1
            s = policy.pick(a, now)
            policy.sent(a, s, now)
            queue[s].append((a, i, c, turn, said))
        for s, q in enumerate(queue):
            while q and len(busy[s]) < 2:
                job = q.popleft()
                a = job[0]
                got = min(v[s].has(a.prompt) * policy.block, a.tokens - 1)
                busy[s].append([a.tokens - got, got, job])
        active = sum(len(b) for b in busy)
        for s, b in enumerate(busy):
            share = len(b) if own_chip else active
            for x in list(b):
                x[0] -= speed * STEP / share
                if x[0] <= 0:
                    b.remove(x)
                    a, i, c, turn, said = x[2]
                    v[s].keep(a.prompt)
                    waits.append(now - a.t)
                    read, total = read + a.tokens - x[1], total + a.tokens
                    policy.started(a, s, now, None, now - a.t)
                    # The server counts tokens. The router turns that back into its own blocks, imperfectly.
                    text = "local|" + "".join(f"<{m['role']}>{m['content']}" for m in said)
                    had = tokens(text[: x[1] // policy.block * CHARS]) / (tokens(text) + 5 * len(said))
                    policy.reported(a, s, int(had * len(text) / CHARS + 0.5) * policy.block)
                    heapq.heappush(ends, (now + reply, a.id, x[2], s))
        while ends and ends[0][0] <= now:
            _, _, (a, i, c, turn, said), s = heapq.heappop(ends)
            policy.finished(a, s, now)
            if turn < len(c["next"]):
                more = [*said, {"role": "assistant", "content": "All right, that is fine. " * 6}, {"role": "user", "content": c["next"][turn]}]
                heapq.heappush(todo, (now + c["think"][turn], i, c, turn + 1, more))
        now += STEP
    return {"half": float(np.median(waits)), "p90": float(np.percentile(waits, 90)), "read": read / total, "room": [round(b.room) for b in getattr(policy, "beliefs", [])]}
