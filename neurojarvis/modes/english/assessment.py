from __future__ import annotations

import re
from neurojarvis.domain.models import CEFRLevel
from neurojarvis.modes.english.grammar import GrammarAnalyzer


class LevelAssessment:
    """Approximate CEFR placement using a short writing sample and self-rating."""

    def __init__(self, grammar: GrammarAnalyzer | None = None) -> None:
        self.grammar = grammar or GrammarAnalyzer()

    def assess(self, sample: str, self_rating: int | None = None) -> dict:
        words = re.findall(r"[A-Za-z']+", sample or "")
        unique_ratio = len({w.lower() for w in words}) / max(1, len(words))
        sentences = max(1, len(re.findall(r"[.!?]+", sample or "")))
        avg_sentence = len(words) / sentences
        issues = self.grammar.analyze(sample or "")
        score = min(1.0, len(words) / 120 * 0.35 + min(unique_ratio, 0.8) * 0.25 + min(avg_sentence / 18, 1) * 0.25 + (0.15 if not issues else max(0, 0.15 - 0.03 * len(issues))))
        if self_rating is not None:
            if self_rating < 1 or self_rating > 5:
                raise ValueError("self_rating must be from 1 to 5")
            score = (score * 0.75) + ((self_rating - 1) / 4 * 0.25)
        level = CEFRLevel.A1 if score < 0.22 else CEFRLevel.A2 if score < 0.4 else CEFRLevel.B1 if score < 0.62 else CEFRLevel.B2 if score < 0.82 else CEFRLevel.C1
        return {
            "level": level.value, "score": round(score, 3), "approximate": True,
            "evidence": {"word_count": len(words), "unique_word_ratio": round(unique_ratio, 3), "average_sentence_length": round(avg_sentence, 2), "rule_based_issues": len(issues)},
        }
