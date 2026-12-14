"""Play queue with shuffle and repeat. Pure logic, no audio."""
from __future__ import annotations

import random
from dataclasses import dataclass

REPEAT_MODES = ("off", "all", "one")


@dataclass
class QueueItem:
    track_id: int
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    # for crossfade: songs that follow each other on one album stay gapless
    album_key: str = ""
    track_number: int | None = None
    disc_number: int | None = None


class PlayQueue:
    def __init__(self, rng: random.Random | None = None):
        self.items: list[QueueItem] = []
        self.repeat = "off"
        self._shuffle = False
        self._order: list[int] = []     # play order as indexes into items
        self._pos = -1                  # position within _order
        self._wrap_order: list[int] | None = None
        self._rng = rng or random.Random()

    # ---- state ------------------------------------------------------------------------
    @property
    def shuffle(self) -> bool:
        return self._shuffle

    @property
    def current_index(self) -> int | None:
        return self._order[self._pos] if 0 <= self._pos < len(self._order) else None

    @property
    def current(self) -> QueueItem | None:
        i = self.current_index
        return self.items[i] if i is not None else None

    def __len__(self) -> int:
        return len(self.items)

    # ---- building -----------------------------------------------------------------------
    def _shuffled(self, first: int | None, avoid_first: int | None = None) -> list[int]:
        rest = [i for i in range(len(self.items)) if i != first]
        self._rng.shuffle(rest)
        if first is None and avoid_first is not None and len(rest) > 1 and rest[0] == avoid_first:
            rest[0], rest[1] = rest[1], rest[0]
        return ([first] if first is not None else []) + rest

    def set_items(self, items: list[QueueItem], start: int | None = 0) -> None:
        """Replace the queue. `start` is the item to play first (None = nothing selected)."""
        self.items = list(items)
        self._wrap_order = None
        if not self.items or start is None:
            self._order = list(range(len(self.items)))
            self._pos = -1
            return
        start = min(max(0, start), len(self.items) - 1)
        self._order = self._shuffled(start) if self._shuffle else list(range(len(self.items)))
        self._pos = 0 if self._shuffle else start

    def set_shuffle(self, on: bool) -> None:
        if on == self._shuffle:
            return
        cur = self.current_index
        self._shuffle = on
        self._wrap_order = None
        if on:
            self._order = self._shuffled(cur)
            self._pos = 0 if cur is not None else -1
        else:
            self._order = list(range(len(self.items)))
            self._pos = cur if cur is not None else -1

    def set_repeat(self, mode: str) -> None:
        self.repeat = mode if mode in REPEAT_MODES else "off"
        self._wrap_order = None

    def append(self, items: list[QueueItem]) -> None:
        n = len(self.items)
        self.items.extend(items)
        new = list(range(n, len(self.items)))
        if self._shuffle:
            self._rng.shuffle(new)
        self._order.extend(new)
        self._wrap_order = None

    def play_next(self, items: list[QueueItem]) -> None:
        """Insert right after the current item."""
        n = len(self.items)
        self.items.extend(items)
        new = list(range(n, len(self.items)))
        at = self._pos + 1
        self._order[at:at] = new
        self._wrap_order = None

    def clear(self) -> None:
        self.set_items([], None)

    def remove(self, index: int) -> None:
        if not 0 <= index < len(self.items):
            return
        del self.items[index]
        new_order, new_pos = [], self._pos
        for p, i in enumerate(self._order):
            if i == index:
                if p < self._pos:
                    new_pos -= 1
                elif p == self._pos:
                    new_pos = len(new_order) - 1      # current removed: stay "before" the next one
                continue
            new_order.append(i - 1 if i > index else i)
        self._order, self._pos, self._wrap_order = new_order, new_pos, None

    # ---- navigation ---------------------------------------------------------------------
    def upcoming(self) -> list[QueueItem]:
        """The items that follow the current one in play order (what plays on its own; no repeat wrap-around)."""
        return [self.items[i] for i in self._order[self._pos + 1:]] if self._pos >= 0 else []

    def peek_next(self) -> int | None:
        """Index the queue would go to on its own at the end of the current track."""
        if not self.items:
            return None
        if self.repeat == "one" and self.current_index is not None:
            return self.current_index
        if self._pos + 1 < len(self._order):
            return self._order[self._pos + 1]
        if self.repeat == "all":
            return self._wrap()[0]
        return None

    def _wrap(self) -> list[int]:
        if self._wrap_order is None:
            if self._shuffle:
                self._wrap_order = self._shuffled(None, avoid_first=self.current_index)
            else:
                self._wrap_order = list(range(len(self.items)))
        return self._wrap_order

    def advance(self, manual: bool = False) -> int | None:
        """Move to the next item. `manual` (the Next button) ignores repeat-one."""
        if not self.items:
            return None
        if self.repeat == "one" and not manual and self.current_index is not None:
            return self.current_index
        if self._pos + 1 < len(self._order):
            self._pos += 1
        elif self.repeat == "all" or (manual and self.repeat == "one"):
            self._order, self._wrap_order, self._pos = list(self._wrap()), None, 0
        else:
            return None
        return self.current_index

    def previous(self) -> int | None:
        if not self.items:
            return None
        if self._pos > 0:
            self._pos -= 1
        elif self.repeat in ("all", "one"):
            self._pos = len(self._order) - 1
        return self.current_index

    def jump(self, index: int) -> bool:
        """Make item `index` current (a user pick from the queue)."""
        if not 0 <= index < len(self.items):
            return False
        self._wrap_order = None
        self._pos = self._order.index(index)
        return True
