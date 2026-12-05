"""Win32 desktop helpers used by NeuroJarvis tools and integrations."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from neurojarvis.computer_control.controller import SafeComputerController


class WindowsController:
    def __init__(self) -> None:
        self.safe = SafeComputerController()

    @staticmethod
    def _require_windows() -> None:
        if os.name != "nt":
            raise RuntimeError("Эта операция доступна только в Windows 11.")

    def launch(self, name: str) -> str:
        return self.safe.open_app(name)

    def open_url(self, url: str) -> None:
        self.safe.open_url(url)

    def open_folder(self, path: str | Path) -> None:
        self.safe.open_folder(path)

    def create_folder(self, path: str) -> str:
        target = Path(path).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=False)
        return str(target)

    def create_text_file(self, path: str, content: str = "") -> str:
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        return str(target)

    def open_file(self, path: str) -> None:
        self._require_windows()
        target = Path(path).expanduser().resolve()
        if not target.is_file():
            raise FileNotFoundError(f"Файл не найден: {target}")
        os.startfile(str(target))  # type: ignore[attr-defined]

    def list_allowed_apps(self) -> list[str]:
        """Return common aliases; arbitrary shell commands are never accepted."""
        return [
            "explorer", "notepad", "calculator", "taskmgr", "settings",
            "chrome", "steam", "telegram", "discord", "cs2", "dota2",
        ]

    def set_volume(self, percent: int) -> int:
        self._require_windows()
        value = int(percent)
        if not 0 <= value <= 100:
            raise ValueError("Громкость должна находиться в диапазоне 0–100.")
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            device = AudioUtilities.GetSpeakers()
            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            endpoint = cast(interface, POINTER(IAudioEndpointVolume))
            endpoint.SetMasterVolumeLevelScalar(value / 100.0, None)
            return value
        except Exception as exc:
            raise RuntimeError(
                "Не удалось изменить системную громкость. Установите pycaw/comtypes "
                "и проверьте аудиоустройство Windows."
            ) from exc

    def set_brightness(self, percent: int) -> int:
        self._require_windows()
        value = int(percent)
        if not 0 <= value <= 100:
            raise ValueError("Яркость должна находиться в диапазоне 0–100.")
        try:
            import screen_brightness_control as sbc
            sbc.set_brightness(value)
            return value
        except Exception as exc:
            raise RuntimeError(
                "Не удалось изменить яркость. Поддержка зависит от монитора и драйвера; "
                "установите screen-brightness-control."
            ) from exc

    def window_info(self) -> list[dict[str, Any]]:
        self._require_windows()
        try:
            import pygetwindow as gw
            windows = gw.getAllWindows()
        except Exception as exc:
            raise RuntimeError("Не удалось получить список окон Windows.") from exc
        result: list[dict[str, Any]] = []
        for window in windows:
            title = str(getattr(window, "title", "") or "").strip()
            if not title:
                continue
            result.append({
                "title": title,
                "left": int(getattr(window, "left", 0)),
                "top": int(getattr(window, "top", 0)),
                "width": int(getattr(window, "width", 0)),
                "height": int(getattr(window, "height", 0)),
                "minimized": bool(getattr(window, "isMinimized", False)),
                "maximized": bool(getattr(window, "isMaximized", False)),
            })
        return result
