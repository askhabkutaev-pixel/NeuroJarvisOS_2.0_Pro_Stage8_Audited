from __future__ import annotations

from neurojarvis.ai.core import AICore
from neurojarvis.domain.models import AppMode
from neurojarvis.application.mode_router import ModeRequest


class AssistantModeService:
    """AI dialogue facade; legacy desktop tools remain in the existing Assistant path."""

    def __init__(self, ai_core: AICore, tool_registry=None) -> None:
        self.ai_core = ai_core
        self.tool_registry = tool_registry

    def respond(self, messages: list[dict[str, str]], context: dict | None = None) -> str:
        return self.ai_core.generate(AppMode.ASSISTANT, messages, context=context)

    def handle(self, request: ModeRequest) -> str:
        return self.respond(request.messages, request.context)

    def execute_tool(self, name: str, arguments: dict, cancel_event=None) -> dict:
        """Execute a legacy desktop tool through the shared validator/registry."""
        if self.tool_registry is None:
            raise RuntimeError("Desktop tool registry is not configured")
        return self.tool_registry.execute(name, arguments, cancel_event)
