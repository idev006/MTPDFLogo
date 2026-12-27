"""Keep the few pictures the preview would otherwise decode on every change."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Any


class PreviewCache:
    """A small least-recently-used store; decoded pictures are large, so keep only a few."""

    def __init__(self, limit: int = 8) -> None:
        self._limit = limit
        self._items: OrderedDict[Hashable, Any] = OrderedDict()

    def get(self, key: Hashable, make: Callable[[], Any]) -> Any:
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        value = make()
        self._items[key] = value
        if len(self._items) > self._limit:
            self._items.popitem(last=False)
        return value

    def clear(self) -> None:
        self._items.clear()


def file_version(path: str | Path) -> tuple[str, int, int]:
    """A key that changes when the file is replaced; a missing file is its own version."""
    try:
        stat = Path(path).stat()
    except OSError:
        return str(path), -1, -1
    return str(path), stat.st_mtime_ns, stat.st_size
