from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


class LifecycleManager:
    """Owns closeable services and shuts them down once, in reverse registration order."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._resources: list[tuple[str, object, Callable[[], None] | None]] = []
        self._closed = False

    def register(self, resource: object, close: Callable[[], None] | None = None, name: str | None = None) -> object:
        with self._lock:
            if self._closed:
                raise RuntimeError("LifecycleManager is already closed")
            self._resources.append((name or type(resource).__name__, resource, close))
        return resource

    def shutdown(self) -> list[str]:
        with self._lock:
            if self._closed:
                return []
            self._closed = True
            resources = list(reversed(self._resources))
            self._resources.clear()
        failures: list[str] = []
        for name, resource, explicit_close in resources:
            try:
                if explicit_close is not None:
                    explicit_close()
                    continue
                stop = getattr(resource, "stop", None)
                if callable(stop):
                    stop()
                close = getattr(resource, "close", None)
                if callable(close):
                    close()
                wait = getattr(resource, "wait", None)
                if callable(wait):
                    try:
                        if wait(2500) is False:
                            failures.append(name)
                    except TypeError:
                        wait()
            except Exception:
                log.exception("Failed to close resource %s", name)
                failures.append(name)
        return failures
