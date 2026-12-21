import io
import wave

import numpy as np
import pytest

from microduck.voice import VoiceError, VoiceInput, read_wav


def wav_bytes(rate=16000, duration=1, channels=1, width=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(bytes(int(rate * duration) * channels * width))
    return out.getvalue()


def test_wav_decodes_and_resamples_stereo():
    audio = read_wav(wav_bytes(rate=48000, channels=2))
    assert len(audio) == 16000
    assert audio.dtype == np.float32


@pytest.mark.parametrize(
    "data",
    [
        b"not wav",
        wav_bytes(duration=21),
        wav_bytes(duration=0.1),
        wav_bytes(width=1),
        wav_bytes(rate=96000),
        wav_bytes()[:-100],
    ],
)
def test_rejects_invalid_uploads(data):
    with pytest.raises(VoiceError):
        read_wav(data)


def test_finish_requires_recording(tmp_path):
    with pytest.raises(VoiceError, match="No microphone"):
        VoiceInput(tmp_path).finish()
