"""Kokoro ONNX CPU text-to-speech synthesis and WAV export."""

from __future__ import annotations

import os
import threading
import urllib.request
import wave
from pathlib import Path

import numpy as np

from text_chunker import chunk_text_for_tts

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_DIR = BASE_DIR / "models" / "kokoro"
KOKORO_MODEL_FILENAME = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILENAME = "voices-v1.0.bin"

KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/voices-v1.0.bin"
)

_VOICE_LANG_PREFIX_MAP: dict[str, str] = {
    "af": "en-us",
    "am": "en-us",
    "bf": "en-gb",
    "bm": "en-gb",
    "ef": "es",
    "em": "es",
    "ff": "fr-fr",
    "hf": "hi",
    "hm": "hi",
    "if": "it",
    "im": "it",
    "jf": "ja",
    "jm": "ja",
    "pf": "pt-br",
    "pm": "pt-br",
    "zf": "cmn",
    "zm": "cmn",
}


def infer_lang_from_voice(voice: str) -> str:
    """Infer the Kokoro language code from a voice identifier prefix."""
    normalized = (voice or "").strip().lower()
    if len(normalized) >= 2:
        prefix = normalized[:2]
        if prefix in _VOICE_LANG_PREFIX_MAP:
            return _VOICE_LANG_PREFIX_MAP[prefix]
    return "en-us"


def _has_model_pair(directory: Path) -> tuple[Path, Path] | None:
    model_path = directory / KOKORO_MODEL_FILENAME
    voices_path = directory / KOKORO_VOICES_FILENAME
    if model_path.is_file() and voices_path.is_file():
        return model_path, voices_path
    return None


def find_or_download_kokoro_models(model_dir: str | Path | None = None) -> tuple[str, str]:
    """Locate existing local Kokoro ONNX models or download them into ./models/kokoro."""
    candidates: list[Path] = []
    if model_dir is not None:
        candidates.append(Path(model_dir))
    env_dir = os.environ.get("KOKORO_MODEL_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))

    candidates.append(DEFAULT_MODEL_DIR)

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.append(Path(local_app_data) / "TalkTalk" / "models" / "kokoro")

    candidates.append(BASE_DIR.parent / "tts reader" / "models" / "kokoro")

    for candidate in candidates:
        found = _has_model_pair(candidate)
        if found is not None:
            return str(found[0]), str(found[1])

    target_dir = Path(model_dir) if model_dir is not None else DEFAULT_MODEL_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    model_path = target_dir / KOKORO_MODEL_FILENAME
    voices_path = target_dir / KOKORO_VOICES_FILENAME

    for url, path in ((KOKORO_MODEL_URL, model_path), (KOKORO_VOICES_URL, voices_path)):
        if not path.is_file():
            print(f"Downloading {path.name} to {target_dir}...")
            partial_path = path.with_suffix(path.suffix + ".part")
            urllib.request.urlretrieve(url, partial_path)
            os.replace(partial_path, path)

    return str(model_path), str(voices_path)


def _silence_samples(duration_sec: float, sample_rate: int) -> np.ndarray:
    count = max(0, int(round(duration_sec * sample_rate)))
    return np.zeros(count, dtype=np.float32)


class KokoroSynthesizer:
    """Thread-safe Kokoro ONNX synthesizer writing 16-bit mono WAV files."""

    def __init__(self, model_dir: str | Path | None = None) -> None:
        from kokoro_onnx import Kokoro

        model_path, voices_path = find_or_download_kokoro_models(model_dir)
        self.model_path = model_path
        self.voices_path = voices_path
        self._kokoro = Kokoro(model_path, voices_path)
        self._lock = threading.Lock()
        self.sample_rate = 24000
        # Warm up ONNX runtime so the first user request is fast.
        self._kokoro.create("Ready.", voice="af_heart", speed=1.0, lang="en-us")

    def list_voices(self) -> list[str]:
        """Return sorted list of available Kokoro voice IDs."""
        with self._lock:
            return sorted(self._kokoro.get_voices())

    def synthesize_to_wav(
        self,
        text: str,
        output_wav_path: str | Path,
        *,
        voice: str = "af_heart",
        speed: float = 1.2,
        lang: str | None = None,
        pad_start_sec: float = 0.25,
        pad_end_sec: float = 0.5,
        chunk_pause_sec: float = 0.15,
    ) -> dict[str, object]:
        """Synthesize text to a 16-bit mono PCM WAV file and return metadata."""
        chunks = chunk_text_for_tts(text)
        if not chunks:
            raise ValueError("Text is empty after normalization.")

        resolved_voice = (voice or "af_heart").strip() or "af_heart"
        resolved_speed = float(speed)
        if not (0.5 <= resolved_speed <= 2.5):
            raise ValueError("Speed must be between 0.5 and 2.5.")
        resolved_lang = (lang or "").strip() or infer_lang_from_voice(resolved_voice)

        pad_start = max(0.0, float(pad_start_sec))
        pad_end = max(0.0, float(pad_end_sec))
        chunk_pause = max(0.0, float(chunk_pause_sec))

        waveform_parts: list[np.ndarray] = []
        sample_rate = self.sample_rate

        with self._lock:
            for index, chunk in enumerate(chunks):
                samples, sr = self._kokoro.create(
                    chunk,
                    voice=resolved_voice,
                    speed=resolved_speed,
                    lang=resolved_lang,
                )
                sample_rate = int(sr)
                if index == 0 and pad_start > 0:
                    waveform_parts.append(_silence_samples(pad_start, sample_rate))
                waveform_parts.append(np.asarray(samples, dtype=np.float32))
                if index < len(chunks) - 1 and chunk_pause > 0:
                    waveform_parts.append(_silence_samples(chunk_pause, sample_rate))

        if pad_end > 0:
            waveform_parts.append(_silence_samples(pad_end, sample_rate))

        combined = np.concatenate(waveform_parts) if waveform_parts else np.zeros(0, dtype=np.float32)
        clipped = np.clip(combined, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype(np.int16)

        wav_path = Path(output_wav_path)
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(wav_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm16.tobytes())

        duration_seconds = round(len(pcm16) / float(sample_rate), 3) if sample_rate > 0 else 0.0
        return {
            "wav_path": str(wav_path),
            "sample_rate": sample_rate,
            "duration_seconds": duration_seconds,
            "chunks": len(chunks),
        }
