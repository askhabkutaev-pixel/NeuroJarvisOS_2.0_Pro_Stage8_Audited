from __future__ import annotations

import re
from neurojarvis.domain.models import GrammarIssue


class GrammarAnalyzer:
    """Deterministic starter analyzer for frequent learner errors; not a full grammar parser."""

    def analyze(self, text: str) -> list[GrammarIssue]:
        issues: list[GrammarIssue] = []
        checks = (
            (r"\bI\s+am\s+agree\b", "I agree", "После agree не используется am: agree здесь является основным глаголом.", "verb_form"),
            (r"\b(he|she|it)\s+don't\b", None, "В Present Simple с he, she или it используется doesn't.", "subject_verb_agreement"),
            (r"\bI\s+have\s+(\d{1,2})\s+years(?:\s+old)?\b", None, "Возраст по-английски обычно выражается конструкцией be + число + years old.", "age_expression"),
            (r"\b(yesterday|last\s+\w+)\b.{0,50}\b(did)\s+\w+(ed|en)\b", None, "После did используется начальная форма глагола.", "past_simple"),
            (r"\b(he|she|it)\s+have\b", None, "В Present Simple с he, she и it используется has.", "subject_verb_agreement"),
        )
        for pattern, fixed, explanation, category in checks:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if not match:
                continue
            original = match.group(0)
            if fixed:
                corrected = re.sub(re.escape(original), fixed, text, count=1, flags=re.IGNORECASE)
            elif category == "subject_verb_agreement" and "don't" in original.lower():
                corrected = re.sub(r"\bdon't\b", "doesn't", text, count=1, flags=re.IGNORECASE)
            elif category == "age_expression":
                corrected = re.sub(r"\bI\s+have\s+(\d{1,2})\s+years(?:\s+old)?\b", r"I am \1 years old", text, count=1, flags=re.IGNORECASE)
            elif category == "past_simple":
                corrected = re.sub(r"\bdid\s+(\w+)(ed|en)\b", lambda m: "did " + self._base_form(m.group(1) + m.group(2)), text, count=1, flags=re.IGNORECASE)
            else:
                corrected = re.sub(r"\bhave\b", "has", text, count=1, flags=re.IGNORECASE)
            issues.append(GrammarIssue(original, corrected, explanation, category))
        return issues

    @staticmethod
    def _base_form(word: str) -> str:
        irregular = {"went": "go", "seen": "see", "eaten": "eat", "written": "write", "taken": "take"}
        lower = word.lower()
        if lower in irregular:
            base = irregular[lower]
            return base.capitalize() if word[:1].isupper() else base
        if lower.endswith("ied"):
            return lower[:-3] + "y"
        if lower.endswith("ed"):
            return lower[:-2]
        if lower.endswith("en"):
            return lower[:-2]
        return lower
