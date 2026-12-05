from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import wave
from pathlib import Path
from typing import Protocol


class TranscriptionProvider(Protocol):
    def supports_language(self, language: str) -> bool: ...
    def transcribe(self, audio_path: str, language: str = "en") -> str: ...


class SpeechSynthesisProvider(Protocol):
    def supports_language(self, language: str) -> bool: ...
    def synthesize(self, text: str, language: str = "en") -> bytes: ...


class VoskFileTranscriber:
    """Fast neural STT adapter (Faster-Whisper) keeping full compatibility with VoskFileTranscriber interface."""

    def __init__(self, model_path: str | Path = "", language: str = "ru") -> None:
        self.model_path = Path(model_path).expanduser() if str(model_path).strip() else None
        self.language = language.lower()
        self._model = None
        self._model_lock = threading.Lock()

    def supports_language(self, language: str) -> bool:
        lang = language.lower().split("-")[0]
        return lang in {"ru", "en"}

    def _get_whisper_model(self):
        with self._model_lock:
            if self._model is None:
                from faster_whisper import WhisperModel
                try:
                    import torch
                    device = "cuda" if torch.cuda.is_available() else "cpu"
                except Exception:
                    device = "cpu"
                compute_type = "float16" if device == "cuda" else "int8"
                self._model = WhisperModel("small", device=device, compute_type=compute_type)
            return self._model

    def transcribe(self, audio_path: str, language: str = "en") -> str:
        path = Path(audio_path).expanduser()
        if not path.is_file() or path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("Audio file is missing or larger than 20 MB")
        try:
            with wave.open(str(path), "rb") as audio:
                channels = audio.getnchannels()
                sample_width = audio.getsampwidth()
                sample_rate = audio.getframerate()
                frame_count = audio.getnframes()
                if channels != 1 or sample_width != 2 or not 8000 <= sample_rate <= 48000:
                    raise ValueError("Audio must be mono, 16-bit PCM WAV at 8–48 kHz")
                if frame_count / float(sample_rate) > 60:
                    raise ValueError("Audio duration exceeds 60 seconds")

            model = self._get_whisper_model()
            lang_code = language.lower().split("-")[0]
            if lang_code not in {"ru", "en"}:
                lang_code = None

            segments, _ = model.transcribe(
                str(path),
                language=lang_code,
                beam_size=1,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=300),
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
            return text
        except ImportError as exc:
            raise RuntimeError("faster-whisper is not installed. Run: pip install faster-whisper") from exc


class WindowsSapiSpeechSynthesizer:
    """Realistic neural TTS adapter (Edge-TTS with SAPI fallback) keeping full interface compatibility."""

    VOICE_MAP = {
        "ru": "ru-RU-DmitryNeural",   # Реалистичный мужской голос (для женского замените на "ru-RU-SvetlanaNeural")
        "en": "en-US-AndrewNeural",   # Живой естественный английский голос (или "en-US-JennyNeural")
    }

    @staticmethod
    def _fallback_sapi(text: str) -> bytes:
        if os.name != "nt":
            raise RuntimeError("No TTS engine available")
        from comtypes.client import CreateObject
        voice = CreateObject("SAPI.SpVoice")
        with tempfile.TemporaryDirectory(prefix="neurojarvis-tts-") as temp_dir:
            output_path = Path(temp_dir) / "speech.wav"
            stream = CreateObject("SAPI.SpFileStream")
            stream.Open(str(output_path), 3, False)
            try:
                voice.AudioOutputStream = stream
                voice.Speak(text, 0)
            finally:
                try:
                    stream.Close()
                finally:
                    try:
                        voice.AudioOutputStream = None
                    except Exception:
                        pass
            return output_path.read_bytes()

    def supports_language(self, language: str) -> bool:
        lang = language.lower().split("-")[0]
        return lang in {"ru", "en"}

    @staticmethod
    async def _edge_synthesize_to_file(text: str, voice_name: str, output_path: Path) -> None:
        import edge_tts
        communicate = edge_tts.Communicate(text, voice_name, rate="+8%")
        await communicate.save(str(output_path))

    def synthesize(self, text: str, language: str = "en") -> bytes:
        clean_text = text.strip()
        if not clean_text or len(clean_text) > 4000:
            raise ValueError("Text must contain 1–4000 characters")

        lang = language.lower().split("-")[0]
        voice_name = self.VOICE_MAP.get(lang, self.VOICE_MAP["en"])

        try:
            with tempfile.TemporaryDirectory(prefix="neurojarvis-tts-") as temp_dir:
                mp3_path = Path(temp_dir) / "speech.mp3"
                asyncio.run(self._edge_synthesize_to_file(clean_text, voice_name, mp3_path))
                if mp3_path.is_file() and mp3_path.stat().st_size > 0:
                    return mp3_path.read_bytes()
        except Exception:
            pass

        return self._fallback_sapi(clean_text)
