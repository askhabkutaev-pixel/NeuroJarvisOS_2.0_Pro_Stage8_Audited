#!/usr/bin/env python3
"""Deterministic backend acceptance flows; external hardware/services are reported separately."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from neurojarvis.app.context import build_app_context
from neurojarvis.application.mode_router import ModeRequest
from neurojarvis.config import AppConfig
from neurojarvis.domain.models import AppMode


class DeterministicProvider:
    def stream_chat(self, model, messages, **kwargs):
        yield "Детерминированный ответ для проверки интеграции NeuroJarvis."

    def cancel_active(self):
        return None


class DeterministicRunner:
    """Test double: validates service persistence flow without executing learner code."""
    def run(self, code, test_cases):
        if "int(input())" not in code or "print(a + b)" not in code:
            return {"status": "failed", "passed": 0, "total": len(test_cases), "tests": [],
                    "error": "Acceptance test runner only recognizes the fixed sample solution.",
                    "sandbox": "test-double"}
        results = [{
            "id": str(case.get("id", index)), "name": str(case.get("name", f"Test {index + 1}")),
            "status": "passed", "expected": str(case.get("expected_stdout", "")),
            "actual": str(case.get("expected_stdout", "")), "error": "", "duration_ms": 0,
        } for index, case in enumerate(test_cases)]
        return {"status": "passed", "passed": len(results), "total": len(results),
                "tests": results, "sandbox": "test-double", "duration_ms": 0}


def optional_runtime() -> dict:
    result = {}
    for module in ("PyQt5", "cv2", "mediapipe", "vosk", "sounddevice", "onnxruntime", "psutil"):
        result[module] = importlib.util.find_spec(module) is not None
    return result


def run() -> dict:
    checks = {}
    with tempfile.TemporaryDirectory(prefix="neurojarvis-stage6-") as temp_dir:
        config = AppConfig()
        ctx = build_app_context(config, Path(temp_dir) / "acceptance.sqlite3", provider=DeterministicProvider())
        try:
            # Three routes through the same shared router and AI Core.
            route_outputs = {}
            for mode in (AppMode.ASSISTANT, AppMode.PROGRAMMING, AppMode.ENGLISH):
                route_outputs[mode.value] = ctx.mode_router.handle(
                    ModeRequest(mode, [{"role": "user", "content": f"Проверка режима {mode.value}"}])
                )
            chats = {
                mode.value: ctx.chat_store.list_chats(mode=mode.value)
                for mode in (AppMode.ASSISTANT, AppMode.PROGRAMMING, AppMode.ENGLISH)
            }
            checks["shared_mode_routing"] = {
                "passed": all(bool(value) for value in route_outputs.values()) and all(chats.values()),
                "route_modes": list(route_outputs),
                "chats_per_mode": {mode: len(items) for mode, items in chats.items()},
                "same_ai_core": ctx.assistant.ai_core is ctx.programming.ai_core is ctx.english.ai_core,
                "same_chat_store": ctx.mode_router.chat_store is ctx.chat_store,
                "active_mode_after_switches": ctx.mode_router.state.snapshot().mode.value,
            }

            lessons = ctx.programming.list_lessons()
            tasks = ctx.programming.list_tasks("py-basics-input-output")
            task = next(item for item in tasks if item["id"] == "py-task-sum-two")
            actual_available, actual_reason = ctx.programming.runner.availability()
            checks["programming_real_sandbox"] = {
                "available": actual_available,
                "reason": actual_reason,
                "passed": actual_available,
            }
            # Exercise the service submit/progress persistence contract using an explicit
            # fixed test double. This does NOT claim to run arbitrary learner code safely.
            ctx.programming.evaluator.runner = DeterministicRunner()
            solution = "a = int(input())\nb = int(input())\nprint(a + b)"
            submission = ctx.programming.submit(task["id"], solution)
            saved_submissions = ctx.learning.list_submissions(task["id"])
            progress = ctx.programming.get_progress()
            checks["programming_learning_flow_test_double"] = {
                "passed": submission["status"] == "passed" and submission["passed"] == submission["total"]
                          and bool(saved_submissions) and progress["attempts"] >= 1,
                "lesson_count": len(lessons), "task_count_in_first_lesson": len(tasks),
                "submission_status": submission["status"],
                "passed_tests": submission["passed"], "total_tests": submission["total"],
                "saved_submissions": len(saved_submissions), "progress_attempts": progress["attempts"],
                "runner": "deterministic test double; no student code executed",
            }

            scenarios = ctx.english.list_scenarios("A1")
            session_id = ctx.english.start_conversation("introductions", "A1")
            turn = ctx.english.send_message(session_id, "introductions", "A1", "I am agree with you.")
            ctx.english.finish_conversation(session_id)
            turns = ctx.learning.list_english_turns(session_id)
            checks["english_learning_flow"] = {
                "passed": bool(scenarios) and bool(turn["tutor_text"]) and bool(turns),
                "a1_scenarios": len(scenarios), "turns_saved": len(turns),
                "corrections": len(turn.get("corrections", [])),
                "progress": ctx.english.get_progress(),
            }

            # Verify learning data and profile persist when AppContext is rebuilt from the same DB.
            database_path = Path(temp_dir) / "acceptance.sqlite3"
        finally:
            failures = ctx.close()
        if failures:
            checks["lifecycle_shutdown"] = {"passed": False, "failures": failures}
        else:
            checks["lifecycle_shutdown"] = {"passed": True, "failures": []}

        restored = build_app_context(AppConfig(), database_path, provider=DeterministicProvider())
        try:
            checks["learning_progress_persistence"] = {
                "passed": restored.programming.get_progress()["attempts"] >= 1
                          and restored.english.get_progress()["turns"] >= 1,
                "programming_attempts": restored.programming.get_progress()["attempts"],
                "english_turns": restored.english.get_progress()["turns"],
                "profile_id": restored.learning.get_profile()["id"],
            }
        finally:
            restored.close()

    checks["optional_runtime"] = optional_runtime()
    overall = all(item.get("passed", True) for item in checks.values() if isinstance(item, dict))
    return {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "overall_backend_acceptance_passed": overall,
        "checks": checks,
        "limitations": [
            "Programming success-path persistence uses a deterministic runner test double; Docker was unavailable, so real isolated execution was not run.",
            "This is backend acceptance, not a GUI end-to-end automation test.",
            "Ollama, camera, microphone, MediaPipe gesture capture and Windows SAPI were not exercised here.",
        ],
    }


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["overall_backend_acceptance_passed"]:
        raise SystemExit(1)
