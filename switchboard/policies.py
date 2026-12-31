"""Ways to choose a server. Each sees only what a real router would: what it sent, and what came back."""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .beliefs import Belief

BLOCK = 512


@dataclass
class Ask:
    id: int
    t: float  # seconds
    prompt: tuple[int, ...]  # one number per 512 tokens; the same number means the same text so far
    tokens: int
    reply: int


class Policy:
    """Round robin: take turns."""

    block = BLOCK  # tokens in one block of a prompt
    slack = 0.0  # how far off a server's count may be before we believe it has forgotten something
    learn_from = 2 * BLOCK  # shortest read, in tokens, that says anything about speed

    def __init__(self, n: int, seed: int = 0) -> None:
        self.n, self.turn, self.rng = n, 0, random.Random(seed)
        self.waiting = [0] * n  # requests sent that haven't started replying
        self.running = [0] * n

    def pick(self, a: Ask, now: float) -> int:
        self.turn += 1
        return self.turn % self.n

    def sent(self, a: Ask, s: int, now: float) -> None:
        self.waiting[s] += 1

    def started(self, a: Ask, s: int, now: float, cached: int | None, wait: float) -> None:
        """First word came back. ``cached`` is how many tokens the server said it already had, if it has said yet."""
        self.waiting[s] -= 1
        self.running[s] += 1

    def reported(self, a: Ask, s: int, cached: int) -> None:
        """Some servers only say how much they had cached at the end of the reply."""

    def lost(self, a: Ask, s: int, down: bool) -> None:
        """The request never got a reply from this server."""
        self.waiting[s] -= 1

    def finished(self, a: Ask, s: int, now: float) -> None:
        self.running[s] -= 1


class LeastBusy(Policy):
    """Whichever server has the fewest requests in progress."""

    def pick(self, a: Ask, now: float) -> int:
        return min(range(self.n), key=lambda s: (self.waiting[s] + self.running[s], self.rng.random()))


class Sticky(Policy):
    """The same opening text always goes to the same server."""

    def pick(self, a: Ask, now: float) -> int:
        return hash(a.prompt[:4]) % self.n


class CacheFirst(Policy):
    """The usual cache-aware recipe: best match wins, unless the servers get too uneven.

    Its settings were tuned on the same practice traffic as Switchboard, over 48 combinations.
    """

    def __init__(self, n: int, seed: int = 0, room: float = 1e9, match: float = 0.1, gap: int = 16, ratio: float = 1.1) -> None:
        super().__init__(n, seed)
        self.beliefs = [Belief(room) for _ in range(n)]
        self.match, self.gap, self.ratio = match, gap, ratio

    def pick(self, a: Ask, now: float) -> int:
        load = [self.waiting[s] + self.running[s] for s in range(self.n)]
        if max(load) - min(load) > self.gap and max(load) > self.ratio * min(load):
            return load.index(min(load))
        got = [b.remembers(a.prompt) for b in self.beliefs]
        if max(got) >= self.match * len(a.prompt):
            return got.index(max(got))
        return min(range(self.n), key=lambda s: len(self.beliefs[s].blocks))

    def sent(self, a: Ask, s: int, now: float) -> None:
        super().sent(a, s, now)
        self.beliefs[s].sent(a.prompt)


class Switchboard(Policy):
    """Guesses how long each server would take to start replying, and picks the shortest.

    That's the reading work already queued there, plus the part of this prompt it would have to read,
    divided by how fast that server reads. It learns how much each one remembers, and how fast it is.

    ``greed`` is how strongly it avoids reading things again. Leave it at 1 when every server has its own chip.
    When several share one, use that number, because each extra token read slows all of them down.
    """

    def __init__(self, n: int, seed: int = 0, room: float = 4000, speed: float = 5000, learn: bool = True, greed: float = 1.0) -> None:
        super().__init__(n, seed)
        self.beliefs = [Belief(room) for _ in range(n)]
        self.speed = [speed] * n
        self.typical, self.timed = speed, 0  # tokens a second across all servers, and how many readings that's from
        self.pace = [1.0] * n  # each server compared with typical
        self.queue: list[dict[int, int]] = [{} for _ in range(n)]  # request -> tokens still to read
        self.expected: dict[int, tuple[int, list[int], float]] = {}
        self.free = [0.0] * n  # when each server last had something finish
        self.learn, self.greed = learn, greed

    def cost(self, a: Ask, s: int, now: float) -> float:
        new = max(1, a.tokens - self.beliefs[s].remembers(a.prompt) * self.block)
        return (sum(self.queue[s].values()) + self.greed * new) / self.speed[s]

    def pick(self, a: Ask, now: float) -> int:
        costs = [self.cost(a, s, now) for s in range(self.n)]
        best = min(costs)
        close = [s for s in range(self.n) if costs[s] <= best * 1.02 + 1e-3]
        return min(close, key=lambda s: (self.running[s], len(self.beliefs[s].blocks)))

    def sent(self, a: Ask, s: int, now: float) -> None:
        super().sent(a, s, now)
        b = self.beliefs[s]
        got = b.remembers(a.prompt)
        self.expected[a.id] = (got, b.ages(a.prompt), now)
        self.queue[s][a.id] = max(1, a.tokens - got * self.block)
        b.sent(a.prompt)

    def started(self, a: Ask, s: int, now: float, cached: int | None, wait: float) -> None:
        super().started(a, s, now, cached, wait)
        self.queue[s].pop(a.id, None)
        got, _, when = self.expected[a.id]
        self.beliefs[s].read(a.prompt)
        if self.learn:
            read = a.tokens - (got * self.block if cached is None else cached)
            took = now - max(when, self.free[s])  # it read for this long, once its turn came
            if read > self.learn_from and took > 0.01:
                # Learned together first. Otherwise the first server timed looks faster than the untried ones and gets all the work.
                self.timed += 1
                self.typical += max(0.05, 1 / self.timed) * (read / took - self.typical)
                self.pace[s] += 0.05 * (read / took / self.typical - self.pace[s])
                self.speed = [self.typical * p for p in self.pace]
        self.free[s] = now
        if cached is not None:
            self.reported(a, s, cached)

    def reported(self, a: Ask, s: int, cached: int) -> None:
        if a.id in self.expected:
            _, ages, _ = self.expected.pop(a.id)
            if self.learn:
                self.beliefs[s].told(ages, cached // self.block, self.slack)

    def finished(self, a: Ask, s: int, now: float) -> None:
        super().finished(a, s, now)
        self.expected.pop(a.id, None)

    def lost(self, a: Ask, s: int, down: bool) -> None:
        super().lost(a, s, down)
        self.queue[s].pop(a.id, None)
        self.expected.pop(a.id, None)
        if down:
            self.beliefs[s].forget()


class LeastWork(Switchboard):
    """Switchboard with no idea what anyone remembers. Shows how much of the gain is just counting work properly."""

    def cost(self, a: Ask, s: int, now: float) -> float:
        return sum(self.queue[s].values()) / self.speed[s]


class AllSeeing(Switchboard):
    """The same choice, but told exactly what every server holds. Not possible with most servers; shows the ceiling."""

    look: Callable[[int, Sequence[int]], int]

    def cost(self, a: Ask, s: int, now: float) -> float:
        new = max(1, a.tokens - self.look(s, a.prompt) * self.block)
        return (sum(self.queue[s].values()) + new) / self.speed[s]


POLICIES: dict[str, Any] = {"take turns": Policy, "least busy": LeastBusy, "sticky": Sticky, "cache first": CacheFirst, "least work": LeastWork, "Switchboard": Switchboard, "all-seeing": AllSeeing}
