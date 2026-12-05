from __future__ import annotations

import logging
import threading

from PyQt5.QtCore import QThread, pyqtSignal

from .monitor import SystemMonitor

log = logging.getLogger(__name__)


class FastCommandWorker(QThread):
    """Run deterministic browser/Windows commands outside the GUI thread."""

    result_ready = pyqtSignal(str)

    def __init__(self, command: str, parent=None) -> None:
        super().__init__(parent)
        self.command = str(command)
        self._stop_event = threading.Event()

    def stop(self) -> None:
        # Blocking Win32/browser calls cannot always be interrupted safely.
        # This prevents a command from starting if shutdown races with startup.
        self._stop_event.set()

    def run(self) -> None:
        if self._stop_event.is_set():
            return
        try:
            from .actions import execute_fast_command
            result = execute_fast_command(self.command)
            if self._stop_event.is_set():
                return
            if result is None:
                result = "Команда не распознана быстрым маршрутизатором. Повторите запрос обычной фразой."
            self.result_ready.emit(str(result))
        except Exception as exc:
            log.exception("Fast command worker failed")
            self.result_ready.emit(f"Не удалось выполнить команду: {exc}")


class MonitorWorker(QThread):
    snapshot_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, interval_seconds: float = 2.0, parent=None) -> None:
        super().__init__(parent)
        self.interval_seconds = max(1.0, interval_seconds)
        self._interval_lock = threading.Lock()
        self._stop_event = threading.Event()
        self.monitor = SystemMonitor()

    def set_interval_seconds(self, interval_seconds: float) -> None:
        with self._interval_lock:
            self.interval_seconds = max(1.0, min(30.0, float(interval_seconds)))

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.snapshot_ready.emit(self.monitor.snapshot())
            except Exception as exc:
                self.failed.emit(str(exc))
            with self._interval_lock:
                interval = self.interval_seconds
            self._stop_event.wait(interval)
