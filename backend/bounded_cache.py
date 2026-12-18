"""Small LRU cache bounded by both entry count and approximate byte size.

Used for in-memory copies of saved report payloads. The byte size is a caller
supplied estimate, not a measurement, so the bound is approximate but strict
with respect to that estimate: the cache never holds more than ``max_bytes`` of
estimated data, and a single value larger than the whole budget is not stored.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Generic, TypeVar

V = TypeVar("V")


class BoundedLRUCache(Generic[V]):
    def __init__(
        self,
        *,
        max_entries: int,
        max_bytes: int,
        on_evict: Callable[[str, V], None] | None = None,
    ) -> None:
        if max_entries < 1 or max_bytes < 1:
            raise ValueError("max_entries and max_bytes must be positive")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._on_evict = on_evict
        self._items: OrderedDict[str, tuple[V, int]] = OrderedDict()
        self._bytes = 0
        self._evictions = 0
        self._rejected = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key: object) -> bool:
        return key in self._items

    def get(self, key: str) -> V | None:
        """Return the value and mark it most recently used."""
        with self._lock:
            hit = self._items.get(key)
            if hit is None:
                return None
            self._items.move_to_end(key)
            return hit[0]

    def put(self, key: str, value: V, size_bytes: int) -> bool:
        """Store ``value``; return False when it alone exceeds the byte budget."""
        size = max(0, int(size_bytes))
        evicted: list[tuple[str, V]] = []
        with self._lock:
            self._drop(key)
            if size > self.max_bytes:
                self._rejected += 1
                return False
            self._items[key] = (value, size)
            self._bytes += size
            while len(self._items) > self.max_entries or self._bytes > self.max_bytes:
                old_key, (old_value, old_size) = self._items.popitem(last=False)
                self._bytes -= old_size
                self._evictions += 1
                evicted.append((old_key, old_value))
        self._notify(evicted)
        return True

    def pop(self, key: str, default: V | None = None) -> V | None:
        with self._lock:
            hit = self._drop(key)
        return default if hit is None else hit

    def clear(self) -> None:
        with self._lock:
            evicted = [(key, value) for key, (value, _size) in self._items.items()]
            self._items.clear()
            self._bytes = 0
        self._notify(evicted)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._items),
                "approx_bytes": self._bytes,
                "max_entries": self.max_entries,
                "max_bytes": self.max_bytes,
                "evictions": self._evictions,
                "rejected_oversize": self._rejected,
            }

    def _drop(self, key: str) -> V | None:
        hit = self._items.pop(key, None)
        if hit is None:
            return None
        self._bytes -= hit[1]
        return hit[0]

    def _notify(self, evicted: list[tuple[str, V]]) -> None:
        if self._on_evict is None:
            return
        for key, value in evicted:
            self._on_evict(key, value)
