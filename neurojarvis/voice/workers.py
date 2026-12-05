from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
import urllib.request
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal

from .devices import resolve_input_device

log = logging.getLogger(__name__)

_SILERO_MODEL = None
_SILERO_LOCK = threading.Lock()


def _get_silero_v4():
    global _SILERO_MODEL
    if _SILERO_MODEL is not None:
        return _SILERO_MODEL
    with _SILERO_LOCK:
        if _SILERO_MODEL is not None:
            return _SILERO_MODEL
        import torch

        cache_dir = Path(os.getenv("LOCALAPPDATA", ".")) / "NeuroJarvisOS" / "silero_v4"
        cache_dir.mkdir(parents=True, exist_ok=True)
        model_file = cache_dir / "v4_ru.pt"

        if not model_file.exists() or model_file.stat().st_size < 10_000_000:
            url = "https://models.silero.ai/models/tts/ru/v4_ru.pt"
            temporary_file = model_file.with_suffix(".pt.download")
            try:
                with urllib.request.urlopen(url, timeout=30) as response, temporary_file.open("wb") as target:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
                if temporary_file.stat().st_size < 10_000_000:
                    raise RuntimeError("Silero v4 model download is incomplete or invalid")
                temporary_file.replace(model_file)
            finally:
                try:
                    temporary_file.unlink(missing_ok=True)
                except OSError:
                    log.warning("Could not remove temporary Silero model download", exc_info=True)

        importer = torch.package.PackageImporter(str(model_file))
        model = importer.load_pickle("tts_models", "model")
        model.to(torch.device("cpu"))
        _SILERO_MODEL = model
        return _SILERO_MODEL


def _clean_text_for_speech(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " Код приведён в окне чата. ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"https?://\S+", "ссылка", text)
    text = re.sub(r"[#*_~>\[\]\(\)\|]", " ", text)
    replacements = {
        r"\bNeuroJarvis\b": "Нейро Джарвис",
        r"\bJarvis\b": "Джарвис",
        r"\bHello\b": "Хэллоу",
        r"\bYes\b": "Йес",
        r"\bAI\b": "ИИ",
        r"\bPython\b": "Пайтон",
        r"\bWindows\b": "Виндовс",
        r"\bOllama\b": "Оллама",
    }
    for pattern, repl in replacements.items():
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    # Переводим оставшуюся латиницу в русскую транскрипцию, чтобы русская модель Silero не молчала
    latin_map = {
        "sh": "ш", "ch": "ч", "th": "з", "ph": "ф", "oo": "у", "ee": "и",
        "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
        "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
        "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у",
        "v": "в", "w": "в", "x": "кс", "y": "й", "z": "з",
    }
    lower_text = text.lower()
    for lat, cyr in latin_map.items():
        lower_text = lower_text.replace(lat, cyr)
    text = re.sub(r"\s+", " ", lower_text).strip()
    return text


def _split_sentences(text: str, max_len: int = 350) -> list[str]:
    raw_parts = re.split(r"(?<=[.!?…])\s+", text)
    chunks: list[str] = []
    current = ""
    for part in raw_parts:
        if not part:
            continue
        if len(current) + len(part) + 1 <= max_len:
            current = f"{current} {part}".strip()
        else:
            if current:
                chunks.append(current)
            if len(part) <= max_len:
                current = part
            else:
                for i in range(0, len(part), max_len):
                    chunks.append(part[i : i + max_len])
                current = ""
    if current:
        chunks.append(current)
    return chunks


class SpeechRecognitionWorker(QThread):
    transcript_ready = pyqtSignal(str)
    failed = pyqtSignal(str)
    status_changed = pyqtSignal(str)

    def __init__(self, model_path: str, parent=None, device_index: int = -1) -> None:
        super().__init__(parent)
        self.model_path = model_path
        self.device_index = int(device_index)
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=24)

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model
            model = Model(self.model_path)
            recognizer = KaldiRecognizer(model, 16000)
            try:
                available_devices = list(sd.query_devices())
                raw_default = sd.default.device[0]
                default_device = int(raw_default) if raw_default is not None and int(raw_default) >= 0 else None
            except Exception:
                available_devices = []
                default_device = None
            selected_device, device_name, used_fallback = resolve_input_device(
                self.device_index, available_devices, default_device
            )
            if used_fallback:
                self.status_changed.emit("Выбранный микрофон недоступен · использую системный микрофон")

            def audio_callback(indata, frames, time_info, status) -> None:
                try:
                    self._audio_queue.put_nowait(bytes(indata))
                except queue.Full:
                    try:
                        self._audio_queue.get_nowait()
                        self._audio_queue.put_nowait(bytes(indata))
                    except queue.Empty:
                        pass

            self.status_changed.emit(f"Слушаю · {device_name} · Vosk offline")
            stream_options = {
                "samplerate": 16000, "blocksize": 8000, "dtype": "int16",
                "channels": 1, "callback": audio_callback,
            }
            if selected_device is not None:
                stream_options["device"] = selected_device
            with sd.RawInputStream(**stream_options):
                while not self._stop_event.is_set():
                    try:
                        audio = self._audio_queue.get(timeout=0.25)
                    except queue.Empty:
                        continue
                    if recognizer.AcceptWaveform(audio):
                        try:
                            text = json.loads(recognizer.Result()).get("text", "").strip()
                        except (ValueError, AttributeError):
                            text = ""
                        if text:
                            self.transcript_ready.emit(text)
            try:
                final_text = json.loads(recognizer.FinalResult()).get("text", "").strip()
                if final_text:
                    self.transcript_ready.emit(final_text)
            except (ValueError, AttributeError):
                pass
        except Exception as exc:
            log.exception("Offline speech recognition unavailable")
            self.failed.emit(f"Ошибка микрофона/Vosk: {exc}")
        finally:
            self.status_changed.emit("Голосовой ввод остановлен")


class TextToSpeechWorker(QThread):
    completed = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, text: str, parent=None, speaker: str = "aidar", volume: float = 0.85) -> None:
        super().__init__(parent)
        self.text = text
        # "aidar" — чёткий мужской голос диктора, "eugene" — более низкий баритон
        self.speaker = speaker
        self.volume = max(0.0, min(float(volume), 1.0))
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass

    def run(self) -> None:
        try:
            clean_text = _clean_text_for_speech(self.text)
            if not clean_text:
                self.completed.emit()
                return

            import sounddevice as sd
            model = _get_silero_v4()
            sample_rate = 48000
            chunks = _split_sentences(clean_text[:4500])

            for chunk in chunks:
                if self._stop_event.is_set():
                    break
                audio = model.apply_tts(
                    text=chunk,
                    speaker=self.speaker,
                    sample_rate=sample_rate,
                    put_accent=True,
                    put_yo=True,
                )
                if self._stop_event.is_set():
                    break
                audio_data = audio.numpy() * self.volume
                sd.play(audio_data, samplerate=sample_rate, blocking=False)
                while sd.get_stream() and sd.get_stream().active:
                    if self._stop_event.is_set():
                        sd.stop()
                        break
                    self._stop_event.wait(0.03)

            self.completed.emit()
        except Exception as exc:
            log.exception("Silero TTS failed")
            self.failed.emit(f"Ошибка локального голоса Silero: {exc}")
