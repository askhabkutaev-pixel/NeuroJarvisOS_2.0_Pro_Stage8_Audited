from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AppMode(StrEnum):
    ASSISTANT = "assistant"
    PROGRAMMING = "programming"
    ENGLISH = "english"


class CEFRLevel(StrEnum):
    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"


@dataclass(slots=True, frozen=True)
class UserProfile:
    id: str = "local"
    display_name: str = "Ученик"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)


@dataclass(slots=True, frozen=True)
class TestCase:
    id: str
    name: str
    stdin: str = ""
    expected_stdout: str = ""


@dataclass(slots=True, frozen=True)
class LearningTask:
    id: str
    lesson_id: str
    title: str
    description: str
    starter_code: str
    difficulty: int
    topic: str
    test_cases: tuple[TestCase, ...]
    hints: tuple[str, ...] = ()
    solution: str | None = None


@dataclass(slots=True, frozen=True)
class TestCaseResult:
    test_id: str
    name: str
    status: str
    expected: str
    actual: str
    error: str = ""
    duration_ms: int = 0


@dataclass(slots=True, frozen=True)
class EvaluationResult:
    status: str
    passed: int
    total: int
    tests: tuple[TestCaseResult, ...]
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    sandbox: str = "unavailable"
    duration_ms: int = 0

    @property
    def success(self) -> bool:
        return self.status == "passed" and self.total > 0 and self.passed == self.total


@dataclass(slots=True, frozen=True)
class Hint:
    task_id: str
    level: int
    text: str


@dataclass(slots=True, frozen=True)
class GrammarIssue:
    original: str
    correction: str
    explanation: str
    category: str


@dataclass(slots=True, frozen=True)
class TutorTurn:
    session_id: str
    user_text: str
    tutor_text: str
    corrections: tuple[GrammarIssue, ...] = ()
    suggested_vocabulary: tuple[dict[str, str], ...] = ()
    level: CEFRLevel = CEFRLevel.A1
    scenario: str = "daily_conversation"
    metadata: dict[str, Any] = field(default_factory=dict)
