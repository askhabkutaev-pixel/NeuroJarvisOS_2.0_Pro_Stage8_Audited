from __future__ import annotations

from typing import Any

from neurojarvis.ai.core import AICore
from neurojarvis.app.events import EventBus
from neurojarvis.domain.models import AppMode
from neurojarvis.application.mode_router import ModeRequest
from neurojarvis.storage.learning_repository import LearningRepository
from .learning import CodeEvaluator, HintEngine, LessonManager, MentorEngine, MistakeAnalyzer, ProgressTracker, PythonLearningPath, TaskManager
from .runner import DockerSandboxRunner, SandboxLimits


class ProgrammingModeService:
    def __init__(
        self, repository: LearningRepository, ai_core: AICore | None = None,
        events: EventBus | None = None, runner: DockerSandboxRunner | None = None,
    ) -> None:
        self.repository = repository
        self.ai_core = ai_core
        self.events = events or EventBus()
        self.lessons = LessonManager(repository)
        self.tasks = TaskManager(repository)
        self.runner = runner or DockerSandboxRunner(SandboxLimits())
        self.evaluator = CodeEvaluator(self.runner, repository)
        self.hints = HintEngine(repository)
        self.mistakes = MistakeAnalyzer()
        self.progress = ProgressTracker(repository)
        self.mentor = MentorEngine(ai_core)
        self.learning_path = PythonLearningPath(self.lessons, self.tasks, self.progress)

    def list_lessons(self) -> list[dict[str, Any]]:
        """Return the ordered Python curriculum for an editor or lesson browser."""
        return self.lessons.list_lessons()

    def get_lesson(self, lesson_id: str) -> dict[str, Any] | None:
        return self.lessons.get_lesson(lesson_id)

    def get_learning_path(self) -> list[dict[str, Any]]:
        """Return lessons annotated with next/locked/completed progress state."""
        return self.learning_path.get_path()

    def list_tasks(self, lesson_id: str | None = None) -> list[dict[str, Any]]:
        """Return task metadata without exposing reference solutions to the UI."""
        if lesson_id is not None and self.get_lesson(lesson_id) is None:
            raise KeyError(lesson_id)
        from .curriculum import TASKS
        tasks = (self.tasks.list_for_lesson(lesson_id) if lesson_id is not None else
                 [self.tasks.get(item.id) for item in TASKS])
        result: list[dict[str, Any]] = []
        for task in tasks:
            if task is None:
                continue
            result.append({
                "id": task.id, "lesson_id": task.lesson_id, "title": task.title,
                "description": task.description, "starter_code": task.starter_code,
                "difficulty": task.difficulty, "topic": task.topic,
                "test_count": len(task.test_cases), "hints_count": len(task.hints),
            })
        return result

    def assessment_questions(self) -> list[dict[str, Any]]:
        return self.learning_path.assessment_questions()

    def assess_level(self, answers: dict[str, str]) -> dict[str, Any]:
        result = self.learning_path.assess_level(answers)
        self.events.publish("programming.level.assessed", result, AppMode.PROGRAMMING.value)
        return result

    def get_progress(self) -> dict[str, Any]:
        return self.progress.overview()

    def submission_history(self, task_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """Return this learner's persisted code attempts, newest first."""
        return self.repository.list_submissions(task_id=task_id, limit=limit)

    def review_recommendations(self) -> list[dict[str, Any]]:
        return self.learning_path.review_recommendations()

    def next_task(self) -> dict[str, Any] | None:
        task = self.learning_path.next_task()
        if task is None:
            return None
        return next((item for item in self.list_tasks() if item["id"] == task.id), None)

    def submit(self, task_id: str, code: str) -> dict[str, Any]:
        task = self.tasks.get(task_id)
        if task is None:
            raise KeyError(task_id)
        lesson_state = next(
            (item for item in self.learning_path.get_path() if item["id"] == task.lesson_id),
            None,
        )
        if lesson_state is None:
            raise RuntimeError("Задание не связано с уроком учебного маршрута.")
        if lesson_state.get("status") == "locked":
            raise PermissionError("Сначала заверши предыдущую тему Python.")
        evaluation = self.evaluator.evaluate(task, code)
        infrastructure_unavailable = evaluation.status == "unavailable" or (evaluation.status == "error" and not evaluation.tests)
        progress = (
            self.progress.record(task, evaluation)
            if not infrastructure_unavailable
            else self.repository.get_programming_progress(task.topic)
        )
        mistakes = self.mistakes.analyze(evaluation)
        for mistake in mistakes:
            self.repository.record_mistake("programming", task.topic, mistake["signature"], mistake["explanation"])
        mentor_feedback = self.mentor.guide(task, code, evaluation, attempt=len(self.repository.list_submissions(task.id)))
        result = {
            "task_id": task.id, "status": evaluation.status, "passed": evaluation.passed,
            "total": evaluation.total, "tests": [
                {"id": t.test_id, "name": t.name, "status": t.status,
                 "expected": t.expected, "actual": t.actual, "error": t.error, "duration_ms": t.duration_ms}
                for t in evaluation.tests
            ],
            "error": evaluation.error, "sandbox": evaluation.sandbox,
            "mistakes": mistakes, "mentor_feedback": mentor_feedback, "progress": progress,
        }
        self.events.publish("programming.submission.completed", result, AppMode.PROGRAMMING.value)
        return result

    def handle(self, request: ModeRequest) -> str:
        context = dict(request.context)
        context.setdefault("learning_progress", self.progress.overview())
        context.setdefault("active_learning_path", self.learning_path.get_path())
        if self.ai_core:
            return self.ai_core.generate(AppMode.PROGRAMMING, request.messages, context=context, profile=request.profile)
        return "Я наставник по Python. Выбери урок или задачу, попробуй решить её, а затем отправь код на проверку."

    def hint(self, task_id: str, previous_level: int = 0) -> dict[str, Any]:
        task = self.tasks.get(task_id)
        if task is None:
            raise KeyError(task_id)
        result = self.hints.next_hint(task, previous_level)
        self.events.publish(
            "programming.hint.created",
            {"task_id": task.id, "level": result["level"]},
            AppMode.PROGRAMMING.value,
        )
        return result

    def hint_history(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self.hints.history(task_id, limit)

    def mentor_message(self, task_id: str, code: str, reveal_solution: bool = False) -> str:
        task = self.tasks.get(task_id)
        if task is None:
            raise KeyError(task_id)
        attempts = len(self.repository.list_submissions(task_id))
        return self.mentor.guide(task, code, attempt=attempts, reveal_solution=reveal_solution)
