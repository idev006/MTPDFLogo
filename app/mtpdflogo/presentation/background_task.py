"""Run blocking Python work beside the Qt UI without risking its objects."""

from __future__ import annotations

import gc
from collections.abc import Callable
from threading import Thread
from typing import Any

from PySide6.QtCore import QObject, Signal


class _Task(QObject):
    finished = Signal()


# Only the UI thread touches this; it also keeps each task alive until it is done.
_running: set[_Task] = set()


def run_in_background(work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
    """Call ``work`` in a daemon thread, then ``on_done(result)`` in the UI thread.

    ``work`` must handle its own errors. Python may run its cyclic garbage collector in
    whichever thread allocates, and deleting Qt widgets outside the UI thread crashes
    the process, so collection is paused while a task runs.
    """
    task = _Task()
    results: list[Any] = []

    def run() -> None:
        results.append(work())
        try:
            task.finished.emit()
        except RuntimeError:
            pass  # The application closed while the work was running.

    thread = Thread(target=run, daemon=True)

    def finish() -> None:
        thread.join()
        _running.discard(task)
        if not _running:
            gc.enable()
        if results:
            on_done(results[0])

    receiver = _Receiver(finish, task)
    task.finished.connect(receiver.run)
    _running.add(task)
    gc.disable()
    thread.start()


class _Receiver(QObject):
    """Live in the UI thread so that Qt queues the call there."""

    def __init__(self, callback: Callable[[], None], parent: QObject) -> None:
        super().__init__(parent)
        self._callback = callback

    def run(self) -> None:
        self._callback()
