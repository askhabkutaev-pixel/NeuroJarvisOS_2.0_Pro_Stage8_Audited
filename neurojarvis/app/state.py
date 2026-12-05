from __future__ import annotations

import threading
from dataclasses import dataclass

from neurojarvis.domain.models import AppMode


@dataclass(slots=True, frozen=True)
class StateSnapshot:
    mode: AppMode
    busy: bool = False
    status: str = "ready"
    active_states: frozenset[str] = frozenset()


class AppState:
    """Thread-safe application state with independent concurrent activity flags."""

    VALID_FLAGS = frozenset({
        "IDLE", "LISTENING", "PROCESSING", "SPEAKING", "CAMERA_ACTIVE",
        "GESTURE_ACTIVE", "LEARNING", "ERROR",
    })

    def __init__(self, initial_mode: AppMode = AppMode.ASSISTANT) -> None:
        self._lock = threading.RLock()
        self._snapshot = StateSnapshot(initial_mode)

    def snapshot(self) -> StateSnapshot:
        with self._lock:
            return self._snapshot

    def set_mode(self, mode: AppMode | str) -> StateSnapshot:
        normalized = AppMode(mode)
        with self._lock:
            current = self._snapshot
            flags = set(current.active_states)
            if normalized == AppMode.ASSISTANT:
                flags.discard("LEARNING")
            else:
                flags.add("LEARNING")
            self._snapshot = StateSnapshot(normalized, current.busy, current.status, frozenset(flags))
            return self._snapshot

    def set_activity(self, *, busy: bool | None = None, status: str | None = None) -> StateSnapshot:
        with self._lock:
            current = self._snapshot
            self._snapshot = StateSnapshot(
                current.mode,
                current.busy if busy is None else bool(busy),
                current.status if status is None else str(status),
                current.active_states,
            )
            return self._snapshot

    def set_flag(self, flag: str, active: bool = True) -> StateSnapshot:
        normalized = str(flag).upper()
        if normalized not in self.VALID_FLAGS:
            raise ValueError(f"Unknown application state flag: {flag}")
        with self._lock:
            current = self._snapshot
            flags = set(current.active_states)
            if active:
                flags.add(normalized)
            else:
                flags.discard(normalized)
            self._snapshot = StateSnapshot(
                current.mode, current.busy, current.status, frozenset(flags)
            )
            return self._snapshot
