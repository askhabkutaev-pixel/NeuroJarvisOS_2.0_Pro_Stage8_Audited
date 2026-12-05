from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .events import EventBus


@dataclass(slots=True, frozen=True)
class Notification:
    title: str
    message: str
    level: str = "info"
    created_at: str = ""
    metadata: dict[str, Any] | None = None


class NotificationCenter:
    def __init__(self, events: EventBus, repository=None) -> None:
        self.events = events
        self.repository = repository

    def notify(self, title: str, message: str, level: str = "info", **metadata: Any) -> Notification:
        if level not in {"info", "success", "warning", "error"}:
            raise ValueError("Unsupported notification level")
        item = Notification(
            title=str(title), message=str(message), level=level,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            metadata=metadata or None,
        )
        if self.repository is not None:
            try:
                self.repository.add_notification(item.title, item.message, item.level)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Could not persist notification")
        self.events.publish("notification.created", {"notification": item})
        return item
