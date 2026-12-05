from __future__ import annotations

import logging
from typing import Protocol

log = logging.getLogger(__name__)


class Stoppable(Protocol):
    def stop(self) -> None: ...
    def wait(self, milliseconds: int = -1) -> bool: ...


class WorkerRegistry:
    """Tracks background QThreads and shuts them down cooperatively."""

    def __init__(self) -> None:
        self._workers: set[Stoppable] = set()

    def register(self, worker: Stoppable) -> None:
        self._workers.add(worker)

    def discard(self, worker: Stoppable) -> None:
        self._workers.discard(worker)

    def shutdown(self, timeout_ms: int = 2500) -> list[str]:
        remaining: list[str] = []
        for worker in list(self._workers):
            try:
                stopper = getattr(worker, "stop", None)
                if callable(stopper):
                    stopper()
            except Exception:
                log.exception("Worker stop failed: %r", worker)
        for worker in list(self._workers):
            try:
                if not worker.wait(timeout_ms):
                    remaining.append(type(worker).__name__)
                else:
                    self._workers.discard(worker)
            except RuntimeError:
                self._workers.discard(worker)
                log.exception("Worker wait failed")
        return remaining


def is_widget_visible(widget: object | None) -> bool:
    """Return False for a missing/deleted widget instead of dereferencing it."""
    if widget is None:
        return False
    is_visible = getattr(widget, "isVisible", None)
    if not callable(is_visible):
        return False
    try:
        return bool(is_visible())
    except RuntimeError:
        # Qt raises RuntimeError when the wrapped C++ object was deleted.
        return False
