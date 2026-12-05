from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


class SpeechQueue:
    """Bounded FIFO speech worker with cooperative interruption and shutdown."""

    def __init__(self, speaker: Callable | None = None, *, max_pending: int = 8) -> None:
        self.speaker = speaker
        self._q: queue.Queue[str | None] = queue.Queue(maxsize=max(1, int(max_pending)))
        self._stop = threading.Event()
        self._current = threading.Event()
        self._closed = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True, name="NeuroJarvis-SpeechQueue")
        self._thread.start()

    def enqueue(self, text: str) -> bool:
        if not isinstance(text, str) or not text.strip() or self._closed:
            return False
        try:
            self._q.put_nowait(text.strip())
            return True
        except queue.Full:
            # Prefer the newest answer over stale queued speech.
            try:
                self._q.get_nowait()
                self._q.task_done()
            except queue.Empty:
                pass
            try:
                self._q.put_nowait(text.strip())
                return True
            except queue.Full:
                return False

    def interrupt(self) -> None:
        """Signal the active speaker and discard queued utterances."""
        self._current.set()
        while True:
            try:
                self._q.get_nowait()
                self._q.task_done()
            except queue.Empty:
                break

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                text = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if text is None or self._stop.is_set():
                    return
                self._current = threading.Event()
                if self.speaker is not None:
                    self.speaker(text, self._current)
            except Exception:
                log.exception("Speech playback failed")
            finally:
                self._q.task_done()

    def close(self, timeout: float = 3.0) -> bool:
        with self._lock:
            if self._closed:
                return not self._thread.is_alive()
            self._closed = True
            self._stop.set()
            self._current.set()
            while True:
                try:
                    self._q.get_nowait()
                    self._q.task_done()
                except queue.Empty:
                    break
            try:
                self._q.put_nowait(None)
            except queue.Full:
                pass
        self._thread.join(timeout=max(0.0, timeout))
        return not self._thread.is_alive()
