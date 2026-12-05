from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from neurojarvis.ai.core import AICore, AISettings
from neurojarvis.ai.ollama_client import OllamaClient
from neurojarvis.ai.providers import OllamaProvider
from neurojarvis.app.events import EventBus
from neurojarvis.app.lifecycle import LifecycleManager
from neurojarvis.app.notifications import NotificationCenter
from neurojarvis.app.state import AppState
from neurojarvis.application.mode_router import ModeRouter
from neurojarvis.modes.assistant.service import AssistantModeService
from neurojarvis.modes.programming.service import ProgrammingModeService
from neurojarvis.modes.english.service import EnglishModeService
from neurojarvis.domain.models import AppMode
from neurojarvis.config import AppConfig
from neurojarvis.storage.database import ChatStore
from neurojarvis.storage.learning_repository import LearningRepository
from neurojarvis.agent.registry import ToolRegistry
from neurojarvis.voice.providers import VoskFileTranscriber, WindowsSapiSpeechSynthesizer


@dataclass(slots=True)
class AppContext:
    config: AppConfig
    chat_store: ChatStore
    learning: LearningRepository
    events: EventBus
    lifecycle: LifecycleManager
    state: AppState
    notifications: NotificationCenter
    ai_core: AICore
    mode_router: ModeRouter
    assistant: AssistantModeService
    programming: ProgrammingModeService
    english: EnglishModeService
    tool_registry: ToolRegistry

    def close(self) -> list[str]:
        return self.lifecycle.shutdown()


def build_app_context(config: AppConfig, database_path: Path, provider: Any | None = None) -> AppContext:
    """Build one shared app container and close partially-created resources on failure."""
    chat_store = ChatStore(database_path)
    events = EventBus()
    lifecycle = LifecycleManager()
    lifecycle.register(chat_store, name="ChatStore")
    try:
        # Register browser shutdown in the same lifecycle graph as the shared AI/database.
        from neurojarvis.system.actions import close_managed_browser_session

        def close_browser_or_raise() -> None:
            if not close_managed_browser_session(timeout=5.0):
                raise TimeoutError("Playwright browser owner thread did not confirm shutdown")

        lifecycle.register(object(), close=close_browser_or_raise, name="PlaywrightBrowser")
        if provider is None:
            provider = OllamaProvider(OllamaClient(config.ollama_url))
        cancel = getattr(provider, "cancel_active", None)
        if callable(cancel):
            lifecycle.register(provider, close=cancel, name="AIProvider")

        settings = AISettings(
            model=config.model, num_ctx=config.num_ctx,
            temperature=config.temperature, keep_alive=config.keep_alive,
        )
        ai_core = AICore(provider, settings)
        learning = LearningRepository(chat_store)
        notifications = NotificationCenter(events, learning)
        state = AppState()

        def persist_event(event) -> None:
            allowed = {
                "mode", "task_id", "status", "passed", "total", "session_id",
                "scenario_id", "chat_id", "exercise_id", "vocabulary_id",
                "kind", "quality", "correct", "level", "topic", "score",
                "attempts", "completed", "corrections_count",
            }
            payload = {
                key: value for key, value in event.payload.items()
                if key in allowed and isinstance(value, (str, int, float, bool, type(None)))
            }
            if event.name.startswith(("mode.", "programming.", "english.")):
                try:
                    learning.record_event(event.mode or state.snapshot().mode.value, event.name, payload)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Could not persist application event")

        events.subscribe("*", persist_event)
        tool_registry = ToolRegistry()
        assistant = AssistantModeService(ai_core, tool_registry)
        programming = ProgrammingModeService(learning, ai_core, events)
        english_stt = VoskFileTranscriber(config.english_voice_model_path) if config.english_voice_model_path else None
        english_tts = WindowsSapiSpeechSynthesizer()
        english = EnglishModeService(
            learning, ai_core, events,
            transcription_provider=english_stt, synthesis_provider=english_tts,
        )
        mode_router = ModeRouter(ai_core, events, state=state, chat_store=chat_store, profile_repository=learning)
        mode_router.register(AppMode.ASSISTANT, assistant)
        mode_router.register(AppMode.PROGRAMMING, programming)
        mode_router.register(AppMode.ENGLISH, english)
        return AppContext(
            config, chat_store, learning, events, lifecycle, state,
            notifications, ai_core, mode_router, assistant, programming, english, tool_registry,
        )
    except Exception:
        lifecycle.shutdown()
        raise
