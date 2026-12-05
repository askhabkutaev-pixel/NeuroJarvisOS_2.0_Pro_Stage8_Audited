from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import RLock
from typing import Any


def default_data_dir() -> Path:
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        if root:
            return Path(root) / "NeuroJarvisOS"
        return Path.home() / "AppData" / "Local" / "NeuroJarvisOS"
    return Path.home() / ".local" / "share" / "neurojarvis-os"


@dataclass(slots=True)
class AppConfig:
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "eriktonon/qwen3.8-uncensored:9b"
    num_ctx: int = 8192
    temperature: float = 0.7
    keep_alive: str = "5m"
    voice_model_path: str = ""
    english_voice_model_path: str = ""
    voice_output_enabled: bool = False
    voice_volume: float = 0.85
    pause_browser_video_for_voice_questions: bool = False
    voice_input_device: int = -1
    voice_speaker: str = "aidar"
    auto_dialog: bool = False
    browser_profile_dir: str = ""
    browser_executable_path: str = ""
    camera_index: int = 0
    camera_url: str = ""
    data_dir: str = ""
    theme: str = "dark"
    # auto, low, balanced, high_performance
    performance_profile: str = "auto"

    def normalized_data_dir(self) -> Path:
        return Path(self.data_dir).expanduser() if self.data_dir else default_data_dir()


class ConfigStore:
    """Thread-safe JSON settings store. Settings are user-local, never project-local."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "settings.json")
        self._lock = RLock()

    def load(self) -> AppConfig:
        with self._lock:
            if not self.path.exists():
                return AppConfig()
            try:
                raw: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return AppConfig()
                defaults = AppConfig()
                values: dict[str, Any] = {}
                for key in AppConfig.__dataclass_fields__:
                    value = raw.get(key, getattr(defaults, key))
                    default = getattr(defaults, key)
                    # Reject wrong JSON types rather than allowing malformed settings
                    # to crash Qt widgets or leak into API request construction.
                    if isinstance(default, bool):
                        valid = isinstance(value, bool)
                    elif isinstance(default, int):
                        valid = isinstance(value, int) and not isinstance(value, bool)
                    elif isinstance(default, float):
                        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
                    elif isinstance(default, str):
                        valid = isinstance(value, str)
                    else:
                        valid = isinstance(value, type(default))
                    values[key] = value if valid else default
                values["num_ctx"] = max(2048, min(int(values["num_ctx"]), 16384))
                values["temperature"] = max(0.0, min(float(values["temperature"]), 2.0))
                values["voice_volume"] = max(0.0, min(float(values["voice_volume"]), 1.0))
                values["camera_index"] = max(0, int(values["camera_index"]))
                values["voice_input_device"] = max(-1, int(values["voice_input_device"]))
                camera_url = values["camera_url"].strip()
                if camera_url:
                    from urllib.parse import urlparse
                    parsed_camera_url = urlparse(camera_url)
                    try:
                        _ = parsed_camera_url.port
                    except ValueError:
                        camera_url = ""
                    if (
                        parsed_camera_url.scheme.lower() not in {"http", "https"}
                        or not parsed_camera_url.hostname
                        or any(char.isspace() for char in parsed_camera_url.netloc)
                        or parsed_camera_url.username is not None
                        or parsed_camera_url.password is not None
                    ):
                        camera_url = ""
                values["camera_url"] = camera_url
                if values["performance_profile"] not in {"auto", "low", "balanced", "high_performance"}:
                    values["performance_profile"] = defaults.performance_profile
                if values["voice_speaker"] not in {"aidar", "eugene"}:
                    values["voice_speaker"] = defaults.voice_speaker
                if not values["model"].strip():
                    values["model"] = defaults.model
                if not values["ollama_url"].strip():
                    values["ollama_url"] = defaults.ollama_url
                if not values["keep_alive"].strip():
                    values["keep_alive"] = defaults.keep_alive
                return AppConfig(**values)
            except (OSError, json.JSONDecodeError, TypeError, ValueError, OverflowError):
                return AppConfig()

    def save(self, config: AppConfig) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".json.tmp")
            temp.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(self.path)
