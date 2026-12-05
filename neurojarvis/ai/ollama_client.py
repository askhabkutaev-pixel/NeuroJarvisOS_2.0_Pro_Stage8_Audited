from __future__ import annotations

import base64
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    pass


@dataclass(slots=True)
class ServerStatus:
    online: bool
    version: str = ""
    message: str = ""


@dataclass(slots=True)
class VisionCapability:
    status: str  # confirmed, candidate, unknown
    details: str


class OllamaClient:
    """Small REST client for Ollama; requests are made only from worker threads."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", connect_timeout: float = 4.0) -> None:
        parsed = urlparse(base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Ollama URL must be an absolute http(s) URL")
        self.base_url = base_url.strip().rstrip("/")
        self.connect_timeout = connect_timeout
        self._active_response: requests.Response | None = None
        self._response_lock = threading.Lock()

    @staticmethod
    def bound_context(value: int) -> int:
        """Clamp context to the supported conservative profile for this target PC."""
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            parsed = 8192
        return max(2048, min(parsed, 16384))

    @staticmethod
    def _error_message(response: requests.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("error"):
                return str(payload["error"])
        except (ValueError, requests.RequestException):
            pass
        return response.text[:500] or f"HTTP {response.status_code}"

    def check_server(self) -> ServerStatus:
        try:
            response = requests.get(f"{self.base_url}/api/version", timeout=(self.connect_timeout, 5))
            response.raise_for_status()
            data = response.json()
            return ServerStatus(True, str(data.get("version", "unknown")), f"Ollama доступна · версия {data.get('version', 'unknown')}")
        except requests.RequestException as exc:
            return ServerStatus(False, message=f"Не удалось подключиться к Ollama: {exc}")
        except (ValueError, AttributeError) as exc:
            return ServerStatus(False, message=f"Некорректный ответ Ollama: {exc}")

    def list_models(self) -> list[str]:
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=(self.connect_timeout, 15))
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise OllamaError(f"Не удалось получить список моделей: {exc}") from exc
        except ValueError as exc:
            raise OllamaError("Ollama вернула некорректный JSON при запросе списка моделей") from exc
        models = data.get("models", []) if isinstance(data, dict) else []
        return sorted({str(item.get("name", "")) for item in models if item.get("name")})

    def show_model(self, model: str) -> dict[str, Any]:
        try:
            response = requests.post(
                f"{self.base_url}/api/show", json={"model": model, "verbose": True},
                timeout=(self.connect_timeout, 10),
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise OllamaError("Некорректный ответ /api/show")
            return data
        except requests.RequestException as exc:
            raise OllamaError(f"Не удалось получить сведения о модели: {exc}") from exc

    def inspect_vision(self, model: str) -> VisionCapability:
        """Inspect model metadata; 'candidate' is not proof of working vision."""
        data = self.show_model(model)
        capabilities = data.get("capabilities", [])
        if isinstance(capabilities, list) and any(str(c).lower() == "vision" for c in capabilities):
            return VisionCapability("confirmed", "Ollama сообщает capability=vision; практический тест изображением всё равно рекомендуется.")
        text = json.dumps(data, ensure_ascii=False).lower()
        if any(marker in text for marker in ("mmproj", "projector", "clip", "vision")):
            return VisionCapability("candidate", "В метаданных обнаружены признаки vision/projector. Работоспособность нужно подтвердить реальным запросом.")
        return VisionCapability("unknown", "API не подтвердил поддержку изображений. Можно выполнить безопасный пробный запрос с изображением.")

    def cancel_active(self) -> None:
        with self._response_lock:
            response = self._active_response
        if response is not None:
            try:
                response.close()
            except Exception:
                log.debug("Response already closed", exc_info=True)

    def stream_chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        num_ctx: int = 8192,
        temperature: float = 0.7,
        keep_alive: str = "5m",
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": keep_alive,
            "options": {
                # Conservative ceiling for the target 16 GB RAM / 8 GB VRAM PC.
                "num_ctx": self.bound_context(num_ctx),
                "temperature": max(0.0, min(float(temperature), 2.0)),
            },
        }
        response: requests.Response | None = None
        try:
            if cancel_event and cancel_event.is_set():
                return
            response = requests.post(
                f"{self.base_url}/api/chat", json=payload, stream=True,
                timeout=(self.connect_timeout, 120),
            )
            with self._response_lock:
                self._active_response = response
            if not response.ok:
                raise OllamaError(self._error_message(response))
            for raw_line in response.iter_lines(chunk_size=1, decode_unicode=True):
                if cancel_event and cancel_event.is_set():
                    break
                if not raw_line:
                    continue
                try:
                    event = json.loads(raw_line)
                except (TypeError, json.JSONDecodeError):
                    log.warning("Ignoring malformed Ollama stream event")
                    continue
                if event.get("error"):
                    raise OllamaError(str(event["error"]))
                message = event.get("message") or {}
                content = message.get("content")
                if isinstance(content, str) and content:
                    yield content
                if event.get("done"):
                    break
        except requests.RequestException as exc:
            if cancel_event and cancel_event.is_set():
                return
            raise OllamaError(f"Ошибка соединения с Ollama: {exc}") from exc
        finally:
            if response is not None:
                response.close()
            with self._response_lock:
                if self._active_response is response:
                    self._active_response = None

    @staticmethod
    def build_messages(
        records: list[Any], latest_image: str | None = None,
        system_prompt: str | None = None, max_history_chars: int = 24000,
        max_images: int = 2, max_image_bytes: int = 20 * 1024 * 1024,
        max_image_side: int = 1280,
    ) -> list[dict[str, Any]]:
        """Prepare bounded Ollama messages; call from a worker, not the Qt GUI thread."""
        history: list[dict[str, Any]] = []
        for record in records:
            role = getattr(record, "role", None)
            content = getattr(record, "content", None)
            image_path = getattr(record, "image_path", None)
            if isinstance(record, dict):
                role = record.get("role", role)
                content = record.get("content", content)
                image_path = record.get("image_path", image_path)
            if role not in {"user", "assistant", "system"}:
                continue
            item: dict[str, Any] = {"role": role, "content": content or ""}
            if image_path:
                item["_image_path"] = str(image_path)
            history.append(item)
        if latest_image and history and history[-1]["role"] == "user" and not history[-1].get("_image_path"):
            history[-1]["_image_path"] = latest_image

        total_chars = sum(len(str(item.get("content", ""))) for item in history)
        while len(history) > 2 and total_chars > max_history_chars:
            removed = history.pop(0)
            total_chars -= len(str(removed.get("content", "")))
            # Trim a complete old user/assistant exchange where possible.
            if removed["role"] == "user" and history and history[0]["role"] == "assistant":
                paired = history.pop(0)
                total_chars -= len(str(paired.get("content", "")))

        image_items = [item for item in history if item.get("_image_path")]
        keep_image_ids = {id(item) for item in image_items[-max(0, max_images):]} if max_images else set()
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        for item in history:
            message = {"role": item["role"], "content": item["content"]}
            image_path = item.get("_image_path")
            if image_path and id(item) in keep_image_ids:
                path = Path(image_path)
                if not path.is_file():
                    raise OllamaError(f"Файл изображения из истории не найден: {path.name}")
                try:
                    if path.stat().st_size > max_image_bytes:
                        raise OllamaError(
                            f"Изображение {path.name} превышает лимит {max_image_bytes // (1024 * 1024)} MB."
                        )
                    raw = path.read_bytes()
                except OllamaError:
                    raise
                except OSError as exc:
                    raise OllamaError(f"Не удалось прочитать изображение {path.name}: {exc}") from exc
                try:
                    import cv2
                    import numpy as np
                    decoded = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
                    if decoded is None:
                        raise ValueError("OpenCV не распознал формат изображения")
                    if len(decoded.shape) == 2:
                        decoded = cv2.cvtColor(decoded, cv2.COLOR_GRAY2BGR)
                    elif decoded.shape[2] == 4:
                        decoded = cv2.cvtColor(decoded, cv2.COLOR_BGRA2BGR)
                    height, width = decoded.shape[:2]
                    largest = max(width, height)
                    if largest > max_image_side:
                        scale = max_image_side / float(largest)
                        decoded = cv2.resize(
                            decoded, (max(1, round(width * scale)), max(1, round(height * scale))),
                            interpolation=cv2.INTER_AREA,
                        )
                    ok, encoded = cv2.imencode(".jpg", decoded, [cv2.IMWRITE_JPEG_QUALITY, 86])
                    if not ok:
                        raise ValueError("Не удалось сжать изображение")
                    image_bytes = encoded.tobytes()
                except ImportError as exc:
                    raise OllamaError("Для подготовки изображений необходим OpenCV. Переустановите базовые зависимости.") from exc
                except Exception as exc:
                    raise OllamaError(f"Не удалось подготовить изображение {path.name}: {exc}") from exc
                message["images"] = [base64.b64encode(image_bytes).decode("ascii")]
            messages.append(message)
        return messages
