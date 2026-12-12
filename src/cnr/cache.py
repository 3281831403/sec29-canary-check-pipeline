"""Bounded store for answered row lists.

Keys are the triple a caller asks with.  A stored list never leaves the store by
reference: take and hold both copy, so a caller that edits a returned list
cannot reach the stored answer or a later answer.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy(rows):
    return [dict(row) for row in rows]


class Memo:
    """A bounded store for assembled answers."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._items = OrderedDict()
        self.hits = 0
        self.misses = 0

    def take(self, key):
        if key in self._items:
            self.hits += 1
            self._items.move_to_end(key)
            return _copy(self._items[key])
        self.misses += 1
        return None

    def hold(self, key, rows):
        if self.capacity <= 0:
            return
        if key in self._items:
            self._items.move_to_end(key)
        self._items[key] = _copy(rows)
        while len(self._items) > self.capacity:
            self._items.popitem(last=False)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._items)}
