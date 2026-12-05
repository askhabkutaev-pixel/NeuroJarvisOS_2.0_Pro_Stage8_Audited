from __future__ import annotations

from typing import Any, Callable

from .actions import ActionValidator, ALLOWED_TOOLS


class ToolRegistry:
    """Single bridge from validated agent actions to the desktop executor.

    This registry deliberately delegates to ``system.actions`` so the legacy
    planner and the main chat path use the same validator and execution logic.
    Destructive operations remain protected by the executor's confirmation
    callback; without a UI callback they fail closed.
    """

    def __init__(
        self,
        controller=None,
        timeout_seconds: float = 10.0,
        confirmation_callback: Callable[[str], bool] | None = None,
    ) -> None:
        self.controller = controller
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.confirmation_callback = confirmation_callback
        self.validator = ActionValidator()
        self._allowed = set(ALLOWED_TOOLS)

    def names(self) -> tuple[str, ...]:
        return tuple(ALLOWED_TOOLS)

    def execute(self, name: str, args: dict[str, Any], cancel_event=None) -> dict[str, Any]:
        command = str(name).strip().lower()
        if command not in self._allowed:
            raise ValueError(f"Инструмент не разрешён: {command}")
        if not isinstance(args, dict):
            raise ValueError("Аргументы инструмента должны быть объектом")
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Действие отменено до запуска")

        plan = self.validator.validate([{"tool": command, "args": args}])
        normalized = self.validator.normalize(plan.steps[0])
        # Import lazily to avoid an import cycle: system.actions also imports
        # ActionValidator to keep the allowed-action vocabulary in one place.
        from neurojarvis.system.actions import _execute_one_step

        ok, message = _execute_one_step(normalized, self.confirmation_callback)
        if not ok:
            raise RuntimeError(message)
        return {"ok": True, "message": message, "tool": command}
