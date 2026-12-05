#!/usr/bin/env python3
"""Reproducible, opt-in performance benchmark for NeuroJarvis OS.

Default run measures process startup/import, process CPU/RSS, SQLite history
writes/reads and shared backend service latency. Hardware-specific tests are
explicit opt-ins: --ollama, --camera-index, --audio-file/--vosk-model, --gui.
No camera or microphone is accessed by a default run.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def percentile(values: list[float], percentile_value: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((percentile_value / 100) * (len(ordered) - 1)))))
    return round(ordered[index], 3)


def summarize(values: list[float], unit: str = "ms") -> dict:
    return {
        "samples": len(values),
        "median": round(statistics.median(values), 3) if values else None,
        "p95": percentile(values, 95),
        "min": round(min(values), 3) if values else None,
        "max": round(max(values), 3) if values else None,
        "unit": unit,
    }


class BenchmarkProvider:
    """Deterministic provider for measuring local backend plumbing, not model speed."""
    def stream_chat(self, model, messages, **kwargs):
        yield "Benchmark provider response."

    def cancel_active(self):
        return None


def collect_environment() -> dict:
    from neurojarvis.system.performance import detect_hardware, resolve_performance_policy
    hardware = detect_hardware()
    _, policy = resolve_performance_policy("auto", hardware)
    try:
        import psutil
        process = psutil.Process(os.getpid())
        rss = process.memory_info().rss
    except Exception:
        process = None
        rss = None
    return {
        "os": platform.platform(),
        "python": sys.version,
        "executable": sys.executable,
        "cpu": platform.processor() or "unknown",
        "hardware": hardware.to_dict(),
        "auto_profile": policy.profile.value,
        "process_rss_bytes_before_benchmark": rss,
    }, process


def measure_startup(iterations: int) -> list[float]:
    command = [sys.executable, "-c", "import neurojarvis.app.context; import neurojarvis.system.performance"]
    samples = []
    for _ in range(iterations):
        started = time.perf_counter()
        subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        samples.append((time.perf_counter() - started) * 1000)
    return samples


def measure_storage(message_count: int, read_count: int) -> dict:
    from neurojarvis.storage.database import ChatStore

    with tempfile.TemporaryDirectory(prefix="neurojarvis-benchmark-") as temp_dir:
        db_path = Path(temp_dir) / "benchmark.sqlite3"
        store = ChatStore(db_path)
        chat = store.create_chat("benchmark", "NeuroJarvis benchmark")
        insert_started = time.perf_counter()
        for index in range(message_count):
            role = "user" if index % 2 == 0 else "assistant"
            store.add_message(chat.id, role, f"Synthetic benchmark message number {index}")
        insert_ms = (time.perf_counter() - insert_started) * 1000

        reads = []
        for _ in range(read_count):
            started = time.perf_counter()
            messages = store.get_messages(chat.id)
            reads.append((time.perf_counter() - started) * 1000)
        db_bytes = db_path.stat().st_size
        store.close()
        return {
            "inserted_messages": message_count,
            "insert_total_ms": round(insert_ms, 3),
            "insert_messages_per_second": round(message_count / (insert_ms / 1000), 2) if insert_ms else None,
            "history_read": summarize(reads),
            "last_read_message_count": len(messages),
            "database_bytes_before_close": db_bytes,
        }


def measure_backend(iterations: int) -> dict:
    from neurojarvis.app.context import build_app_context
    from neurojarvis.application.mode_router import ModeRequest
    from neurojarvis.config import AppConfig
    from neurojarvis.domain.models import AppMode

    samples = {"python_lessons": [], "python_tasks": [], "english_progress": [], "mode_router_assistant": []}
    with tempfile.TemporaryDirectory(prefix="neurojarvis-backend-benchmark-") as temp_dir:
        context = build_app_context(AppConfig(), Path(temp_dir) / "backend.sqlite3", provider=BenchmarkProvider())
        try:
            for _ in range(iterations):
                started = time.perf_counter(); lessons = context.programming.list_lessons()
                samples["python_lessons"].append((time.perf_counter() - started) * 1000)
                started = time.perf_counter(); tasks = context.programming.list_tasks()
                samples["python_tasks"].append((time.perf_counter() - started) * 1000)
                started = time.perf_counter(); context.english.get_progress()
                samples["english_progress"].append((time.perf_counter() - started) * 1000)
                request = ModeRequest(AppMode.ASSISTANT, [{"role": "user", "content": "benchmark"}])
                started = time.perf_counter(); context.mode_router.handle(request)
                samples["mode_router_assistant"].append((time.perf_counter() - started) * 1000)
            return {
                "samples": {key: summarize(values) for key, values in samples.items()},
                "lesson_count": len(lessons),
                "task_count": len(tasks),
                "provider": "deterministic in-process benchmark provider (not Ollama)",
            }
        finally:
            failures = context.close()
            if failures:
                raise RuntimeError("Backend lifecycle failures: " + ", ".join(failures))


def measure_ollama(base_url: str, model: str, timeout: float) -> dict:
    url = base_url.rstrip("/") + "/api/chat"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "Reply with the single word OK."}],
        "stream": False,
        "options": {"num_ctx": 1024, "temperature": 0},
    }).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        wall_ms = (time.perf_counter() - started) * 1000
        return {
            "status": "completed",
            "wall_latency_ms": round(wall_ms, 3),
            "total_duration_ms": round(payload.get("total_duration", 0) / 1_000_000, 3),
            "load_duration_ms": round(payload.get("load_duration", 0) / 1_000_000, 3),
            "prompt_eval_count": payload.get("prompt_eval_count"),
            "eval_count": payload.get("eval_count"),
            "generated_tokens_per_second": (
                round(payload.get("eval_count", 0) / (payload.get("eval_duration", 0) / 1_000_000_000), 2)
                if payload.get("eval_count") and payload.get("eval_duration") else None
            ),
            "model": model,
        }
    except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}", "model": model}


def measure_camera(source: str, frames: int) -> dict:
    try:
        import cv2
    except Exception as exc:
        return {"status": "unavailable", "reason": f"OpenCV unavailable: {exc}"}
    camera_source: int | str = int(source) if source.isdigit() else source
    capture = cv2.VideoCapture(camera_source)
    if not capture.isOpened():
        capture.release()
        return {"status": "unavailable", "reason": "VideoCapture could not open the requested camera source."}
    latencies = []
    try:
        for _ in range(frames):
            started = time.perf_counter()
            ok, _frame = capture.read()
            latencies.append((time.perf_counter() - started) * 1000)
            if not ok:
                return {"status": "error", "reason": "Camera returned an unsuccessful frame read.", "successful_frames": len(latencies) - 1}
        return {"status": "completed", "frames": frames, "frame_read_latency": summarize(latencies),
                "measured_fps": round(1000 / statistics.mean(latencies), 2) if statistics.mean(latencies) else None}
    finally:
        capture.release()


def measure_audio(audio_file: str, model_path: str) -> dict:
    try:
        from neurojarvis.voice.providers import VoskFileTranscriber
        transcriber = VoskFileTranscriber(model_path)
        started = time.perf_counter()
        transcript = transcriber.transcribe(audio_file, "en")
        elapsed = (time.perf_counter() - started) * 1000
        return {"status": "completed", "wall_latency_ms": round(elapsed, 3),
                "transcript_characters": len(transcript)}
    except Exception as exc:
        return {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}


def measure_gui(duration_seconds: float) -> dict:
    try:
        from PyQt5.QtCore import QEventLoop, QTimer
        from PyQt5.QtWidgets import QApplication
        from neurojarvis.interface.widgets.orb import AIOrb
    except Exception as exc:
        return {"status": "unavailable", "reason": f"PyQt5/GUI dependencies unavailable: {exc}"}
    app = QApplication.instance() or QApplication([])

    class CountingOrb(AIOrb):
        def __init__(self):
            super().__init__()
            self.paint_count = 0

        def paintEvent(self, event):
            self.paint_count += 1
            super().paintEvent(event)

    widget = CountingOrb()
    widget.show()
    loop = QEventLoop()
    QTimer.singleShot(max(250, int(duration_seconds * 1000)), loop.quit)
    started = time.perf_counter()
    loop.exec_()
    elapsed = time.perf_counter() - started
    count = widget.paint_count
    widget.close()
    app.processEvents()
    return {"status": "completed", "paint_events": count,
            "paint_events_per_second": round(count / elapsed, 2) if elapsed else None,
            "duration_seconds": round(elapsed, 3),
            "note": "Qt paint-event rate in the current session; not a GPU/display benchmark."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--messages", type=int, default=2500)
    parser.add_argument("--reads", type=int, default=100)
    parser.add_argument("--ollama", action="store_true", help="Send one real request to configured Ollama.")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="eriktonon/qwen3.8-uncensored:9b")
    parser.add_argument("--ollama-timeout", type=float, default=180.0)
    parser.add_argument("--camera-index", help="Explicit local camera index or HTTP(S) camera stream URL.")
    parser.add_argument("--camera-frames", type=int, default=60)
    parser.add_argument("--audio-file", help="Explicit mono PCM WAV for the optional English Vosk test.")
    parser.add_argument("--vosk-model", help="Explicit path to the English Vosk model.")
    parser.add_argument("--gui", action="store_true", help="Measure Qt paint event rate in the current display session.")
    parser.add_argument("--gui-seconds", type=float, default=5.0)
    parser.add_argument("--output", type=Path, help="Optional JSON output path.")
    args = parser.parse_args()

    if args.iterations < 1 or args.messages < 1 or args.reads < 1 or args.camera_frames < 1:
        parser.error("iterations, messages, reads and camera-frames must be positive")
    if bool(args.audio_file) != bool(args.vosk_model):
        parser.error("--audio-file and --vosk-model must be supplied together")

    benchmark_started = time.perf_counter()
    env, process = collect_environment()
    cpu_before = process.cpu_times() if process is not None else None
    storage = measure_storage(args.messages, args.reads)
    backend = measure_backend(args.iterations)
    startup = measure_startup(args.iterations)
    cpu_after = process.cpu_times() if process is not None else None
    benchmark_wall_seconds = time.perf_counter() - benchmark_started
    try:
        import psutil
        rss_after = process.memory_info().rss if process is not None else None
    except Exception:
        rss_after = None

    result = {
        "schema_version": 1,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": env,
        "measurements": {
            "backend_import_startup": summarize(startup),
            "process_cpu_time_seconds": round(
                (cpu_after.user + cpu_after.system) - (cpu_before.user + cpu_before.system), 6
            ) if cpu_before and cpu_after else None,
            "process_average_cpu_percent_one_core": round(
                (((cpu_after.user + cpu_after.system) - (cpu_before.user + cpu_before.system))
                 / benchmark_wall_seconds) * 100, 2
            ) if cpu_before and cpu_after and benchmark_wall_seconds > 0 else None,
            "benchmark_wall_seconds": round(benchmark_wall_seconds, 3),
            "process_rss_bytes_after_benchmark": rss_after,
            "process_rss_delta_bytes": (rss_after - env["process_rss_bytes_before_benchmark"])
            if rss_after is not None and env["process_rss_bytes_before_benchmark"] is not None else None,
            "sqlite": storage,
            "backend": backend,
            "ollama": measure_ollama(args.ollama_url, args.model, args.ollama_timeout)
            if args.ollama else {"status": "not_run", "reason": "Use --ollama to make a real local model request."},
            "camera": measure_camera(args.camera_index, args.camera_frames)
            if args.camera_index is not None else {"status": "not_run", "reason": "Camera is not accessed unless --camera-index is supplied."},
            "english_vosk": measure_audio(args.audio_file, args.vosk_model)
            if args.audio_file else {"status": "not_run", "reason": "Microphone/audio is not accessed unless --audio-file and --vosk-model are supplied."},
            "gui": measure_gui(args.gui_seconds)
            if args.gui else {"status": "not_run", "reason": "Use --gui from an active desktop session."},
        },
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
