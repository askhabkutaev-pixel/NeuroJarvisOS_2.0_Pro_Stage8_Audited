from __future__ import annotations

from neurojarvis.domain.models import CEFRLevel
from neurojarvis.modes.english.assessment import LevelAssessment
from neurojarvis.modes.english.conversation import ConversationEngine, EnglishTutor
from neurojarvis.modes.english.grammar import GrammarAnalyzer
from neurojarvis.modes.english.learning import EnglishLearningPath, EnglishProgressTracker, ListeningTrainer, PronunciationTrainer, VocabularyManager
from neurojarvis.modes.english.service import EnglishModeService


def test_grammar_analyzer_finds_common_errors():
    issues = GrammarAnalyzer().analyze("I am agree with you. He don't like tea.")
    assert any(issue.correction.startswith("I agree") for issue in issues)
    assert any("doesn't" in issue.correction for issue in issues)


def test_level_assessment_is_approximate():
    result = LevelAssessment().assess("Hello. My name is Alex. I like music and books.", 2)
    assert result["approximate"] is True
    assert result["level"] in {"A1", "A2", "B1", "B2", "C1"}


def test_conversation_persists_turns_and_corrects_gently(repository):
    engine = ConversationEngine(repository)
    tutor = EnglishTutor(repository, engine)
    session_id = tutor.start_session("introductions", CEFRLevel.A1)
    turn = tutor.respond(session_id, "I am agree", CEFRLevel.A1, "introductions")
    assert turn.tutor_text
    assert turn.corrections
    assert len(repository.list_english_turns(session_id)) == 1
    tutor.finish_session(session_id)
    assert repository.get_english_progress()["turns"] == 1


def test_vocabulary_manager_spaced_review(repository):
    vocab = VocabularyManager(repository)
    word_id = vocab.add_word("curious", "любопытный", "I am curious.", CEFRLevel.B1)
    assert vocab.due_words()
    updated = vocab.review(word_id, 4)
    assert updated["repetitions"] == 1


def test_english_voice_capabilities_fail_transparently_without_providers():
    pronunciation = PronunciationTrainer().assess("recording.wav", "Hello there")
    listening = ListeningTrainer().create_exercise("A short listening text.", CEFRLevel.A1)
    assert pronunciation["status"] == "unavailable"
    assert listening["audio_available"] is False
    assert "no English TTS" in listening["audio_status"]


def test_english_learning_path_adapts_scenarios(repository):
    path = EnglishLearningPath(repository)
    scenarios = path.scenarios_for(CEFRLevel.A1)
    assert scenarios
    assert all(item["level"] in {"A1", "A2"} for item in scenarios)


def test_english_mode_service_assessment_and_vocabulary(repository):
    service = EnglishModeService(repository)
    assessment = service.assess_level("Hello, my name is Sam. I enjoy learning English.", 2)
    assert assessment["level"]
    session = service.start_conversation("travel", "A2")
    result = service.send_message(session, "travel", "A2", "I need a room")
    assert result["tutor_text"]
    service.finish_conversation(session)


def test_listening_trainer_scores_configured_answer_key():
    trainer = ListeningTrainer()
    exercise = trainer.create_exercise(
        "Mia takes a train to Berlin.", CEFRLevel.A1,
        questions=["Where does Mia go?"],
        expected_answers=["Berlin"],
    )
    result = trainer.check_answers(exercise["id"], ["Berlin"])
    assert result["status"] == "completed"
    assert result["passed"] == 1
    assert result["results"][0]["passed"] is True


def test_listening_exercise_and_attempt_survive_service_recreation(repository):
    first = ListeningTrainer(repository=repository)
    exercise = first.create_exercise(
        "Mia takes a train to Berlin.", CEFRLevel.A1,
        questions=["Where does Mia go?"], expected_answers=["Berlin"],
    )
    restarted = ListeningTrainer(repository=repository)
    result = restarted.check_answers(exercise["id"], ["BERLIN"])
    assert result["passed"] == 1
    attempts = repository.list_english_exercise_attempts(exercise["id"])
    assert len(attempts) == 1
    assert attempts[0]["result"]["passed"] == 1
    progress = EnglishProgressTracker(repository).overview()
    assert progress["exercises"] == 1
    assert progress["exercise_attempts"] == 1


def test_pronunciation_result_is_persisted_when_english_stt_exists(repository):
    class FakeRecognizer:
        def supports_language(self, language):
            return language == "en"

        def transcribe(self, audio_path, language="en"):
            return "hello there"

    trainer = PronunciationTrainer(FakeRecognizer(), repository)
    result = trainer.assess("virtual.wav", "Hello there", CEFRLevel.A1)
    assert result["status"] == "completed"
    assert result["similarity"] == 1.0
    attempts = repository.list_english_exercise_attempts(result["exercise_id"])
    assert attempts[0]["answers"] == ["hello there"]


def test_age_correction_does_not_duplicate_old():
    analyzer = GrammarAnalyzer()
    corrected = analyzer.analyze("I have 18 years old.")
    assert len(corrected) == 1
    assert corrected[0].correction == "I am 18 years old."
    corrected_without_old = analyzer.analyze("I have 18 years.")
    assert corrected_without_old[0].correction == "I am 18 years old."


def test_conversation_scenario_is_sent_as_trusted_system_prompt(repository):
    from neurojarvis.ai.core import AICore, AISettings

    class CapturingProvider:
        def __init__(self):
            self.messages = None

        def stream_chat(self, model, messages, **kwargs):
            self.messages = messages
            yield "Welcome! What is your name?"

        def cancel_active(self):
            return None

    provider = CapturingProvider()
    core = AICore(provider, AISettings(model="test-model"))
    engine = ConversationEngine(repository, core)
    tutor = EnglishTutor(repository, engine)
    session_id = tutor.start_session("travel", "A2")
    tutor.respond(session_id, "I need a room", "A2", "travel")

    system_message = provider.messages[0]
    assert system_message["role"] == "system"
    assert "hotel receptionist" in system_message["content"]
    assert "Learner CEFR level: A2" in system_message["content"]


def test_english_service_exposes_learning_workflows(repository):
    service = EnglishModeService(repository)
    a1_scenarios = service.list_scenarios("A1")
    assert a1_scenarios
    assert all(item["level"] in {"A1", "A2"} for item in a1_scenarios)

    word_id = service.add_vocabulary("journey", "путешествие", "The journey was fun.", "A2")
    assert service.list_vocabulary(due_only=True)[0]["id"] == word_id
    assert service.review_vocabulary(word_id, 4)["repetitions"] == 1

    exercise = service.create_listening_exercise(
        "A train leaves at nine.", "A1", ["When does the train leave?"], ["At nine"]
    )
    checked = service.check_listening_answers(exercise["id"], ["At nine"])
    assert checked["passed"] == 1
    assert service.get_progress()["exercise_attempts"] == 1


def test_listening_text_exercise_survives_tts_runtime_failure():
    class BrokenTTS:
        def supports_language(self, language):
            return language == "en"

        def synthesize(self, text, language="en"):
            raise RuntimeError("voice engine crashed")

    exercise = ListeningTrainer(BrokenTTS()).create_exercise("A short story.")
    assert exercise["id"]
    assert exercise["audio_available"] is False
    assert exercise["audio_status"].startswith("unavailable:")


def test_pronunciation_transcription_failure_is_reported_without_fake_score():
    class BrokenRecognizer:
        def supports_language(self, language):
            return language == "en"

        def transcribe(self, audio_path, language="en"):
            raise RuntimeError("recognizer is unavailable")

    result = PronunciationTrainer(BrokenRecognizer()).assess("sample.wav", "hello")
    assert result["status"] == "error"
    assert "similarity" not in result


def test_vosk_model_is_loaded_once_and_reused(monkeypatch, tmp_path):
    import json
    import sys
    import types
    import wave

    counts = {"models": 0, "recognizers": 0}

    class FakeModel:
        def __init__(self, path):
            counts["models"] += 1

    class FakeRecognizer:
        def __init__(self, model, sample_rate):
            counts["recognizers"] += 1

        def AcceptWaveform(self, chunk):
            return True

        def FinalResult(self):
            return json.dumps({"text": "hello there"})

    fake_vosk = types.SimpleNamespace(
        KaldiRecognizer=FakeRecognizer,
        Model=FakeModel,
        SetLogLevel=lambda level: None,
    )
    monkeypatch.setitem(sys.modules, "vosk", fake_vosk)

    model_dir = tmp_path / "english-model"
    model_dir.mkdir()
    audio_path = tmp_path / "sample.wav"
    with wave.open(str(audio_path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * 1600)

    from neurojarvis.voice.providers import VoskFileTranscriber
    provider = VoskFileTranscriber(model_dir)
    assert provider.transcribe(str(audio_path)) == "hello there"
    assert provider.transcribe(str(audio_path)) == "hello there"
    assert counts == {"models": 1, "recognizers": 2}


def test_voice_message_uses_english_stt_and_tts_in_one_conversation(repository):
    class FakeRecognizer:
        def supports_language(self, language):
            return language == "en"

        def transcribe(self, audio_path, language="en"):
            assert audio_path == "mock.wav"
            return "I would like a room"

    class FakeSynthesizer:
        def supports_language(self, language):
            return language == "en"

        def synthesize(self, text, language="en"):
            assert language == "en"
            assert text
            return b"RIFF-mock-wav"

    service = EnglishModeService(
        repository, transcription_provider=FakeRecognizer(), synthesis_provider=FakeSynthesizer()
    )
    session = service.start_conversation("travel", "A2")
    result = service.send_voice_message(session, "travel", "A2", "mock.wav")
    assert result["status"] == "completed"
    assert result["transcript"] == "I would like a room"
    assert result["audio"].startswith(b"RIFF")
    assert repository.list_english_turns(session)[0]["user_text"] == result["transcript"]


def test_voice_message_fails_transparently_without_english_stt(repository):
    service = EnglishModeService(repository)
    session = service.start_conversation("introductions", "A1")
    result = service.send_voice_message(session, "introductions", "A1", "speech.wav")
    assert result["status"] == "unavailable"
    assert repository.list_english_turns(session) == []


def test_english_learning_actions_publish_safe_metadata_events(repository):
    from neurojarvis.app.events import EventBus

    events = EventBus()
    seen = []
    events.subscribe("*", lambda event: seen.append((event.name, dict(event.payload))))
    service = EnglishModeService(repository, events=events)
    word_id = service.add_vocabulary_word("journey", "путешествие", "The journey was long.", "A2")
    service.review_vocabulary(word_id, 5)
    exercise = service.create_listening_exercise(
        "Mia takes a train.", "A1", ["Where does Mia go?"], ["Berlin"]
    )
    service.check_listening_answers(exercise["id"], ["Berlin"])
    assert {name for name, _ in seen} >= {
        "english.vocabulary.added", "english.vocabulary.reviewed",
        "english.listening.created", "english.listening.completed",
    }
    assert all("text" not in payload and "audio" not in payload for _, payload in seen)


def test_english_voice_message_reports_stt_provider_failures_without_saving_turn(repository):
    class BrokenRecognizer:
        def supports_language(self, language):
            raise RuntimeError("device unavailable")

        def transcribe(self, audio_path, language="en"):
            raise AssertionError("transcribe must not run when capability check fails")

    service = EnglishModeService(repository, transcription_provider=BrokenRecognizer())
    session = service.start_conversation("introductions", "A1")
    result = service.send_voice_message(session, "introductions", "A1", "speech.wav")
    assert result["status"] == "error"
    assert "RuntimeError" in result["message"]
    assert repository.list_english_turns(session) == []


def test_english_synthesis_reports_tts_provider_failures_without_claiming_audio(repository):
    class BrokenSynthesizer:
        def supports_language(self, language):
            return True

        def synthesize(self, text, language="en"):
            raise OSError("SAPI unavailable")

    service = EnglishModeService(repository, synthesis_provider=BrokenSynthesizer())
    result = service.synthesize_audio("Hello there")
    assert result["status"] == "error"
    assert result["audio"] is None
    assert "OSError" in result["message"]


def test_english_synthesis_reports_capability_probe_failures(repository):
    class BrokenSynthesizer:
        def supports_language(self, language):
            raise RuntimeError("voice registry unavailable")

        def synthesize(self, text, language="en"):
            raise AssertionError("synthesize must not run when capability check fails")

    service = EnglishModeService(repository, synthesis_provider=BrokenSynthesizer())
    result = service.synthesize_audio("Hello there")
    assert result["status"] == "error"
    assert result["audio"] is None


def test_legacy_add_vocabulary_api_publishes_shared_event(repository):
    from neurojarvis.app.events import EventBus

    events = EventBus()
    published = []
    events.subscribe("english.vocabulary.added", published.append)
    service = EnglishModeService(repository, events=events)

    word_id = service.add_vocabulary("reliable", "надёжный", "A reliable service.", "B1")

    assert word_id
    assert len(published) == 1
    assert published[0].payload["vocabulary_id"] == word_id
    assert published[0].mode == "english"


def test_listening_transcript_stays_hidden_until_after_answer(repository):
    import pytest

    service = EnglishModeService(repository)
    original = "Mia takes a train to Berlin at nine."
    exercise = service.create_listening_exercise(
        original, "A1", ["Where does Mia go?"], ["Berlin"]
    )
    assert "text" not in exercise
    assert "transcript" not in exercise
    with pytest.raises(PermissionError):
        service.reveal_listening_transcript(exercise["id"])
    result = service.check_listening_answers(exercise["id"], ["Berlin"])
    assert result["passed"] == 1
    assert service.reveal_listening_transcript(exercise["id"]) == original


def test_pronunciation_empty_transcript_is_not_scored():
    class EmptyRecognizer:
        def supports_language(self, language):
            return language == "en"

        def transcribe(self, audio_path, language="en"):
            return "   "

    result = PronunciationTrainer(EmptyRecognizer()).assess("sample.wav", "hello")
    assert result["status"] == "empty_transcript"
    assert "similarity" not in result


def test_english_service_marks_offline_fallback_as_non_ai(repository):
    service = EnglishModeService(repository)
    session = service.start_conversation("introductions", "A1")
    result = service.send_message(session, "introductions", "A1", "Hello")
    assert result["response_source"] == "offline_fallback"
    service.finish_conversation(session)


def test_english_service_marks_live_ai_response_source(repository):
    from neurojarvis.ai.core import AICore, AISettings

    class Provider:
        def stream_chat(self, model, messages, **kwargs):
            yield "Welcome to the lesson. What do you enjoy studying?"

        def cancel_active(self):
            return None

    core = AICore(Provider(), AISettings(model="english-test"))
    service = EnglishModeService(repository, core)
    session = service.start_conversation("introductions", "A1")
    result = service.send_message(session, "introductions", "A1", "I study Python")
    assert result["response_source"] == "ai"
    service.finish_conversation(session)


def test_english_course_is_ordered_profile_persisted_and_hides_answer_key(repository):
    import pytest

    service = EnglishModeService(repository)
    a1 = service.list_course_lessons("A1")
    a2 = service.list_course_lessons("A2")
    assert len(a1) == 1 and a1[0]["status"] == "next"
    assert len(a2) == 1 and a2[0]["status"] == "locked"

    lesson = service.get_course_lesson(a1[0]["id"])
    assert lesson is not None
    assert "accepted_answers" not in lesson["content"]
    with pytest.raises(PermissionError):
        service.submit_course_answer(a2[0]["id"], "went")

    wrong = service.submit_course_answer(a1[0]["id"], "is")
    assert wrong["status"] == "try_again"
    assert service.list_course_lessons("A1")[0]["status"] == "next"

    passed = service.submit_course_answer(a1[0]["id"], "AM")
    assert passed["status"] == "passed"
    assert service.list_course_lessons("A1")[0]["status"] == "completed"
    assert service.list_course_lessons("A2")[0]["status"] == "next"

    # Completion remains persisted across service recreation.
    restarted = EnglishModeService(repository)
    assert restarted.list_course_lessons("A1")[0]["status"] == "completed"
    assert restarted.get_progress()["course"]["lessons_completed"] == 1
    assert restarted.get_progress()["course"]["attempts"] == 2
