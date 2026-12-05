from __future__ import annotations

from dataclasses import dataclass, field, replace
import threading
from typing import Any, Protocol

from neurojarvis.ai.core import AICore
from neurojarvis.app.events import EventBus
from neurojarvis.app.state import AppState
from neurojarvis.domain.models import AppMode


@dataclass(slots=True, frozen=True)
class ModeRequest:
    mode: AppMode
    messages: list[dict[str, Any]]
    context: dict[str, Any] = field(default_factory=dict)
    profile: dict[str, Any] = field(default_factory=dict)
    chat_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", AppMode(self.mode))
        if not isinstance(self.messages, list):
            raise TypeError("messages must be a list")
        for index, message in enumerate(self.messages):
            if not isinstance(message, dict):
                raise TypeError(f"messages[{index}] must be an object")
            if message.get("role") in {"user", "assistant"} and not isinstance(message.get("content", ""), str):
                raise TypeError(f"messages[{index}].content must be a string")


class ModeHandler(Protocol):
    def handle(self, request: ModeRequest) -> str: ...


class AIDefaultHandler:
    def __init__(self, ai_core: AICore) -> None:
        self.ai_core = ai_core

    def handle(self, request: ModeRequest) -> str:
        return self.ai_core.generate(
            request.mode, request.messages, context=request.context, profile=request.profile,
        )


class ModeRouter:
    """Routes each request to a mode-specific service over the shared AI Core."""

    def __init__(
        self,
        ai_core: AICore,
        events: EventBus,
        handlers: dict[AppMode, ModeHandler] | None = None,
        state: AppState | None = None,
        chat_store=None,
        profile_repository=None,
    ) -> None:
        self.ai_core = ai_core
        self.events = events
        self.state = state or AppState()
        self.chat_store = chat_store
        self.profile_repository = profile_repository
        self._last_chat_ids: dict[AppMode, str] = {}
        self._request_lock = threading.Lock()
        default = AIDefaultHandler(ai_core)
        self._handlers = {mode: default for mode in AppMode}
        if handlers:
            self._handlers.update(handlers)

    def register(self, mode: AppMode | str, handler: ModeHandler) -> None:
        self._handlers[AppMode(mode)] = handler

    def switch_mode(self, mode: AppMode | str) -> AppMode:
        selected = AppMode(mode)
        self.state.set_mode(selected)
        self.events.publish("mode.changed", {"mode": selected.value}, selected.value)
        return selected

    def last_chat_id(self, mode: AppMode | str) -> str | None:
        """Return the most recently created/routed shared chat for a mode."""
        return self._last_chat_ids.get(AppMode(mode))

    def _prepare_request(self, request: ModeRequest) -> tuple[ModeRequest, str | None]:
        profile = request.profile
        if not profile and self.profile_repository is not None:
            profile = self.profile_repository.get_profile()
        selected = request if profile is request.profile else replace(request, profile=profile)
        if self.chat_store is None:
            return selected, request.chat_id

        incoming = [
            {"role": item["role"], "content": item.get("content", "")}
            for item in request.messages
            if item.get("role") in {"user", "assistant"}
            and isinstance(item.get("content", ""), str)
        ]
        last_user = next((item["content"] for item in reversed(incoming) if item["role"] == "user"), "")
        chat_id = request.chat_id
        stored: list[dict[str, str]] = []
        if chat_id:
            chat = self.chat_store.get_chat(chat_id)
            if chat is None or chat.mode != request.mode.value:
                raise KeyError(f"Chat {chat_id!r} does not exist in mode {request.mode.value!r}")
            stored = [
                {"role": item.role, "content": item.content}
                for item in self.chat_store.get_messages(chat_id)
                if item.role in {"user", "assistant"}
            ]
        else:
            title = " ".join(last_user.strip().split())[:52] or "Новый диалог"
            chat = self.chat_store.create_chat(
                self.ai_core.settings.model, title, mode=request.mode.value,
            )
            chat_id = chat.id

        # A one-message follow-up is interpreted as the new turn and gets the saved
        # conversation automatically. Multi-message requests remain caller-supplied
        # full context for compatibility with the legacy UI and external callers.
        if len(incoming) <= 1 and chat_id:
            history = list(stored)
            if incoming and (not history or history[-1] != incoming[-1]):
                history.extend(incoming)
        else:
            history = incoming or list(stored)

        self._last_chat_ids[request.mode] = chat_id
        if last_user.strip() and (not stored or stored[-1] != {"role": "user", "content": last_user}):
            self.chat_store.add_message(chat_id, "user", last_user)
        selected = replace(selected, messages=history, chat_id=chat_id)
        return selected, chat_id

    def handle(self, request: ModeRequest) -> str:
        if not self._request_lock.acquire(blocking=False):
            raise RuntimeError("Another mode request is already in progress")
        self.switch_mode(request.mode)
        self.state.set_activity(busy=True, status="processing")
        chat_id = request.chat_id
        try:
            selected_request, chat_id = self._prepare_request(request)
            self.events.publish(
                "mode.request.started", {"mode": request.mode.value, "chat_id": chat_id}, request.mode.value
            )
            result = self._handlers[request.mode].handle(selected_request)
            if self.chat_store is not None and chat_id and result:
                self.chat_store.add_message(chat_id, "assistant", result)
            self.events.publish(
                "mode.request.completed", {"mode": request.mode.value, "chat_id": chat_id}, request.mode.value
            )
            self.state.set_activity(busy=False, status="ready")
            return result
        except Exception:
            self.events.publish(
                "mode.request.failed", {"mode": request.mode.value, "chat_id": chat_id}, request.mode.value
            )
            self.state.set_activity(busy=False, status="error")
            raise
        finally:
            self._request_lock.release()
