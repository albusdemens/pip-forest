"""Local bounded microphone capture and CPU Whisper transcription."""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np


class VoiceError(RuntimeError):
    pass


class VoiceInput:
    def __init__(self, root: Path, model: str | None = None, max_seconds: float = 20.0):
        self.root = Path(root)
        self.model_name = model or os.environ.get("MICRODUCK_WHISPER_MODEL", "tiny")
        self.max_seconds = max_seconds
        self.sample_rate = 16000
        self._model = None
        self._model_lock = threading.Lock()
        self._capture_lock = threading.Lock()
        self._stream = None
        self._process: subprocess.Popen | None = None
        self._audio_path: Path | None = None
        self._chunks: list[np.ndarray] = []
        self._sample_count = 0
        self._started = 0.0
        self._capture_error = ""

    @property
    def recording(self) -> bool:
        return self._stream is not None or self._process is not None

    def start(self) -> None:
        try:
            import sounddevice as sd
        except (ImportError, OSError):
            self._start_pulse()
            return

        with self._capture_lock:
            if self._stream is not None:
                raise VoiceError("A recording is already in progress")
            self._chunks = []
            self._sample_count = 0
            self._capture_error = ""
            self._started = time.monotonic()

            def callback(indata, _frames, _time_info, status):
                if status:
                    self._capture_error = str(status)
                remaining = int(self.max_seconds * self.sample_rate) - self._sample_count
                if remaining <= 0:
                    raise sd.CallbackStop
                chunk = indata[:remaining, 0].copy()
                self._chunks.append(chunk)
                self._sample_count += len(chunk)

            try:
                self._stream = sd.InputStream(
                    samplerate=self.sample_rate, channels=1, dtype="float32", callback=callback
                )
                self._stream.start()
            except Exception as exc:
                if self._stream:
                    self._stream.close()
                self._stream = None
                raise VoiceError(f"Microphone unavailable: {exc}") from exc

    def _start_pulse(self):
        """Use installed ffmpeg/PulseAudio when PortAudio is unavailable."""
        with self._capture_lock:
            if self.recording:
                raise VoiceError("A recording is already in progress")
            folder = self.root / "artifacts" / "audio"
            folder.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(suffix=".wav", dir=folder)
            os.close(fd)
            self._audio_path = Path(name)
            try:
                self._process = subprocess.Popen(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-y",
                        "-f",
                        "pulse",
                        "-i",
                        "default",
                        "-t",
                        str(self.max_seconds),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-c:a",
                        "pcm_s16le",
                        name,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                time.sleep(0.15)
                if self._process.poll() is not None:
                    _, error = self._process.communicate()
                    raise VoiceError(error.decode(errors="replace")[-300:])
            except (OSError, VoiceError) as exc:
                self._process = None
                self._audio_path.unlink(missing_ok=True)
                raise VoiceError(f"Microphone unavailable via ffmpeg/PulseAudio: {exc}") from exc

    def _finish_pulse(self) -> np.ndarray:
        proc, self._process = self._process, None
        path, self._audio_path = self._audio_path, None
        try:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise VoiceError("Audio recorder did not stop")
            return read_wav(path.read_bytes(), self.max_seconds + 0.1)
        finally:
            path.unlink(missing_ok=True)

    def cancel(self) -> None:
        with self._capture_lock:
            if self._process:
                try:
                    self._finish_pulse()
                except VoiceError:
                    pass
            if self._stream:
                self._stream.stop()
                self._stream.close()
                self._stream = None
            self._chunks = []

    def finish(self) -> np.ndarray:
        with self._capture_lock:
            if self._process:
                return self._finish_pulse()
            if self._stream is None:
                raise VoiceError("No microphone recording is active")
            self._stream.stop()
            self._stream.close()
            self._stream = None
            audio = np.concatenate(self._chunks) if self._chunks else np.empty(0, np.float32)
            self._chunks = []
        if len(audio) < self.sample_rate // 4:
            raise VoiceError("Recording is too short; hold Talk while speaking")
        if self._capture_error:
            raise VoiceError(f"Microphone capture failed: {self._capture_error}")
        return audio

    def transcribe(self, audio: np.ndarray | str | Path) -> str:
        from faster_whisper import WhisperModel

        # The model is loaded once, and inference is serialized. First use may download it.
        with self._model_lock:
            try:
                if self._model is None:
                    cache = self.root / "artifacts" / "cache" / "whisper"
                    cache.mkdir(parents=True, exist_ok=True)
                    self._model = WhisperModel(
                        self.model_name,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=4,
                        download_root=str(cache),
                    )
                source = str(audio) if isinstance(audio, Path) else audio
                segments, _info = self._model.transcribe(
                    source,
                    beam_size=3,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    no_speech_threshold=0.6,
                )
                text = " ".join(s.text.strip() for s in segments).strip()
            except Exception as exc:
                raise VoiceError(f"Whisper transcription failed: {exc}") from exc
        if not text:
            raise VoiceError("No speech detected")
        if len(text) > 2000:
            raise VoiceError("Transcription is too long")
        return text


def read_wav(data: bytes, max_seconds: float = 20.0) -> np.ndarray:
    """Validate upload duration before allocating a decoder or invoking Whisper."""
    import io
    from math import gcd

    from scipy.signal import resample_poly

    try:
        with wave.open(io.BytesIO(data)) as wav:
            rate = wav.getframerate()
            frames = wav.getnframes()
            channels = wav.getnchannels()
            if wav.getsampwidth() != 2 or channels not in (1, 2):
                raise VoiceError("Upload a 16-bit PCM mono or stereo WAV")
            if not 8000 <= rate <= 48000 or not 0.25 <= frames / rate <= max_seconds:
                raise VoiceError(f"Audio must be 0.25–{max_seconds:g}s at 8–48 kHz")
            raw = wav.readframes(frames)
            if len(raw) != frames * channels * 2:
                raise VoiceError("The WAV file is incomplete")
            audio = np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, channels)
            audio = audio.mean(axis=1) / 32768.0
            if rate != 16000:
                divisor = gcd(rate, 16000)
                audio = resample_poly(audio, 16000 // divisor, rate // divisor)
            return audio.astype(np.float32)
    except (wave.Error, EOFError) as exc:
        raise VoiceError("Upload a valid uncompressed WAV file") from exc
