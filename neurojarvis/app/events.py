from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

log = logging.getLogger(__name__)
EventHandler = Callable[["AppEvent"], None]


@dataclass(slots=True, frozen=True)
class AppEvent:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    mode: str | None = None
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


class EventBus:
    """Small thread-safe in-process event bus; callbacks must be quick/non-blocking."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[str, set[EventHandler]] = {}

    def subscribe(self, event_name: str, handler: EventHandler) -> Callable[[], None]:
        if not event_name or not callable(handler):
            raise ValueError("event_name and callable handler are required")
        with self._lock:
            self._handlers.setdefault(event_name, set()).add(handler)

        def unsubscribe() -> None:
            with self._lock:
                self._handlers.get(event_name, set()).discard(handler)
        return unsubscribe

    def publish(self, event: AppEvent | str, payload: dict[str, Any] | None = None, mode: str | None = None) -> None:
        item = event if isinstance(event, AppEvent) else AppEvent(str(event), payload or {}, mode)
        with self._lock:
            handlers = tuple(self._handlers.get(item.name, ())) + tuple(self._handlers.get("*", ()))
        for handler in handlers:
            try:
                handler(item)
            except Exception:
                log.exception("Event handler failed for %s", item.name)

    def clear(self) -> None:
        with self._lock:
            self._handlers.clear()
