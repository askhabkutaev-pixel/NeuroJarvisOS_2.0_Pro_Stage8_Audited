from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict
from typing import Any

from neurojarvis.ai.core import AICore, ProviderUnavailable
from neurojarvis.domain.models import AppMode, EvaluationResult, LearningTask, TestCase, TestCaseResult
from neurojarvis.storage.learning_repository import LearningRepository
from .curriculum import LESSONS, PLACEMENT_QUESTIONS, TASKS
from .runner import CodeRunner, SandboxUnavailable


class LessonManager:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository
        for lesson in LESSONS:
            self.repository.save_lesson(lesson, "programming")

    def list_lessons(self) -> list[dict[str, Any]]:
        return self.repository.list_lessons("programming")

    def get_lesson(self, lesson_id: str) -> dict[str, Any] | None:
        return next((item for item in self.list_lessons() if item["id"] == lesson_id), None)


class TaskManager:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository
        # Task foreign keys require lesson rows even when TaskManager is used standalone.
        for lesson in LESSONS:
            self.repository.save_lesson(lesson, "programming")
        for task in TASKS:
            self.repository.save_task(self._serialize(task))

    @staticmethod
    def _serialize(task: LearningTask) -> dict[str, Any]:
        return {
            "id": task.id, "lesson_id": task.lesson_id, "title": task.title,
            "description": task.description, "starter_code": task.starter_code,
            "difficulty": task.difficulty, "topic": task.topic,
            "test_cases": [asdict(test) for test in task.test_cases],
            "hints": list(task.hints), "solution": task.solution,
        }

    @staticmethod
    def _deserialize(data: dict[str, Any]) -> LearningTask:
        tests = tuple(TestCase(**item) for item in data.get("test_cases", []))
        return LearningTask(
            id=data["id"], lesson_id=data["lesson_id"], title=data["title"],
            description=data["description"], starter_code=data.get("starter_code", ""),
            difficulty=int(data.get("difficulty", 1)), topic=data.get("topic", "general"),
            test_cases=tests, hints=tuple(data.get("hints", [])), solution=data.get("solution"),
        )

    def get(self, task_id: str) -> LearningTask | None:
        item = self.repository.get_task(task_id)
        return self._deserialize(item) if item else None

    def list_for_lesson(self, lesson_id: str) -> list[LearningTask]:
        return [task for task in TASKS if task.lesson_id == lesson_id]

    def recommend(self, progress: list[dict[str, Any]]) -> LearningTask:
        completed_topics = {item["topic"] for item in progress if item.get("completed")}
        for task in TASKS:
            if task.topic not in completed_topics:
                return task
        return TASKS[-1]


class MistakeAnalyzer:
    _PATTERNS = (
        (re.compile(r"SyntaxError"), "syntax", "Проверь синтаксис: скобки, двоеточия, кавычки и отступы."),
        (re.compile(r"NameError"), "name", "Похоже, имя переменной или функции не определено либо написано с ошибкой."),
        (re.compile(r"TypeError"), "type", "Проверь типы значений и то, какие аргументы принимает операция или функция."),
        (re.compile(r"ValueError"), "value", "Проверь формат входных данных и преобразования типов."),
        (re.compile(r"IndexError"), "index", "Проверь границы списка: последний индекс равен len(список) - 1."),
        (re.compile(r"IndentationError"), "indentation", "В Python отступы определяют блоки. Используй одинаковые отступы, обычно 4 пробела."),
        (re.compile(r"Превышено время выполнения|TimeoutError", re.IGNORECASE), "timeout", "Решение не завершилось за отведённое время. Проверь бесконечные циклы и сложность алгоритма."),
        (re.compile(r"Превышен лимит вывода", re.IGNORECASE), "output_limit", "Программа вывела слишком много данных. Проверь цикл вывода и ограничь количество результатов."),
    )

    def analyze(self, evaluation: EvaluationResult) -> list[dict[str, str]]:
        if evaluation.status == "unavailable" or (evaluation.status == "error" and not evaluation.tests):
            return []  # Infrastructure failures are not learner mistakes.
        mistakes: list[dict[str, str]] = []
        for result in evaluation.tests:
            if result.status == "passed":
                continue
            message = result.error or "Ожидаемый и фактический вывод различаются."
            signature, explanation = "output_mismatch", "Сравни фактический вывод с ожидаемым: проверь порядок, формат и граничные случаи."
            for pattern, key, description in self._PATTERNS:
                if pattern.search(message):
                    signature, explanation = key, description
                    break
            mistakes.append({"signature": signature, "explanation": explanation, "test": result.name, "message": message})
        return mistakes


class HintEngine:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository

    def next_hint(self, task: LearningTask, previous_level: int | None = None) -> dict[str, Any]:
        # The persisted sequence is authoritative. A UI/client cannot skip directly
        # to the final hint by submitting an inflated previous_level value.
        history = self.repository.list_hints(task.id, limit=1)
        last_level = int(history[0]["level"]) if history else 0
        level = min(last_level + 1, len(task.hints))
        if level <= 0:
            text = "Разбей задачу на маленькие шаги: какие данные нужно прочитать, что вычислить и что вывести?"
            level = 1
        else:
            text = task.hints[level - 1]
        self.repository.save_hint(task.id, level, text)
        return {"task_id": task.id, "level": level, "text": text, "has_more": level < len(task.hints)}

    def history(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self.repository.list_hints(task_id, limit)


class ProgressTracker:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository

    def record(self, task: LearningTask, result: EvaluationResult) -> dict[str, Any]:
        mistakes = result.total > result.passed or result.status != "passed"
        return self.repository.update_programming_progress(
            task.topic, completed=result.success, mistake=mistakes, task_id=task.id,
        )

    def overview(self) -> dict[str, Any]:
        items = self.repository.get_programming_progress()
        assert isinstance(items, list)
        completed_topics = sum(1 for item in items if item.get("completed"))
        attempts = sum(int(item.get("attempts", 0)) for item in items)
        milestones = (
            ("first_attempt", "Первая попытка", attempts >= 1),
            ("first_topic", "Первая тема завершена", completed_topics >= 1),
            ("five_topics", "Пять тем завершено", completed_topics >= 5),
            ("ten_attempts", "Десять решений отправлено", attempts >= 10),
        )
        achievements = [
            {"id": key, "title": title, "unlocked": unlocked}
            for key, title, unlocked in milestones
        ]
        return {
            "topics": items,
            "completed_topics": completed_topics,
            "attempts": attempts,
            "mistakes": sum(int(item.get("mistake_count", 0)) for item in items),
            "achievements": achievements,
            "latest_assessment": self.repository.get_latest_programming_assessment(),
        }


class CodeEvaluator:
    def __init__(self, runner: CodeRunner, repository: LearningRepository | None = None) -> None:
        self.runner = runner
        self.repository = repository

    def evaluate(self, task: LearningTask, code: str) -> EvaluationResult:
        cases = [asdict(case) for case in task.test_cases]
        try:
            raw = self.runner.run(code, cases)
        except SandboxUnavailable as exc:
            result = EvaluationResult("unavailable", 0, len(cases), (), error=str(exc), sandbox="unavailable")
            if self.repository:
                self.repository.save_submission(task.id, code, asdict(result))
            return result
        tests = tuple(
            TestCaseResult(
                test_id=str(item.get("id", "")), name=str(item.get("name", "Test")),
                status=str(item.get("status", "error")), expected=str(item.get("expected", "")),
                actual=str(item.get("actual", "")), error=str(item.get("error", "")),
                duration_ms=int(item.get("duration_ms", 0)),
            ) for item in raw.get("tests", [])
        )
        result = EvaluationResult(
            status=str(raw.get("status", "error")), passed=int(raw.get("passed", 0)),
            total=int(raw.get("total", len(cases))), tests=tests,
            stdout=str(raw.get("stdout", "")), stderr=str(raw.get("stderr", "")),
            error=str(raw.get("error", "")), sandbox=str(raw.get("sandbox", "unknown")),
            duration_ms=int(raw.get("duration_ms", 0)),
        )
        if self.repository:
            self.repository.save_submission(task.id, code, asdict(result))
        return result


class MentorEngine:
    def __init__(self, ai_core: AICore | None = None) -> None:
        self.ai_core = ai_core

    def guide(self, task: LearningTask, code: str, evaluation: EvaluationResult | None = None, *, attempt: int = 0, reveal_solution: bool = False) -> str:
        if reveal_solution:
            return task.solution or "Для этой задачи готовое решение пока не добавлено."
        if evaluation and evaluation.status == "unavailable":
            return "Проверка кода пока недоступна: изолированный Docker runner не настроен. Код не запускался; результат тестов не оценивался."
        if self.ai_core:
            context = {
                "task": task.description,
                "student_code": code[:8000],
                "evaluation": self._evaluation_context(evaluation),
                "attempt": attempt,
                "policy": "Не выдавай полный код решения. Дай один следующий шаг и вопрос ученику.",
            }
            try:
                return self.ai_core.generate(
                    AppMode.PROGRAMMING,
                    [{"role": "user", "content": "Помоги мне разобраться с задачей и моей попыткой."}],
                    context=context,
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Programming mentor AI provider failed; using deterministic guidance"
                )
        if evaluation and evaluation.success:
            return "Отлично: все тесты пройдены. Объясни своими словами, почему решение работает, и попробуй оценить его сложность."
        if evaluation and evaluation.tests:
            failed = next((item for item in evaluation.tests if item.status != "passed"), None)
            if failed:
                return f"Тест «{failed.name}» не пройден. {failed.error or 'Сравни ожидаемый и фактический вывод.'} Какой шаг алгоритма может давать такое отличие?"
        return "Сначала выдели входные данные, затем нужное действие и ожидаемый вывод. Какой самый маленький шаг ты можешь реализовать прямо сейчас?"

    @staticmethod
    def _evaluation_context(evaluation: EvaluationResult | None) -> dict[str, Any] | None:
        if not evaluation:
            return None
        return {
            "status": evaluation.status, "passed": evaluation.passed, "total": evaluation.total,
            "tests": [{"name": t.name, "status": t.status, "expected": t.expected, "actual": t.actual, "error": t.error} for t in evaluation.tests],
            "error": evaluation.error,
        }


class PythonLearningPath:
    def __init__(self, lessons: LessonManager, tasks: TaskManager, progress: ProgressTracker) -> None:
        self.lessons = lessons
        self.tasks = tasks
        self.progress = progress

    def assessment_questions(self) -> list[dict[str, Any]]:
        """Return placement questions without exposing the answer key to the UI."""
        return [
            {
                "id": item["id"], "topic": item["topic"],
                "difficulty": item["difficulty"], "prompt": item["prompt"],
                "options": dict(item["options"]),
            }
            for item in PLACEMENT_QUESTIONS
        ]

    def assess_level(self, answers: dict[str, str]) -> dict[str, Any]:
        """Score selected option IDs on the server; clients cannot submit correctness flags."""
        if not isinstance(answers, dict) or not answers:
            raise ValueError("Ответьте хотя бы на один вопрос диагностического теста.")
        answer_key = {item["id"]: item for item in PLACEMENT_QUESTIONS}
        unknown = set(answers) - set(answer_key)
        if unknown:
            raise ValueError(f"Неизвестные вопросы: {', '.join(sorted(map(str, unknown)))}")
        normalized: dict[str, str] = {}
        correct = 0
        for question_id, selected in answers.items():
            question = answer_key[question_id]
            if not isinstance(selected, str) or selected not in question["options"]:
                raise ValueError(f"Недопустимый вариант ответа для {question_id}.")
            normalized[question_id] = selected
            correct += int(selected == question["correct"])
        total = len(normalized)
        ratio = correct / total
        level = "beginner" if ratio < 0.4 else "elementary" if ratio < 0.75 else "intermediate"
        result = {
            "level": level, "score": round(ratio, 3), "correct": correct,
            "total": total, "approximate": True,
            "topic_results": {
                answer_key[qid]["topic"]: normalized[qid] == answer_key[qid]["correct"]
                for qid in normalized
            },
        }
        self.progress.repository.save_programming_assessment(level, ratio, {
            "correct": correct, "total": total, "answers": normalized,
            "topic_results": result["topic_results"],
        })
        return result

    def get_path(self) -> list[dict[str, Any]]:
        overview = self.progress.overview()
        completed = {item["topic"] for item in overview["topics"] if item.get("completed")}
        path: list[dict[str, Any]] = []
        next_assigned = False
        for lesson in self.lessons.list_lessons():
            if lesson["topic"] in completed:
                status = "completed"
            elif not next_assigned:
                status = "next"
                next_assigned = True
            else:
                status = "locked"
            path.append({**lesson, "status": status})
        return path

    def review_recommendations(self) -> list[dict[str, Any]]:
        progress = self.progress.overview()["topics"]
        repeated = self.progress.repository.list_mistakes("programming")
        by_topic: dict[str, int] = {}
        for mistake in repeated:
            by_topic[mistake["topic"]] = by_topic.get(mistake["topic"], 0) + int(mistake["occurrences"])
        recommendations = []
        for item in progress:
            count = by_topic.get(item["topic"], 0)
            if count >= 2 or (int(item.get("attempts", 0)) >= 3 and not item.get("completed")):
                recommendations.append({
                    "topic": item["topic"], "attempts": item.get("attempts", 0),
                    "repeated_mistakes": count,
                    "reason": "Повтори тему: в ней регулярно встречаются ошибки." if count >= 2 else "Попробуй разобрать тему ещё раз с наставником.",
                })
        return recommendations

    def next_task(self) -> LearningTask:
        recommendations = self.review_recommendations()
        if recommendations:
            review_topics = {item["topic"] for item in recommendations}
            task = next((item for item in TASKS if item.topic in review_topics), None)
            if task:
                return task
        progress = self.progress.repository.get_programming_progress()
        assert isinstance(progress, list)
        return self.tasks.recommend(progress)
