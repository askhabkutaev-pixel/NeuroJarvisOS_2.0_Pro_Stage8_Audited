from __future__ import annotations

import logging
import threading

from PyQt5.QtCore import QThread, pyqtSignal

from .ollama_client import OllamaClient, OllamaError

log = logging.getLogger(__name__)


class ChatWorker(QThread):
    chunk_received = pyqtSignal(str)
    completed = pyqtSignal()
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, client: OllamaClient, model: str, messages: list[dict], num_ctx: int,
                 temperature: float, keep_alive: str, parent=None) -> None:
        super().__init__(parent)
        self.client = client
        self.model = model
        self.records = messages
        self.system_prompt = None
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.keep_alive = keep_alive
        self._cancel = threading.Event()

    def stop(self) -> None:
        self._cancel.set()
        self.client.cancel_active()

    def run(self) -> None:
        try:
            messages = OllamaClient.build_messages(self.records, system_prompt=self.system_prompt)
            for chunk in self.client.stream_chat(
                self.model, messages, self.num_ctx, self.temperature, self.keep_alive, self._cancel
            ):
                if self._cancel.is_set():
                    break
                self.chunk_received.emit(chunk)
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                self.completed.emit()
        except OllamaError as exc:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                log.exception("Ollama request failed")
                self.failed.emit(str(exc))
        except Exception as exc:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                log.exception("Unexpected chat worker failure")
                self.failed.emit(f"Внутренняя ошибка AI-потока: {exc}")


class ConnectionWorker(QThread):
    result_ready = pyqtSignal(bool, str, list)

    def __init__(self, base_url: str, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url

    def run(self) -> None:
        try:
            client = OllamaClient(self.base_url)
            status = client.check_server()
            models: list[str] = []
            if status.online:
                try:
                    models = client.list_models()
                except OllamaError as exc:
                    status = type(status)(False, status.version, str(exc))
            self.result_ready.emit(status.online, status.message, models)
        except Exception as exc:
            self.result_ready.emit(False, f"Ошибка проверки Ollama: {exc}", [])
