from __future__ import annotations

import threading
import time
from pathlib import Path

from neurojarvis.storage.database import ChatStore
from neurojarvis.voice.speech_queue import SpeechQueue


def test_sqlite_connection_uses_bounded_performance_pragmas(tmp_path: Path):
    store = ChatStore(tmp_path / "perf.db")
    with store.transaction() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1
        assert connection.execute("PRAGMA cache_size").fetchone()[0] == -8192
        assert connection.execute("PRAGMA temp_store").fetchone()[0] == 2
        assert connection.execute("PRAGMA mmap_size").fetchone()[0] >= 0
    store.close()
    store.close()  # close is idempotent


def test_speech_queue_interrupt_discards_pending_and_signals_active():
    started = threading.Event()
    release = threading.Event()
    interrupted = threading.Event()
    spoken = []

    def speaker(text, cancel_event):
        spoken.append(text)
        started.set()
        while not cancel_event.is_set() and not release.wait(0.01):
            pass
        interrupted.set()

    queue = SpeechQueue(speaker, max_pending=4)
    assert queue.enqueue("active")
    assert started.wait(1)
    assert queue.enqueue("stale")
    queue.interrupt()
    assert interrupted.wait(1)
    release.set()
    time.sleep(0.05)
    assert spoken == ["active"]
    assert queue.close(timeout=1)


def test_speech_queue_is_bounded_and_close_is_idempotent():
    queue = SpeechQueue(max_pending=1)
    assert queue.enqueue("first")
    assert queue.enqueue("newest")  # replaces stale pending utterance
    assert queue.close(timeout=1)
    assert queue.close(timeout=1)
    assert not queue.enqueue("after close")
