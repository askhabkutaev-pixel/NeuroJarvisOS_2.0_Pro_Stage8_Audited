from __future__ import annotations

from typing import Any

from neurojarvis.ai.core import AICore
from neurojarvis.app.events import EventBus
from neurojarvis.domain.models import CEFRLevel, AppMode
from neurojarvis.application.mode_router import ModeRequest
from neurojarvis.storage.learning_repository import LearningRepository
from .assessment import LevelAssessment
from .conversation import ConversationEngine, EnglishTutor
from .grammar import GrammarAnalyzer
from .learning import EnglishLearningPath, EnglishProgressTracker, ListeningTrainer, PronunciationTrainer, VocabularyManager


class EnglishModeService:
    def __init__(
        self, repository: LearningRepository, ai_core: AICore | None = None,
        events: EventBus | None = None, transcription_provider=None, synthesis_provider=None,
    ) -> None:
        self.repository = repository
        self.ai_core = ai_core
        self.events = events or EventBus()
        self.grammar = GrammarAnalyzer()
        self.assessment = LevelAssessment(self.grammar)
        self.conversation = ConversationEngine(repository, ai_core, self.events)
        self.tutor = EnglishTutor(repository, self.conversation, self.grammar)
        self.vocabulary = VocabularyManager(repository)
        self.pronunciation = PronunciationTrainer(transcription_provider, repository)
        self.listening = ListeningTrainer(synthesis_provider, repository)
        self.progress = EnglishProgressTracker(repository)
        self.learning_path = EnglishLearningPath(repository)

    def list_scenarios(self, level: CEFRLevel | str | None = None) -> list[dict[str, str]]:
        if level is None:
            from .scenarios import SCENARIOS
            return [dict(item) for item in SCENARIOS]
        return self.learning_path.scenarios_for(level)

    def get_progress(self) -> dict[str, Any]:
        result = self.progress.overview()
        result["course"] = self.learning_path.progress_summary()
        return result

    def list_course_lessons(self, level: CEFRLevel | str) -> list[dict[str, Any]]:
        return self.learning_path.list_lessons(level)

    def get_course_lesson(self, lesson_id: str) -> dict[str, Any] | None:
        return self.learning_path.get_lesson(lesson_id)

    def submit_course_answer(self, lesson_id: str, answer: str) -> dict[str, Any]:
        result = self.learning_path.submit_lesson_answer(lesson_id, answer)
        self.events.publish(
            "english.lesson.completed" if result["passed"] else "english.lesson.attempted",
            {"lesson_id": lesson_id, "level": result["level"], "passed": result["passed"]},
            AppMode.ENGLISH.value,
        )
        return result

    def add_vocabulary(self, word: str, translation: str, example: str = "", level: CEFRLevel | str = CEFRLevel.A1) -> str:
        """Backward-compatible alias that also publishes the shared progress event."""
        return self.add_vocabulary_word(word, translation, example, level)

    def list_vocabulary(self, *, due_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        return self.repository.list_vocabulary(due_only=due_only, limit=limit)

    def add_vocabulary_word(
        self, word: str, translation: str, example: str = "", level: CEFRLevel | str = CEFRLevel.A1,
    ) -> str:
        word_id = self.vocabulary.add_word(word, translation, example, level)
        self.events.publish(
            "english.vocabulary.added", {"vocabulary_id": word_id, "level": CEFRLevel(level).value},
            AppMode.ENGLISH.value,
        )
        return word_id

    def review_vocabulary(self, word_id: str, quality: int) -> dict[str, Any]:
        result = self.vocabulary.review(word_id, quality)
        self.events.publish(
            "english.vocabulary.reviewed",
            {"vocabulary_id": word_id, "quality": int(quality), "level": result.get("level", "A1")},
            AppMode.ENGLISH.value,
        )
        return result

    def create_listening_exercise(
        self, text: str, level: CEFRLevel | str = CEFRLevel.A1,
        questions: list[str] | None = None, expected_answers: list[str] | None = None,
    ) -> dict[str, Any]:
        result = self.listening.create_exercise(text, level, questions, expected_answers)
        self.events.publish(
            "english.listening.created",
            {"exercise_id": result["id"], "kind": "listening", "level": result["level"]},
            AppMode.ENGLISH.value,
        )
        return result

    def reveal_listening_transcript(self, exercise_id: str) -> str:
        """Return the transcript only after the learner has submitted an attempt."""
        return self.listening.reveal_transcript(exercise_id)

    def check_listening_answers(self, exercise_id: str, answers: list[str]) -> dict[str, Any]:
        result = self.listening.check_answers(exercise_id, answers)
        self.events.publish(
            "english.listening.completed",
            {"exercise_id": exercise_id, "kind": "listening", "status": result.get("status"),
             "passed": result.get("passed", 0), "total": result.get("total", len(answers))},
            AppMode.ENGLISH.value,
        )
        return result

    def assess_pronunciation(
        self, audio_path: str, expected_text: str, level: CEFRLevel | str = CEFRLevel.A1,
    ) -> dict[str, Any]:
        result = self.pronunciation.assess(audio_path, expected_text, level)
        if result.get("status") == "completed":
            self.events.publish(
                "english.pronunciation.completed",
                {"exercise_id": result.get("exercise_id", ""), "kind": "pronunciation",
                 "level": CEFRLevel(level).value, "score": result.get("similarity", 0.0)},
                AppMode.ENGLISH.value,
            )
        return result

    def handle(self, request: ModeRequest) -> str:
        context = dict(request.context)
        context.setdefault("english_progress", self.progress.overview())
        context.setdefault("learning_language", "English")
        if self.ai_core:
            return self.ai_core.generate(AppMode.ENGLISH, request.messages, context=context, profile=request.profile)
        return "Let's practise English together. Choose a real-life scenario and send your first sentence."

    def assess_level(self, sample: str, self_rating: int | None = None) -> dict[str, Any]:
        result = self.assessment.assess(sample, self_rating)
        self.repository.save_english_assessment(result["level"], result["score"], result["evidence"])
        self.events.publish("english.level.assessed", result, AppMode.ENGLISH.value)
        return result

    def start_conversation(self, scenario_id: str, level: CEFRLevel | str) -> str:
        session_id = self.tutor.start_session(scenario_id, level)
        self.events.publish("english.session.started", {"session_id": session_id, "scenario_id": scenario_id}, AppMode.ENGLISH.value)
        return session_id

    def send_message(self, session_id: str, scenario_id: str, level: CEFRLevel | str, text: str) -> dict[str, Any]:
        turn = self.tutor.respond(session_id, text, level, scenario_id)
        return {
            "session_id": turn.session_id, "user_text": turn.user_text,
            "tutor_text": turn.tutor_text,
            "corrections": [
                {"original": item.original, "correction": item.correction, "explanation": item.explanation, "category": item.category}
                for item in turn.corrections
            ],
            "level": turn.level.value, "scenario": turn.scenario,
            "response_source": turn.metadata.get("response_source", "unknown"),
        }

    def finish_conversation(self, session_id: str) -> None:
        self.tutor.finish_session(session_id)
        self.events.publish("english.session.finished", {"session_id": session_id}, AppMode.ENGLISH.value)

    def send_voice_message(
        self, session_id: str, scenario_id: str, level: CEFRLevel | str, audio_path: str,
    ) -> dict[str, Any]:
        """Transcribe a configured English recording and pass it through the same tutor session."""
        recognizer = self.pronunciation.recognizer
        if recognizer is None:
            return {
                "status": "unavailable",
                "audio_status": "English speech recognition is not configured.",
            }
        try:
            if not recognizer.supports_language("en"):
                return {
                    "status": "unavailable",
                    "audio_status": "English speech recognition is not configured.",
                }
            transcript = recognizer.transcribe(audio_path, "en").strip()
        except Exception as exc:
            return {
                "status": "error", "transcript": "",
                "message": f"Не удалось распознать английскую речь ({type(exc).__name__}).",
            }
        if not transcript:
            return {"status": "empty_transcript", "transcript": "", "message": "Не удалось распознать речь. Попробуй записать фразу ещё раз."}
        result = self.send_message(session_id, scenario_id, level, transcript)
        result["status"] = "completed"
        result["transcript"] = transcript
        audio = self.synthesize_audio(result["tutor_text"])
        result["audio"] = audio.get("audio")
        result["audio_status"] = audio.get("message", "English speech was not generated.")
        result["tts_status"] = audio.get("status", "unavailable")
        return result

    def synthesize_audio(self, text: str) -> dict[str, Any]:
        """Generate an English WAV reply when a real English TTS voice is available."""
        synthesizer = self.listening.synthesizer
        if synthesizer is None:
            return {"status": "unavailable", "message": "Англоязычный TTS-голос не настроен.", "audio": None}
        try:
            if not synthesizer.supports_language("en"):
                return {"status": "unavailable", "message": "Англоязычный TTS-голос не настроен.", "audio": None}
            audio = synthesizer.synthesize(text, "en")
        except Exception as exc:
            return {
                "status": "error",
                "message": f"Не удалось синтезировать английскую речь ({type(exc).__name__}).",
                "audio": None,
            }
        return {"status": "completed", "message": "English audio generated.", "mime_type": "audio/wav", "audio": audio}
