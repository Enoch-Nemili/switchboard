"""What the router thinks each server remembers.

Servers keep recently read text so they don't have to read it again, and drop the oldest when they run out
of room. Most don't say what they've dropped. So the router keeps its own guess, and corrects it with the
one thing nearly every server does report: how much of the prompt it already had.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Sequence
from itertools import chain

DOUBT = 3  # losses it takes, beyond the exceptions, before we believe a server is full


class Belief:
    """``blocks`` is what we think is still there. ``older`` is what we think was dropped, kept so we can be proved wrong."""

    def __init__(self, room: float) -> None:
        self.blocks: OrderedDict[int, bool] = OrderedDict()  # oldest first; True once the server has finished reading it
        self.older: OrderedDict[int, bool] = OrderedDict()
        self.room = room  # a guess at how many blocks the server can hold
        self.longest = 16  # it held a prompt this long, so it has at least this much room
        self.seen: deque[tuple[int, bool]] = deque(maxlen=200)  # how far back some text was, and whether it was still there

    def remembers(self, prompt: Sequence[int]) -> int:
        """How many blocks from the start of the prompt the server probably still has."""
        n = 0
        for b in prompt:
            if b not in self.blocks:
                break
            n += 1
        return n

    def ages(self, prompt: Sequence[int]) -> list[int]:
        """For each block from the start that the server has ever finished reading: how many others were used since."""
        known = []
        for b in prompt:
            if not (self.blocks.get(b) or self.older.get(b)):
                break
            known.append(b)
        want = set(known)
        found: dict[int, int] = {}
        for i, b in enumerate(chain(reversed(self.blocks), reversed(self.older))):
            if len(found) == len(want):
                break
            if b in want:
                found[b] = i
        return [found[b] for b in known]

    def sent(self, prompt: Sequence[int]) -> None:
        # The end of a prompt is dropped before its start, so the start is marked as the most recent.
        for b in reversed(prompt):
            self.blocks[b] = self.blocks.pop(b, False) or self.older.pop(b, False)
        self.trim()

    def read(self, prompt: Sequence[int]) -> None:
        self.longest = max(self.longest, len(prompt))
        for b in prompt:
            if b in self.blocks:
                self.blocks[b] = True
            elif b in self.older:
                self.older[b] = True

    def trim(self) -> None:
        while len(self.blocks) > self.room:
            b, done = self.blocks.popitem(last=False)
            self.older[b] = done
        while self.older and len(self.blocks) < int(self.room):
            b, done = self.older.popitem()
            self.blocks[b] = done
            self.blocks.move_to_end(b, last=False)
        while len(self.older) > max(2000, 3 * self.room):
            self.older.popitem(last=False)

    def told(self, ages: Sequence[int], actual: int, slack: float = 0.0) -> None:
        """The server said how many blocks it really had. ``ages`` is from just before the prompt was sent.

        A full server forgets everything past a certain age. So we look for the age that best splits what was kept
        from what was lost, and need a few more losses than exceptions to believe it.

        Two kinds of loss say nothing about room, so they don't count. llama.cpp overwrites the end of an old chat
        when a new one shares at least half of it. And text newer than the longest prompt it has held can't have been
        dropped for space; a busy server just couldn't share it in time.
        """
        kept, lost = int(actual * (1 - slack)) - (2 if slack else 0), int(actual * (1 + slack)) + (2 if slack else 0)
        if 0 < kept <= len(ages):
            self.seen.append((ages[kept - 1], True))
        elif kept > len(ages) > 0:
            self.seen.append((ages[-1], True))
        if lost < len(ages) and 2 * kept < len(ages) and ages[lost] >= self.longest:
            self.seen.append((ages[lost], False))
        wrong = sum(not was_kept for _, was_kept in self.seen)  # mistakes if we believed it never forgets
        full, fewest = None, wrong - DOUBT
        for age, was_kept in sorted(self.seen, key=lambda x: (-x[0], x[1])):
            wrong += 1 if was_kept else -1
            if not was_kept and wrong < fewest:
                full, fewest = age, wrong
        oldest = max((age for age, was_kept in self.seen if was_kept), default=0)
        self.room = max(float(self.longest), 0.97 * full) if full is not None else max(1.002 * self.room, 1.0 + oldest)
        self.trim()

    def forget(self) -> None:
        self.blocks.clear()
        self.older.clear()
