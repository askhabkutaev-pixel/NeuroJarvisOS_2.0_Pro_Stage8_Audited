from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any, Protocol

from neurojarvis.ai.ollama_client import OllamaClient


class LLMProvider(Protocol):
    def stream_chat(
        self, model: str, messages: list[dict[str, Any]], *, num_ctx: int,
        temperature: float, keep_alive: str, cancel_event: threading.Event | None = None,
    ) -> Iterator[str]: ...

    def cancel_active(self) -> None: ...


class OllamaProvider:
    """Adapter around the existing legacy Ollama REST client."""

    def __init__(self, client: OllamaClient) -> None:
        self.client = client

    def stream_chat(
        self, model: str, messages: list[dict[str, Any]], *, num_ctx: int = 8192,
        temperature: float = 0.7, keep_alive: str = "5m",
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        yield from self.client.stream_chat(
            model, messages, num_ctx=num_ctx, temperature=temperature,
            keep_alive=keep_alive, cancel_event=cancel_event,
        )

    def cancel_active(self) -> None:
        self.client.cancel_active()
