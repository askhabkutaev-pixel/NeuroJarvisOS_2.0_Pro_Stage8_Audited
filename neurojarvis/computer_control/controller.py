from __future__ import annotations

import os
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import urlparse


class ComputerControlError(RuntimeError):
    pass


class SafeComputerController:
    """Explicit, allow-listed desktop actions. No arbitrary shell or model-driven execution."""

    ALLOWED_APPS = {
        "explorer": ("explorer.exe",),
        "notepad": ("notepad.exe",),
        "calculator": ("calc.exe",),
    }

    def open_app(self, app_name: str) -> str:
        """Launch an installed app through Start Menu shortcuts or App Paths.

        The resolver uses explicit executable paths and shell=False; it never
        interprets model output as a command line.
        """
        if os.name != "nt":
            raise ComputerControlError("Запуск приложений доступен только в Windows 11.")
        try:
            from neurojarvis.system.actions import _launch_app
            ok, message = _launch_app(app_name)
        except Exception as exc:
            raise ComputerControlError(f"Не удалось найти или запустить приложение: {exc}") from exc
        if not ok:
            raise ComputerControlError(message)
        return message

    def open_url(self, url: str) -> None:
        clean_url = url.strip()
        explicit_scheme = clean_url.split(":", 1)[0].lower() if ":" in clean_url else ""
        if explicit_scheme and explicit_scheme not in {"http", "https"}:
            raise ComputerControlError("Разрешены только HTTP/HTTPS-ссылки.")
        if not clean_url.lower().startswith(("http://", "https://")):
            clean_url = "https://" + clean_url
        parsed = urlparse(clean_url)
        try:
            _ = parsed.port
        except ValueError as exc:
            raise ComputerControlError("Указан некорректный порт URL.") from exc
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.hostname
            or any(ch.isspace() for ch in parsed.netloc)
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ComputerControlError("Разрешены только корректные HTTP/HTTPS-ссылки.")
        if not webbrowser.open(clean_url, new=2):
            raise ComputerControlError("Не удалось передать ссылку браузеру по умолчанию.")

    def open_folder(self, path: str | Path) -> None:
        target = Path(path).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ComputerControlError("Папка не существует или путь не является папкой.")
        if os.name == "nt":
            try:
                os.startfile(str(target))  # type: ignore[attr-defined]
            except OSError as exc:
                raise ComputerControlError(f"Не удалось открыть папку: {exc}") from exc
        else:
            raise ComputerControlError("Открытие папок через Windows Explorer доступно только в Windows.")
