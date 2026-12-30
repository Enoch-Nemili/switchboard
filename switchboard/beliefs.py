"""What the router thinks each server remembers.

Servers keep recently read text so they don't have to read it again, and drop the oldest when they run out
of room. Most don't say what they've dropped. So the router keeps its own guess, and corrects it with the
one thing nearly every server does report: how much of the prompt it already had.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence


class Belief:
    def __init__(self, room: float) -> None:
        self.blocks: OrderedDict[int, bool] = OrderedDict()  # oldest first; True once the server has finished reading it
        self.room = room  # a guess at how many blocks the server can hold

    def remembers(self, prompt: Sequence[int]) -> int:
        """How many blocks from the start of the prompt the server probably still has."""
        n = 0
        for b in prompt:
            if b not in self.blocks:
                break
            n += 1
        return n

    def surely_read(self, prompt: Sequence[int]) -> int:
        """The same, leaving out text the server may still be reading. Missing that wouldn't mean it forgot."""
        n = 0
        for b in prompt:
            if not self.blocks.get(b):
                break
            n += 1
        return n

    def sent(self, prompt: Sequence[int]) -> None:
        # The end of a prompt is dropped before its start, so the start is marked as the most recent.
        for b in reversed(prompt):
            self.blocks.setdefault(b, False)
            self.blocks.move_to_end(b)
        self.trim()

    def read(self, prompt: Sequence[int]) -> None:
        for b in prompt:
            if b in self.blocks:
                self.blocks[b] = True

    def trim(self) -> None:
        while len(self.blocks) > self.room:
            self.blocks.popitem(last=False)

    def told(self, thought: int, sure: int, actual: int, held: int) -> None:
        """The server said how much it really had. ``held`` is how many blocks we thought it was holding."""
        if actual < sure:
            self.room = max(16.0, min(self.room, 0.97 * held))
            self.trim()
        elif actual > thought:
            self.room *= 1.25  # it still had something we'd given up on, so it has more room than we thought
        else:
            self.room *= 1.002

    def forget(self) -> None:
        self.blocks.clear()
