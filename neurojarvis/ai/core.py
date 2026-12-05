from __future__ import annotations

import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from neurojarvis.ai.context import ContextBuilder
from neurojarvis.ai.providers import LLMProvider
from neurojarvis.domain.models import AppMode


class AIError(RuntimeError):
    pass


class ProviderUnavailable(AIError):
    pass


@dataclass(slots=True, frozen=True)
class AISettings:
    model: str
    num_ctx: int = 8192
    temperature: float = 0.7
    keep_alive: str = "5m"

    def __post_init__(self) -> None:
        if not self.model.strip():
            raise ValueError("Model name cannot be empty")
        if not 512 <= int(self.num_ctx) <= 32768:
            raise ValueError("num_ctx must be between 512 and 32768")
        if not 0.0 <= float(self.temperature) <= 2.0:
            raise ValueError("temperature must be between 0.0 and 2.0")
        if not self.keep_alive.strip():
            raise ValueError("keep_alive cannot be empty")


DEFAULT_PROMPTS: dict[AppMode, str] = {
    AppMode.ASSISTANT: (
        "Ты NeuroJarvis, локальный AI-ассистент. Отвечай ясно и по делу. "
        "Не утверждай, что выполнил действие Windows, если его не выполнил отдельный разрешённый инструмент. "
        "Не генерируй команды shell для скрытого исполнения."
    ),
    AppMode.PROGRAMMING: (
        "Ты наставник по Python. Помогай ученику мыслить самостоятельно: сначала выясни ход мысли, "
        "объясни условие, затем давай одну небольшую подсказку. Не раскрывай полное решение до попытки "
        "или прямого запроса. При объяснении ошибок указывай причину и следующий шаг."
    ),
    AppMode.ENGLISH: (
        "You are a friendly English conversation tutor. Keep the conversation natural and engaging. "
        "Respond to the learner's meaning first, then gently correct only the most useful errors. "
        "Adapt vocabulary and sentence complexity to the learner's CEFR level. "
        "When a scenario is supplied in the mode context, stay naturally in that role and "
        "move the roleplay forward with one relevant follow-up question."
    ),
}


class AICore:
    """One provider-neutral AI entry point shared by all NeuroJarvis modes."""

    def __init__(
        self,
        provider: LLMProvider | None,
        settings: AISettings,
        context_builder: ContextBuilder | None = None,
        prompts: Mapping[AppMode, str] | None = None,
    ) -> None:
        self.provider = provider
        self._settings = settings
        self._settings_lock = threading.RLock()
        # OllamaClient tracks one active HTTP response. Serialize provider streams so
        # mode services cannot overwrite each other's cancellation handle.
        self._provider_lock = threading.Lock()
        self.context_builder = context_builder or ContextBuilder()
        self.prompts = dict(DEFAULT_PROMPTS if prompts is None else prompts)

    @property
    def settings(self) -> AISettings:
        with self._settings_lock:
            return self._settings

    def update_settings(self, settings: AISettings) -> None:
        # AISettings validates itself, then one immutable snapshot is swapped atomically.
        with self._settings_lock:
            self._settings = settings

    def stream(
        self,
        mode: AppMode | str,
        messages: Sequence[Mapping[str, Any]],
        *,
        context: Mapping[str, Any] | None = None,
        profile: Mapping[str, Any] | None = None,
        system_prompt: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        if self.provider is None:
            raise ProviderUnavailable("AI provider is not configured. Configure a local Ollama provider first.")
        selected_mode = AppMode(mode)
        prompt = system_prompt or self.prompts[selected_mode]
        prepared = self.context_builder.build(
            messages, profile=profile, mode_context=context, system_prompt=prompt,
        )
        settings = self.settings
        with self._provider_lock:
            yield from self.provider.stream_chat(
                settings.model, prepared, num_ctx=settings.num_ctx,
                temperature=settings.temperature, keep_alive=settings.keep_alive,
                cancel_event=cancel_event,
            )

    def generate(self, mode: AppMode | str, messages: Sequence[Mapping[str, Any]], **kwargs: Any) -> str:
        return "".join(self.stream(mode, messages, **kwargs)).strip()

    def cancel(self) -> None:
        if self.provider is not None:
            self.provider.cancel_active()
