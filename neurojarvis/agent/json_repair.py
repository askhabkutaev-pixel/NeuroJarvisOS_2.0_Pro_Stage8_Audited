"""Conservative JSON extraction and repair for local-model responses.

Only JSON/Python-literal data structures are accepted.  This module never uses
``eval`` and never executes model-provided code.
"""
from __future__ import annotations

import ast
import json
import re
from typing import Any


class JSONRepairError(ValueError):
    """Raised when a response cannot be repaired into a data structure."""


def _strip_fences(text: str) -> str:
    value = str(text).strip().lstrip("\ufeff")
    value = re.sub(r"^\s*```(?:json|javascript|js)?\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s*```\s*$", "", value)
    return value.strip()


def _extract_candidate(text: str) -> str:
    """Extract the first balanced object/array, allowing leading/trailing prose."""
    start = next((i for i, char in enumerate(text) if char in "[{"), -1)
    if start < 0:
        raise JSONRepairError("В ответе не найден JSON-объект или массив")

    expected: list[str] = []
    quote: str | None = None
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue

        if char in ('"', "'"):
            quote = char
        elif char == "[":
            expected.append("]")
        elif char == "{":
            expected.append("}")
        elif char in "]}":
            if not expected or expected[-1] != char:
                raise JSONRepairError("Несогласованные закрывающие скобки в JSON")
            expected.pop()
            if not expected:
                return text[start:index + 1].strip()

    # Repair only a truncated tail: close an unfinished string and the exact
    # unmatched delimiters.  Do not guess missing values or alter key names.
    candidate = text[start:].rstrip()
    if quote is not None:
        candidate += quote
    candidate += "".join(reversed(expected))
    if not candidate:
        raise JSONRepairError("Пустой JSON-фрагмент")
    return candidate


def _remove_trailing_commas(text: str) -> str:
    output: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in ('"', "'"):
            quote = char
            output.append(char)
            index += 1
            continue
        if char == ",":
            lookahead = index + 1
            while lookahead < len(text) and text[lookahead].isspace():
                lookahead += 1
            if lookahead < len(text) and text[lookahead] in "]}":
                index += 1
                continue
        output.append(char)
        index += 1
    return "".join(output)


def _pythonize_json_literals(text: str) -> str:
    """Convert JSON constants outside strings for ``ast.literal_eval`` only."""
    output: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in ('"', "'"):
            quote = char
            output.append(char)
            index += 1
            continue
        if char.isalpha():
            end = index + 1
            while end < len(text) and text[end].isalpha():
                end += 1
            token = text[index:end]
            output.append({"true": "True", "false": "False", "null": "None"}.get(token, token))
            index = end
            continue
        output.append(char)
        index += 1
    return "".join(output)


def repair_json(text: str) -> Any:
    """Parse a model response into a dict/list with conservative syntax repair.

    Supported repairs: surrounding prose/code fences, trailing commas,
    Python-style single-quoted strings, and missing final closing quotes/braces.
    The function rejects scalar roots and non-literal Python expressions.
    """
    if not isinstance(text, str) or not text.strip():
        raise JSONRepairError("Пустой ответ модели")

    candidate = _extract_candidate(_strip_fences(text))
    candidate = _remove_trailing_commas(candidate)

    errors: list[Exception] = []
    try:
        parsed = json.loads(candidate)
    except (json.JSONDecodeError, TypeError) as exc:
        errors.append(exc)
        try:
            parsed = ast.literal_eval(_pythonize_json_literals(candidate))
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError) as py_exc:
            errors.append(py_exc)
            detail = str(errors[-1])[:220]
            raise JSONRepairError(f"Не удалось восстановить JSON: {detail}") from py_exc

    if not isinstance(parsed, (dict, list)):
        raise JSONRepairError("Корневое значение должно быть объектом или массивом")
    return parsed
