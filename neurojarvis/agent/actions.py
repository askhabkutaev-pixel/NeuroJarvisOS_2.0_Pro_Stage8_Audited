"""Validation and normalization for NeuroJarvis desktop actions.

The model may return either the legacy ``{"do": ..., ...}`` form or the
agent form ``{"tool": ..., "args": {...}}``.  Both are normalized to the
legacy executor shape, then validated with bounded arguments.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any
from urllib.parse import urlparse

from .json_repair import repair_json

from pydantic import BaseModel, ConfigDict, Field, model_validator


ALLOWED_TOOLS = (
    "open_url", "open_site", "open_app", "open_folder",
    "search_web", "search_google", "search_kinopoisk",
    "search_youtube", "search_youtube_play", "watch_smart",
    "pause", "play", "fullscreen", "seek", "seek_minutes",
    "close_tab", "close_window", "close_app", "close_process",
    "click_rel", "type", "press", "hotkey", "scroll", "volume",
    "wait", "screenshot", "switch_window", "minimize_all", "lock_pc",
    "shutdown", "restart", "cancel_shutdown",
)

_ALLOWED_KEYS = {
    "space", "enter", "esc", "escape", "tab", "backspace", "delete",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    "volumeup", "volumedown", "volumemute", "playpause", "prevtrack", "nexttrack",
    "win", "ctrl", "alt", "shift", "command", "capslock", "printscreen",
}
_ALLOWED_KEYS.update({chr(code) for code in range(ord("a"), ord("z") + 1)})
_ALLOWED_KEYS.update({str(number) for number in range(10)})

_PROTECTED_PROCESSES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe",
    "fontdrvhost.exe", "dwm.exe", "ntoskrnl.exe", "explorer.exe",
}


class Action(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    tool: str | None = None
    do: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def one_action_name(self) -> "Action":
        if self.tool and self.do and self.tool.strip().lower() != self.do.strip().lower():
            raise ValueError("Поля tool и do не должны содержать разные действия")
        if not (self.tool or self.do):
            raise ValueError("В шаге отсутствует поле do/tool")
        return self


class ActionPlan(BaseModel):
    model_config = ConfigDict(extra="allow")
    steps: list[Action] = Field(min_length=1, max_length=12)


class ActionValidator:
    ALLOWED = set(ALLOWED_TOOLS)

    def validate(self, plan: Any) -> ActionPlan:
        if isinstance(plan, str):
            plan = repair_json(plan)
        if isinstance(plan, list):
            plan = {"steps": plan}
        if not isinstance(plan, dict):
            raise ValueError("План должен быть JSON-объектом или массивом шагов")
        validated = ActionPlan.model_validate(plan)
        for action in validated.steps:
            self.validate_args(action)
        return validated

    @staticmethod
    def normalize_action(action: Action) -> dict[str, Any]:
        """Return a flat dict accepted by ``system.actions``."""
        data = action.model_dump()
        command = (action.tool or action.do or "").strip().lower()
        extras = {
            key: value for key, value in data.items()
            if key not in {"tool", "do", "args"}
        }
        # Explicit args take precedence over compatibility/extra fields.
        extras.update(action.args or {})
        return {"do": command, **extras}

    def validate_args(self, action: Action) -> None:
        command = (action.tool or action.do or "").strip().lower()
        if command not in self.ALLOWED:
            raise ValueError(f"Действие не разрешено: {command or '<пусто>'}")
        data = self.normalize_action(action)

        def require_text(key: str, *, max_length: int = 300, optional: bool = False) -> str:
            value = data.get(key, "")
            if not isinstance(value, str):
                raise ValueError(f"{command}: поле {key} должно быть строкой")
            value = value.strip()
            if (not value and not optional) or len(value) > max_length:
                raise ValueError(f"{command}: некорректное поле {key}")
            return value

        def finite_number(key: str, default: float = 0.0) -> float:
            value = data.get(key, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{command}: поле {key} должно быть числом")
            result = float(value)
            if not math.isfinite(result):
                raise ValueError(f"{command}: поле {key} должно быть конечным числом")
            return result

        if command == "open_url":
            url = require_text("url", max_length=2048)
            explicit_scheme = re.match(r"^([a-z][a-z0-9+.-]*):", url, flags=re.IGNORECASE)
            if explicit_scheme and explicit_scheme.group(1).lower() not in {"http", "https"}:
                raise ValueError("Некорректная схема URL: разрешены только http/https")
            if not re.match(r"^https?://", url, flags=re.IGNORECASE):
                url = "https://" + url
            parsed = urlparse(url)
            try:
                _ = parsed.port
            except ValueError as exc:
                raise ValueError("Некорректный порт URL") from exc
            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.hostname
                or any(ch.isspace() for ch in parsed.netloc)
                or parsed.username is not None
                or parsed.password is not None
            ):
                raise ValueError("Некорректный URL: разрешены только HTTP/HTTPS адреса")
        elif command in {"open_site", "open_app", "open_folder"}:
            require_text("name" if command != "open_folder" else "path", max_length=260)
        elif command == "close_app":
            require_text("name", max_length=180)
            if "force" in data and not isinstance(data["force"], bool):
                raise ValueError("force должен быть boolean")
        elif command in {"search_web", "search_google", "search_kinopoisk", "search_youtube", "search_youtube_play", "watch_smart"}:
            query = require_text("query", max_length=300)
            if not query:
                raise ValueError(f"{command}: пустой поисковый запрос")
            if command == "watch_smart":
                for key in ("season", "episode"):
                    if data.get(key) is not None:
                        value = data[key]
                        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 99:
                            raise ValueError(f"watch_smart: {key} должен быть целым числом от 1 до 99")
        elif command == "wait":
            seconds = finite_number("sec") if "sec" in data else finite_number("seconds", 1.5)
            if not 0 <= seconds <= 25:
                raise ValueError("wait ограничен 0–25 секундами")
        elif command == "seek":
            seconds = finite_number("seconds", 0)
            if not -7200 <= seconds <= 7200:
                raise ValueError("seek ограничен диапазоном ±7200 секунд")
        elif command == "seek_minutes":
            minutes = finite_number("minutes", 0)
            if not -120 <= minutes <= 120:
                raise ValueError("seek_minutes ограничен диапазоном ±120 минут")
        elif command == "click_rel":
            for key in ("x", "y"):
                value = finite_number(key, 0.5)
                if not 0 <= value <= 1:
                    raise ValueError(f"click_rel: {key} должен быть в диапазоне 0..1")
        elif command == "type":
            require_text("text", max_length=4000)
        elif command == "press":
            key = require_text("key", max_length=20).lower()
            if key not in _ALLOWED_KEYS:
                raise ValueError(f"Недопустимая клавиша: {key}")
        elif command == "hotkey":
            keys = data.get("keys")
            if not isinstance(keys, list) or not 1 <= len(keys) <= 5:
                raise ValueError("hotkey.keys должен быть массивом из 1–5 клавиш")
            if any(not isinstance(key, str) or key.lower() not in _ALLOWED_KEYS for key in keys):
                raise ValueError("hotkey содержит недопустимую клавишу")
        elif command == "scroll":
            amount = finite_number("amount", -500)
            if not -5000 <= amount <= 5000:
                raise ValueError("scroll ограничен диапазоном ±5000")
        elif command == "volume":
            direction = str(data.get("direction", "up")).lower()
            target = str(data.get("target", "system")).lower()
            amount = finite_number("amount", 5)
            if direction not in {"up", "down", "mute", "unmute"}:
                raise ValueError("volume.direction должен быть up/down/mute/unmute")
            if target not in {"system", "video"}:
                raise ValueError("volume.target должен быть system или video")
            if not 0 <= amount <= 20:
                raise ValueError("volume.amount ограничен диапазоном 0–20")
        elif command == "screenshot":
            path = data.get("path")
            if path is not None and (not isinstance(path, str) or len(path) > 500):
                raise ValueError("Некорректный путь для screenshot")
        elif command == "close_window":
            if "name" in data and (not isinstance(data["name"], str) or len(data["name"]) > 180):
                raise ValueError("close_window.name должен быть строкой до 180 символов")
            if "force" in data and not isinstance(data["force"], bool):
                raise ValueError("force должен быть boolean")
        elif command == "close_process":
            if data.get("pid") is None:
                name = require_text("name", max_length=120)
                if name.lower() in _PROTECTED_PROCESSES:
                    raise ValueError("Запрещено завершать системный процесс")
            else:
                pid = data["pid"]
                if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 4:
                    raise ValueError("Некорректный PID")
        elif command in {"shutdown", "restart", "cancel_shutdown", "pause", "play", "fullscreen", "close_tab", "switch_window", "minimize_all", "lock_pc"}:
            pass

    def normalize(self, plan: Any) -> list[dict[str, Any]]:
        validated = self.validate(plan)
        return [self.normalize_action(step) for step in validated.steps]
