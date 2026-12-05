from __future__ import annotations

from neurojarvis.domain.models import EvaluationResult, TestCaseResult as CaseResult
from neurojarvis.modes.programming.learning import (
    CodeEvaluator, HintEngine, LessonManager, MentorEngine, MistakeAnalyzer,
    ProgressTracker, PythonLearningPath, TaskManager,
)
from neurojarvis.modes.programming.runner import DockerSandboxRunner, SandboxUnavailable


class FakeRunner:
    def run(self, code, test_cases):
        return {
            "status": "passed", "passed": len(test_cases), "total": len(test_cases),
            "tests": [{"id": case["id"], "name": case["name"], "status": "passed", "expected": case["expected_stdout"], "actual": case["expected_stdout"]} for case in test_cases],
            "sandbox": "fake-test-runner", "duration_ms": 4,
        }


def test_curriculum_and_task_catalog_are_seeded(repository):
    lessons = LessonManager(repository)
    tasks = TaskManager(repository)
    assert len(lessons.list_lessons()) >= 3
    task = tasks.get("py-task-sum-two")
    assert task is not None
    assert len(task.test_cases) == 3


def test_hint_engine_reveals_hints_progressively(repository):
    task = TaskManager(repository).get("py-task-sum-two")
    hint_engine = HintEngine(repository)
    assert hint_engine.next_hint(task, 0)["level"] == 1
    assert hint_engine.next_hint(task, 1)["level"] == 2


def test_code_evaluator_records_results_and_progress(repository):
    task = TaskManager(repository).get("py-task-sum-two")
    evaluator = CodeEvaluator(FakeRunner(), repository)
    result = evaluator.evaluate(task, "print('ok')")
    assert result.success
    progress = ProgressTracker(repository).record(task, result)
    assert progress["attempts"] == 1
    assert len(repository.list_submissions(task.id)) == 1


def test_mentor_withholds_solution_by_default_but_reveals_on_explicit_request(repository):
    task = TaskManager(repository).get("py-task-sum-two")
    mentor = MentorEngine()
    guidance = mentor.guide(task, "", attempt=0, reveal_solution=False)
    assert guidance != task.solution
    solution = mentor.guide(task, "", attempt=0, reveal_solution=True)
    assert solution == task.solution


def test_mistake_analyzer_classifies_runtime_errors():
    result = EvaluationResult(
        status="failed", passed=0, total=1,
        tests=(CaseResult("x", "Name test", "error", "", "", "NameError: name 'x' is not defined"),),
    )
    mistakes = MistakeAnalyzer().analyze(result)
    assert mistakes[0]["signature"] == "name"


def test_python_learning_path_recommends_next_topic(repository):
    lessons = LessonManager(repository)
    tasks = TaskManager(repository)
    progress = ProgressTracker(repository)
    path = PythonLearningPath(lessons, tasks, progress)
    level = path.assess_level({"py-place-vars": "b", "py-place-if": "b"})
    assert level["approximate"] is True
    assert level["correct"] == 1
    assert path.next_task().id == "py-task-sum-two"


def test_runner_fails_closed_when_docker_missing(monkeypatch):
    runner = DockerSandboxRunner()
    runner.docker_path = None
    available, message = runner.availability()
    assert not available
    assert "Docker" in message
    try:
        runner.run("print('unsafe fallback')", [{"id": "1", "name": "one", "expected_stdout": "unsafe fallback\n"}])
    except SandboxUnavailable:
        pass
    else:
        raise AssertionError("Runner must not use a local subprocess fallback")


def test_sandbox_wrapper_compiles_and_contains_process_restrictions():
    from neurojarvis.modes.programming.runner import _WRAPPER
    compile(_WRAPPER, "<neurojarvis-sandbox-wrapper>", "exec")
    assert "PR_SET_SECCOMP" in _WRAPPER
    assert "AUDIT_ARCH_X86_64" in _WRAPPER
    assert "0x40000000" in _WRAPPER  # x32 ABI syscall number guard
    assert "io_uring" in _WRAPPER
    assert "execve" in _WRAPPER


def test_unavailable_sandbox_submission_is_saved_but_not_counted_as_mistake(repository):
    from neurojarvis.modes.programming.learning import CodeEvaluator
    from neurojarvis.modes.programming.runner import SandboxUnavailable

    class MissingSandbox:
        def run(self, code, test_cases):
            raise SandboxUnavailable("Docker is not installed")

    task = TaskManager(repository).get("py-task-sum-two")
    result = CodeEvaluator(MissingSandbox(), repository).evaluate(task, "print(2)")
    assert result.status == "unavailable"
    assert len(repository.list_submissions(task.id)) == 1
    assert MistakeAnalyzer().analyze(result) == []


def test_infrastructure_errors_are_not_recorded_as_student_mistakes():
    result = EvaluationResult(
        status="error", passed=0, total=3, tests=(),
        error="Docker daemon failed", sandbox="docker",
    )
    assert MistakeAnalyzer().analyze(result) == []


def test_python_placement_assessment_is_persisted(repository):
    path = PythonLearningPath(LessonManager(repository), TaskManager(repository), ProgressTracker(repository))
    assessment = path.assess_level({"py-place-vars": "b", "py-place-if": "b", "py-place-range": "b"})
    saved = repository.get_latest_programming_assessment()
    assert assessment["approximate"] is True
    assert saved["level"] == assessment["level"]
    assert saved["evidence"]["correct"] == 2


def test_beginner_curriculum_has_multiple_difficulty_levels(repository):
    tasks = TaskManager(repository)
    assert len(LessonManager(repository).list_lessons()) >= 7
    difficulties = {task.difficulty for task in (tasks.get(task_id) for task_id in (
        "py-task-sum-two", "py-task-list-sum", "py-task-fizzbuzz"
    )) if task is not None}
    assert difficulties == {1, 2, 3}


def test_programming_service_exposes_curriculum_without_solution_leaks(repository):
    from neurojarvis.modes.programming.service import ProgrammingModeService

    service = ProgrammingModeService(repository)
    lessons = service.list_lessons()
    tasks = service.list_tasks("py-basics-input-output")
    assert lessons and tasks
    assert all("solution" not in item for item in service.list_tasks())
    questions = service.assessment_questions()
    assert len(questions) >= 5
    assert "correct" not in questions[0]
    assessed = service.assess_level({"py-place-vars": "b", "py-place-range": "b"})
    assert assessed["correct"] == 2
    assert service.get_progress()["attempts"] == 0
    assert service.next_task()["id"] == "py-task-sum-two"


def test_placement_scoring_is_server_side_and_rejects_client_correctness_flags(repository):
    import pytest

    path = PythonLearningPath(LessonManager(repository), TaskManager(repository), ProgressTracker(repository))
    with pytest.raises(ValueError):
        path.assess_level({"py-place-vars": True})
    with pytest.raises(ValueError):
        path.assess_level({"made-up-question": "a"})
    questions = path.assessment_questions()
    assert all("correct" not in item for item in questions)
    assert all("correct" not in item["options"] for item in questions)


def test_placement_score_uses_known_answer_key(repository):
    path = PythonLearningPath(LessonManager(repository), TaskManager(repository), ProgressTracker(repository))
    answers = {item["id"]: item["correct"] for item in __import__(
        "neurojarvis.modes.programming.curriculum", fromlist=["PLACEMENT_QUESTIONS"]
    ).PLACEMENT_QUESTIONS}
    result = path.assess_level(answers)
    assert result["correct"] == result["total"] == len(answers)
    assert result["level"] == "intermediate"


def test_hint_requests_publish_event_metadata(repository):
    from neurojarvis.app.events import EventBus
    from neurojarvis.modes.programming.service import ProgrammingModeService

    events = EventBus()
    seen = []
    events.subscribe("programming.hint.created", lambda event: seen.append(event.payload))
    service = ProgrammingModeService(repository, events=events)
    hint = service.hint("py-task-sum-two")
    assert seen == [{"task_id": "py-task-sum-two", "level": hint["level"]}]


def test_hint_history_is_queryable(repository):
    from neurojarvis.modes.programming.service import ProgrammingModeService

    service = ProgrammingModeService(repository)
    service.hint("py-task-sum-two")
    history = service.hint_history("py-task-sum-two")
    assert len(history) == 1
    assert history[0]["task_id"] == "py-task-sum-two"
    assert history[0]["level"] == 1


def test_mentor_never_implies_unavailable_code_was_executed(repository):
    from neurojarvis.domain.models import EvaluationResult
    from neurojarvis.modes.programming.learning import MentorEngine

    class MustNotBeCalledAI:
        def generate(self, *args, **kwargs):
            raise AssertionError("AI must not describe a sandbox result when code was not run")

    task = TaskManager(repository).get("py-task-sum-two")
    assert task is not None
    message = MentorEngine(MustNotBeCalledAI()).guide(
        task, "print('hello')", EvaluationResult("unavailable", 0, 1, (), error="Docker missing"),
    )
    assert "Код не запускался" in message


def test_hint_progression_uses_saved_history_not_client_cursor(repository):
    service = __import__("neurojarvis.modes.programming.service", fromlist=["ProgrammingModeService"]).ProgrammingModeService(repository)
    first = service.hint("py-task-sum-two", previous_level=999)
    second = service.hint("py-task-sum-two", previous_level=0)
    assert first["level"] == 1
    assert second["level"] == 2


def test_programming_service_exposes_sequenced_path_and_lesson_content(repository):
    from neurojarvis.modes.programming.service import ProgrammingModeService

    service = ProgrammingModeService(repository)
    path = service.get_learning_path()
    assert path[0]["status"] == "next"
    assert all(item["status"] == "locked" for item in path[1:])
    lesson = service.get_lesson(path[0]["id"])
    assert lesson["content"]["explanation"]
    assert lesson["content"]["objectives"]


def test_progress_exposes_derived_achievements_and_submission_history(repository):
    from neurojarvis.modes.programming.service import ProgrammingModeService

    service = ProgrammingModeService(repository, runner=FakeRunner())
    task = "py-task-sum-two"
    service.submit(task, "a = int(input())\nb = int(input())\nprint(a + b)")
    progress = service.get_progress()
    history = service.submission_history(task)
    unlocked = {item["id"] for item in progress["achievements"] if item["unlocked"]}
    assert "first_attempt" in unlocked
    assert len(history) == 1
    assert "print(a + b)" in history[0]["code"]


def test_programming_service_rejects_submission_from_locked_lesson(repository):
    import pytest
    from neurojarvis.modes.programming.service import ProgrammingModeService

    service = ProgrammingModeService(repository, runner=FakeRunner())
    path = service.get_learning_path()
    assert path[0]["status"] == "next"
    assert path[1]["status"] == "locked"
    with pytest.raises(PermissionError):
        service.submit("py-task-even-odd", "print('I should not be evaluated')")

    completed = service.submit("py-task-sum-two", "print(2)")
    assert completed["status"] == "passed"
    updated = service.get_learning_path()
    assert updated[0]["status"] == "completed"
    assert updated[1]["status"] == "next"
