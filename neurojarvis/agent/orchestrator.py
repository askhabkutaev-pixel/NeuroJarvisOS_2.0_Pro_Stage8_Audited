from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any

from PyQt5.QtCore import QObject, pyqtSignal

from .actions import ActionValidator, ALLOWED_TOOLS
from .json_repair import repair_json
from .registry import ToolRegistry

log = logging.getLogger(__name__)


class AgentOrchestrator(QObject):
    progress = pyqtSignal(str, int, int, str)
    completed = pyqtSignal(str, object)
    failed = pyqtSignal(str, str)
    cancelled = pyqtSignal(str)

    def __init__(self, ollama, model: str = "", registry=None, store=None, parent=None) -> None:
        super().__init__(parent)
        self.ollama = ollama
        self.model = model
        self.registry = registry or ToolRegistry()
        self.validator = ActionValidator()
        self.store = store
        self._cancel = threading.Event()
        self._run_lock = threading.Lock()
        self._run_id: str | None = None
        self._thread: threading.Thread | None = None

    def cancel(self) -> None:
        self._cancel.set()
        cancel_active = getattr(self.ollama, "cancel_active", None)
        if callable(cancel_active):
            try:
                cancel_active()
            except Exception:
                log.debug("Ollama cancellation request failed", exc_info=True)

    def extract_plan(self, response: str) -> dict[str, Any] | None:
        try:
            parsed = repair_json(response)
        except Exception:
            log.debug("Agent response did not contain repairable JSON", exc_info=True)
            return None
        if isinstance(parsed, list):
            parsed = {"steps": parsed}
        if not isinstance(parsed, dict):
            return None
        if "steps" not in parsed:
            return None
        return parsed

    def run_plan(self, plan: Any) -> None:
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("Агент уже выполняет другую задачу")
        run_id = str(uuid.uuid4())
        self._run_id = run_id
        self._cancel.clear()
        try:
            valid = self.validator.validate(plan)
            records = self._execute_validated_plan(run_id, valid.steps)
            if records is not None:
                self.completed.emit(run_id, records)
        except Exception as exc:
            log.exception("Agent plan failed")
            self.failed.emit(run_id, str(exc))
        finally:
            self._run_id = None
            self._run_lock.release()

    def _execute_validated_plan(self, run_id: str, steps) -> list[dict[str, Any]] | None:
        records: list[dict[str, Any]] = []
        total = len(steps)
        for index, step in enumerate(steps, 1):
            if self._cancel.is_set():
                self.cancelled.emit(run_id)
                return None
            normalized = self.validator.normalize(step)
            self.progress.emit(run_id, index, total, f"Выполняется: {normalized['do']}")
            record: dict[str, Any] = {
                "tool": normalized["do"],
                "args": {key: value for key, value in normalized.items() if key != "do"},
                "started": time.time(),
            }
            try:
                record["result"] = self.registry.execute(normalized["do"], record["args"], self._cancel)
                record["status"] = "ok"
            except Exception as exc:
                record.update(status="error", error=str(exc), finished=time.time())
                records.append(record)
                self.failed.emit(run_id, str(exc))
                return None
            record["finished"] = time.time()
            records.append(record)
        return records

    def run_user_request(self, request: str, messages: list[dict] | None = None) -> None:
        """Ask Ollama for a validated action plan and execute it in one worker."""
        if not hasattr(self.ollama, "stream_chat") or not self.model:
            raise RuntimeError("Клиент Ollama или модель не настроены")
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("Агент уже выполняет другую задачу")
        self._cancel.clear()
        run_id = str(uuid.uuid4())
        self._run_id = run_id

        system_prompt = (
            "Ты планировщик действий NeuroJarvis для Windows. Возвращай только JSON-объект "
            '{"steps":[{"tool":"имя_действия","args":{}}]}. '
            "Допустимые имена инструментов: " + ", ".join(ALLOWED_TOOLS) + ". "
            "Параметры каждого инструмента должны соответствовать схеме валидатора. "
            "Не генерируй shell-команды, Python-код, PowerShell, произвольные исполняемые строки "
            "или несуществующие инструменты. Не утверждай, что действие выполнено. "
            "Не обходи CAPTCHA, авторизацию или ограничения доступа. "
            "Для опасных действий не создавай подтверждение самостоятельно: исполнитель запросит его отдельно."
        )

        def task() -> None:
            try:
                if messages is None:
                    conversation = [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": str(request)},
                    ]
                else:
                    conversation = list(messages)
                    conversation = [
                        {"role": "system", "content": system_prompt},
                        *[message for message in conversation if message.get("role") != "system"],
                    ]
                chunks: list[str] = []
                for chunk in self.ollama.stream_chat(
                    self.model, conversation, cancel_event=self._cancel
                ):
                    if self._cancel.is_set():
                        self.cancelled.emit(run_id)
                        return
                    chunks.append(str(chunk))
                    self.progress.emit(run_id, 0, 0, "Получение ответа AI")

                plan = self.extract_plan("".join(chunks))
                if plan is None:
                    raise ValueError("Модель не вернула корректный JSON-план; действия не запускались.")
                validated = self.validator.validate(plan)
                records = self._execute_validated_plan(run_id, validated.steps)
                if records is not None:
                    self.completed.emit(run_id, records)
            except Exception as exc:
                if self._cancel.is_set():
                    self.cancelled.emit(run_id)
                else:
                    log.exception("Agent request failed")
                    self.failed.emit(run_id, str(exc))
            finally:
                self._run_id = None
                self._run_lock.release()

        self._thread = threading.Thread(target=task, daemon=True, name="NeuroJarvis-Agent")
        self._thread.start()
