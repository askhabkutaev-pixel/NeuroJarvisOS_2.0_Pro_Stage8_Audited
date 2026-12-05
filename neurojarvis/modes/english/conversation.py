from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from neurojarvis.ai.core import AICore
from neurojarvis.app.events import EventBus
from neurojarvis.domain.models import AppMode, CEFRLevel, TutorTurn
from neurojarvis.storage.learning_repository import LearningRepository
from .grammar import GrammarAnalyzer
from .scenarios import SCENARIOS


class ConversationEngine:
    def __init__(self, repository: LearningRepository, ai_core: AICore | None = None, events: EventBus | None = None) -> None:
        self.repository = repository
        self.ai_core = ai_core
        self.events = events or EventBus()
        for scenario in SCENARIOS:
            self.repository.save_english_scenario(scenario)

    def start(self, scenario_id: str, level: CEFRLevel | str) -> str:
        scenario = self.repository.get_english_scenario(scenario_id)
        if scenario is None:
            raise KeyError(scenario_id)
        return self.repository.start_english_session(scenario_id, CEFRLevel(level).value)

    def reply(self, session_id: str, user_text: str, level: CEFRLevel | str, scenario_id: str) -> str:
        """Backward-compatible text-only reply API."""
        return self.reply_with_status(session_id, user_text, level, scenario_id)[0]

    def reply_with_status(
        self, session_id: str, user_text: str, level: CEFRLevel | str, scenario_id: str,
    ) -> tuple[str, str]:
        """Return tutor text and an explicit source label (AI or offline fallback)."""
        if not user_text.strip():
            raise ValueError("Message cannot be empty")
        scenario = self.repository.get_english_scenario(scenario_id)
        if scenario is None:
            raise KeyError(scenario_id)
        session = self.repository.get_english_session(session_id)
        if session is None or session.get("scenario_id") != scenario_id:
            raise KeyError(session_id)
        if self.ai_core is not None:
            turns = self.repository.list_english_turns(session_id)[-12:]
            history: list[dict[str, str]] = []
            for turn in turns:
                history.append({"role": "user", "content": turn["user_text"]})
                history.append({"role": "assistant", "content": turn["tutor_text"]})
            history.append({"role": "user", "content": user_text})
            try:
                # SCENARIOS is trusted application content. Put its role-play instruction
                # in the system prompt (not in user-controlled JSON context), so the model
                # adopts the selected situation while learner messages remain data.
                base_prompt = self.ai_core.prompts.get(AppMode.ENGLISH, "You are an English tutor.")
                scenario_prompt = (
                    f"{base_prompt}\n\n"
                    f"Active role-play: {scenario['system_prompt']}\n"
                    f"Learner CEFR level: {CEFRLevel(level).value}. "
                    "Stay in character, keep the conversation natural, and ask one question at a time. "
                    "Respond to meaning first and correct no more than two high-value errors."
                )
                answer = self.ai_core.generate(
                    AppMode.ENGLISH, history,
                    system_prompt=scenario_prompt,
                    context={
                        "scenario": scenario["title"],
                        "learner_cefr_level": CEFRLevel(level).value,
                        "teaching_style": "natural dialogue; respond to meaning first; correct at most two high-value errors; one follow-up question",
                    },
                )
                return answer, "ai"
            except Exception:
                logging.getLogger(__name__).exception(
                    "English AI provider failed; using the local conversation fallback"
                )
        return self._fallback_reply(user_text, scenario_id, CEFRLevel(level)), "offline_fallback"

    @staticmethod
    def _fallback_reply(user_text: str, scenario_id: str, level: CEFRLevel) -> str:
        normalized = user_text.strip().rstrip(".!?")
        if scenario_id == "travel":
            return f"Thank you for explaining that. I can help with your stay. Could you tell me a little more about {normalized.lower()}?"
        if scenario_id == "shopping":
            return "Sure, I'd be happy to help. What features are most important to you?"
        if scenario_id == "interview":
            return "Thank you for your answer. Could you give me a specific example to support it?"
        if level in {CEFRLevel.A1, CEFRLevel.A2}:
            return "That's interesting! Could you tell me one more detail?"
        return "I see what you mean. What happened next, or how did you feel about it?"


class EnglishTutor:
    def __init__(self, repository: LearningRepository, conversation: ConversationEngine, grammar: GrammarAnalyzer | None = None) -> None:
        self.repository = repository
        self.conversation = conversation
        self.grammar = grammar or GrammarAnalyzer()

    def start_session(self, scenario_id: str, level: CEFRLevel | str) -> str:
        return self.conversation.start(scenario_id, level)

    def respond(self, session_id: str, user_text: str, level: CEFRLevel | str, scenario_id: str) -> TutorTurn:
        selected_level = CEFRLevel(level)
        issues = self.grammar.analyze(user_text)
        tutor_text, response_source = self.conversation.reply_with_status(
            session_id, user_text, selected_level, scenario_id
        )
        corrections = [
            {"original": issue.original, "correction": issue.correction, "explanation": issue.explanation, "category": issue.category}
            for issue in issues
        ]
        self.repository.add_english_turn(session_id, user_text, tutor_text, corrections)
        self.repository.record_event("english", "conversation.turn", {"session_id": session_id, "scenario_id": scenario_id, "corrections": len(issues)})
        self.conversation.events.publish(
            "english.conversation.turn",
            {"session_id": session_id, "scenario_id": scenario_id, "corrections_count": len(issues)},
            AppMode.ENGLISH.value,
        )
        return TutorTurn(
            session_id=session_id, user_text=user_text, tutor_text=tutor_text,
            corrections=tuple(issues), level=selected_level, scenario=scenario_id,
            metadata={"corrections_count": len(issues), "response_source": response_source},
        )

    def finish_session(self, session_id: str) -> None:
        self.repository.finish_english_session(session_id)


class GrammarFeedbackFormatter:
    """Converts structured correction hints into a concise, supportive explanation."""

    @staticmethod
    def format(issues: list[dict[str, str]]) -> str:
        if not issues:
            return "No important grammar corrections this time. Keep the conversation going!"
        parts = ["A small improvement:" ]
        for issue in issues[:2]:
            parts.append(f"• {issue['original']} → {issue['correction']}. {issue['explanation']}")
        return "\n".join(parts)
