from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from neurojarvis.domain.models import CEFRLevel
from neurojarvis.storage.learning_repository import LearningRepository
from neurojarvis.voice.providers import TranscriptionProvider, SpeechSynthesisProvider
from .scenarios import SCENARIOS


ENGLISH_LESSONS: tuple[dict[str, Any], ...] = (
    {
        "id": "en-a1-be-verb", "title": "A1 · Verb to be", "topic": "grammar_be",
        "level": "A1", "order_index": 1,
        "content": {
            "summary": "Используй am / is / are, чтобы говорить о себе и других.",
            "grammar": "I am · You are · He/She/It is · We/They are",
            "explanation": "В английском предложении обычно нужен глагол be. С местоимением I используется am, с he/she/it — is, с you/we/they — are.",
            "vocabulary": ["ready — готов", "student — ученик", "from — из"],
            "prompt": "Complete the sentence: I ___ ready.",
            "accepted_answers": ["am"],
        },
    },
    {
        "id": "en-a2-past-simple", "title": "A2 · Past Simple", "topic": "past_simple",
        "level": "A2", "order_index": 2,
        "content": {
            "summary": "Говори о завершённых действиях в прошлом.",
            "grammar": "Regular verbs: work → worked. Irregular verbs: go → went.",
            "explanation": "В утвердительных предложениях Past Simple использует вторую форму глагола. Для вопросов и отрицаний обычно нужны did / didn't и базовая форма.",
            "vocabulary": ["yesterday — вчера", "arrive — прибывать", "choose — выбирать"],
            "prompt": "Complete the sentence: Yesterday, we ___ to the museum. (go)",
            "accepted_answers": ["went"],
        },
    },
    {
        "id": "en-b1-present-perfect", "title": "B1 · Present Perfect", "topic": "present_perfect",
        "level": "B1", "order_index": 3,
        "content": {
            "summary": "Связывай прошлый опыт с настоящим.",
            "grammar": "have / has + past participle",
            "explanation": "Present Perfect часто описывает опыт или результат, важный сейчас. Используй since для точки начала и for для продолжительности.",
            "vocabulary": ["experience — опыт", "already — уже", "since — с (момента)"],
            "prompt": "Complete the sentence: I have lived here ___ 2020.",
            "accepted_answers": ["since"],
        },
    },
    {
        "id": "en-b2-conditionals", "title": "B2 · Second Conditional", "topic": "second_conditional",
        "level": "B2", "order_index": 4,
        "content": {
            "summary": "Обсуждай гипотетические ситуации и их последствия.",
            "grammar": "If + Past Simple, would + base verb",
            "explanation": "Second Conditional описывает воображаемую или маловероятную ситуацию в настоящем/будущем. После would используется базовая форма глагола.",
            "vocabulary": ["unlikely — маловероятный", "opportunity — возможность", "improve — улучшать"],
            "prompt": "Complete the sentence: If I had more time, I ___ read more books.",
            "accepted_answers": ["would"],
        },
    },
    {
        "id": "en-c1-linking", "title": "C1 · Linking adverbs", "topic": "linking_adverbs",
        "level": "C1", "order_index": 5,
        "content": {
            "summary": "Связывай аргументы точными академическими связками.",
            "grammar": "therefore · nevertheless · consequently · moreover",
            "explanation": "Linking adverbs показывают логическую связь между предложениями. Therefore вводит следствие, nevertheless — противопоставление, moreover — дополнительный аргумент.",
            "vocabulary": ["evidence — доказательство", "tentative — предварительный", "consequently — следовательно"],
            "prompt": "Choose the result linker: The data was incomplete; ___, the team delayed its conclusion.",
            "accepted_answers": ["therefore", "consequently"],
        },
    },
)


def _normalize_answer(value: str) -> str:
    return " ".join(str(value).strip().casefold().strip(".,!?;:").split())


class VocabularyManager:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository

    def add_word(self, word: str, translation: str, example: str = "", level: CEFRLevel | str = CEFRLevel.A1) -> str:
        return self.repository.add_vocabulary(word, translation, example, CEFRLevel(level).value)

    def due_words(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.repository.list_vocabulary(due_only=True, limit=limit)

    def all_words(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.repository.list_vocabulary(due_only=False, limit=limit)

    def review(self, word_id: str, quality: int) -> dict[str, Any]:
        return self.repository.review_vocabulary(word_id, quality)


class PronunciationTrainer:
    def __init__(self, recognizer: TranscriptionProvider | None = None, repository: LearningRepository | None = None) -> None:
        self.recognizer = recognizer
        self.repository = repository

    def assess(self, audio_path: str, expected_text: str, level: CEFRLevel | str = CEFRLevel.A1) -> dict[str, Any]:
        if not expected_text.strip():
            raise ValueError("Expected pronunciation text cannot be empty")
        if self.recognizer is None:
            return {"status": "unavailable", "message": "Англоязычный STT-провайдер не настроен. Русская Vosk-модель не используется для оценки английского произношения."}
        try:
            if not self.recognizer.supports_language("en"):
                return {"status": "unavailable", "message": "Англоязычный STT-провайдер не настроен. Русская Vosk-модель не используется для оценки английского произношения."}
            transcript = self.recognizer.transcribe(audio_path, "en")
        except Exception as exc:
            return {"status": "error", "message": f"Не удалось распознать английскую речь: {type(exc).__name__}: {exc}"}
        if not transcript.strip():
            return {"status": "empty_transcript", "message": "Не удалось распознать речь. Попробуй записать фразу ещё раз."}
        expected = " ".join(expected_text.lower().split())
        actual = " ".join(transcript.lower().split())
        similarity = SequenceMatcher(None, expected, actual).ratio()
        result = {
            "status": "completed", "transcript": transcript,
            "similarity": round(similarity, 3),
            "feedback": "Good match. Keep practising." if similarity >= 0.9 else "Compare the transcript with the target phrase and practise the words that differ.",
        }
        if self.repository is not None:
            from uuid import uuid4
            exercise_id = uuid4().hex
            self.repository.save_english_exercise(exercise_id, "pronunciation", expected_text, CEFRLevel(level).value, [], [])
            self.repository.record_english_exercise_attempt(exercise_id, [transcript], result)
            result["exercise_id"] = exercise_id
        return result


class ListeningTrainer:
    def __init__(self, synthesizer: SpeechSynthesisProvider | None = None, repository: LearningRepository | None = None) -> None:
        self.synthesizer = synthesizer
        self.repository = repository
        self._answer_keys: dict[str, list[str]] = {}

    def create_exercise(
        self, text: str, level: CEFRLevel | str = CEFRLevel.A1,
        questions: list[str] | None = None, expected_answers: list[str] | None = None,
    ) -> dict[str, Any]:
        from uuid import uuid4
        if not text.strip():
            raise ValueError("Listening text cannot be empty")
        selected = CEFRLevel(level)
        prompt_questions = questions or ["What is the main idea?", "Which detail did you hear?"]
        if expected_answers is not None and len(expected_answers) != len(prompt_questions):
            raise ValueError("Each listening question must have one expected answer")
        exercise_id = uuid4().hex
        if expected_answers is not None:
            self._answer_keys[exercise_id] = [" ".join(item.lower().split()) for item in expected_answers]
        if self.repository is not None:
            self.repository.save_english_exercise(
                exercise_id, "listening", text, selected.value,
                list(prompt_questions), list(expected_answers or []),
            )
        # Do not send the transcript to the learner before listening and answering.
        result: dict[str, Any] = {
            "id": exercise_id, "level": selected.value,
            "questions": list(prompt_questions), "audio_available": False,
        }
        try:
            audio_supported = bool(self.synthesizer and self.synthesizer.supports_language("en"))
        except Exception:
            audio_supported = False
        if audio_supported and self.synthesizer is not None:
            try:
                result["audio"] = self.synthesizer.synthesize(text, "en")
                result["audio_available"] = True
            except Exception as exc:
                # The text listening exercise remains useful even when an optional TTS
                # device/voice fails at runtime. Never report audio as successfully made.
                result["audio_status"] = f"unavailable: English TTS failed ({type(exc).__name__})"
        else:
            result["audio_status"] = "unavailable: no English TTS provider configured"
        return result

    def reveal_transcript(self, exercise_id: str) -> str:
        """Reveal a listening transcript only after the learner has submitted an attempt."""
        if self.repository is None:
            raise RuntimeError("Transcript review requires persistent exercise storage")
        exercise = self.repository.get_english_exercise(exercise_id)
        if exercise is None or exercise.get("kind") != "listening":
            raise KeyError(exercise_id)
        if not self.repository.list_english_exercise_attempts(exercise_id):
            raise PermissionError("Сначала ответь хотя бы на один вопрос упражнения.")
        return str(exercise.get("prompt_text", ""))

    def check_answers(self, exercise_id: str, answers: list[str]) -> dict[str, Any]:
        from difflib import SequenceMatcher
        expected = self._answer_keys.get(exercise_id)
        if expected is None and self.repository is not None:
            saved = self.repository.get_english_exercise(exercise_id)
            if saved is None:
                raise KeyError(exercise_id)
            if saved.get("kind") == "listening":
                stored_answers = saved.get("expected_answers") or None
                expected = [" ".join(str(item).lower().split()) for item in stored_answers] if stored_answers else None
        if expected is None:
            result = {"status": "manual_review", "message": "Для этого упражнения не задан проверочный ключ; ответы нужно обсудить с наставником."}
            if self.repository is not None:
                self.repository.record_english_exercise_attempt(exercise_id, answers, result)
            return result
        if len(answers) != len(expected):
            raise ValueError("Answer count does not match question count")
        results = []
        for index, (answer, reference) in enumerate(zip(answers, expected), start=1):
            normalized = " ".join(answer.lower().split())
            score = SequenceMatcher(None, normalized, reference).ratio()
            results.append({"question": index, "score": round(score, 3), "passed": score >= 0.8, "reference_answer": reference})
        passed = sum(1 for item in results if item["passed"])
        result = {"status": "completed", "passed": passed, "total": len(results), "results": results}
        if self.repository is not None:
            self.repository.record_english_exercise_attempt(exercise_id, answers, result)
        return result


class EnglishProgressTracker:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository

    def overview(self) -> dict[str, Any]:
        return self.repository.get_english_progress()


class EnglishLearningPath:
    def __init__(self, repository: LearningRepository) -> None:
        self.repository = repository
        for lesson in ENGLISH_LESSONS:
            self.repository.save_lesson(lesson, mode="english")

    def scenarios_for(self, level: CEFRLevel | str) -> list[dict[str, str]]:
        selected = CEFRLevel(level)
        weights = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5}
        level_score = weights[selected.value]
        return [scenario for scenario in SCENARIOS if weights[scenario["level"]] <= level_score + 1]

    def _course_state(self) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], str | None]:
        lessons = sorted(
            self.repository.list_lessons("english"),
            key=lambda item: (item.get("order_index", 0), item.get("id", "")),
        )
        events = self.repository.list_events(
            mode="english", event_name="english.lesson.attempt", limit=5000
        )
        attempts: dict[str, list[dict[str, Any]]] = {}
        for event in events:
            payload = event.get("payload") or {}
            lesson_id = payload.get("lesson_id")
            if isinstance(lesson_id, str):
                attempts.setdefault(lesson_id, []).append(payload)
        next_lesson_id = None
        for lesson in lessons:
            history = attempts.get(lesson["id"], [])
            if not any(bool(item.get("passed")) for item in history):
                next_lesson_id = lesson["id"]
                break
        return lessons, attempts, next_lesson_id

    def list_lessons(self, level: CEFRLevel | str) -> list[dict[str, Any]]:
        selected = CEFRLevel(level).value
        lessons, attempts, next_lesson_id = self._course_state()
        result = []
        for lesson in lessons:
            if lesson["level"] != selected:
                continue
            history = attempts.get(lesson["id"], [])
            completed = any(bool(item.get("passed")) for item in history)
            status = "completed" if completed else ("next" if lesson["id"] == next_lesson_id else "locked")
            result.append({
                "id": lesson["id"], "title": lesson["title"], "topic": lesson["topic"],
                "level": lesson["level"], "order_index": lesson["order_index"],
                "summary": lesson["content"].get("summary", ""),
                "status": status, "attempts": len(history),
            })
        return result

    def get_lesson(self, lesson_id: str) -> dict[str, Any] | None:
        lesson = next(
            (item for item in self.repository.list_lessons("english") if item["id"] == lesson_id),
            None,
        )
        if lesson is None:
            return None
        result = dict(lesson)
        content = dict(result.get("content") or {})
        content.pop("accepted_answers", None)
        result["content"] = content
        return result

    def submit_lesson_answer(self, lesson_id: str, answer: str) -> dict[str, Any]:
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 500:
            raise ValueError("Введите короткий ответ на английском языке.")
        lesson = next(
            (item for item in self.repository.list_lessons("english") if item["id"] == lesson_id),
            None,
        )
        if lesson is None:
            raise KeyError(lesson_id)
        lessons, attempts, next_lesson_id = self._course_state()
        history = attempts.get(lesson_id, [])
        is_completed = any(bool(item.get("passed")) for item in history)
        if not is_completed and lesson_id != next_lesson_id:
            raise PermissionError("Сначала заверши предыдущий урок курса.")
        content = lesson.get("content") or {}
        accepted = {_normalize_answer(item) for item in content.get("accepted_answers", [])}
        passed = _normalize_answer(answer) in accepted
        feedback = (
            "Верно. Урок завершён, следующий урок открыт."
            if passed else "Пока неверно. Проверь правило выше и попробуй ещё раз."
        )
        self.repository.record_event(
            "english", "english.lesson.attempt",
            {"lesson_id": lesson_id, "level": lesson["level"], "passed": passed},
        )
        return {
            "lesson_id": lesson_id, "level": lesson["level"],
            "status": "passed" if passed else "try_again",
            "passed": passed, "feedback": feedback,
        }

    def progress_summary(self) -> dict[str, Any]:
        rows = self.repository.list_events(
            mode="english", event_name="english.lesson.attempt", limit=5000
        )
        completed_ids = {
            str((row.get("payload") or {}).get("lesson_id"))
            for row in rows if (row.get("payload") or {}).get("passed")
        }
        return {
            "lessons_completed": len(completed_ids),
            "lessons_total": len(ENGLISH_LESSONS),
            "attempts": len(rows),
        }

    def recommend_level(self, current: CEFRLevel | str, performance: float) -> CEFRLevel:
        selected = CEFRLevel(current)
        levels = list(CEFRLevel)
        index = levels.index(selected)
        if performance >= 0.85 and index < len(levels) - 1:
            return levels[index + 1]
        if performance < 0.4 and index > 0:
            return levels[index - 1]
        return selected
