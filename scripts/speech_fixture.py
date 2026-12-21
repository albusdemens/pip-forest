"""Write synthetic speech to a WAV using the installed eSpeak NG library.

This is a test fixture generator, not microphone capture. Run in a separate
process because eSpeak exposes process-global callback and synthesis state.
ABI: https://github.com/espeak-ng/espeak-ng/blob/master/src/include/espeak-ng/speak_lib.h
"""

import argparse
import ctypes as c
import ctypes.util
import wave


def synthesize(text, output):
    library = ctypes.util.find_library("espeak-ng")
    if not library:
        raise RuntimeError("Synthetic speech checks require libespeak-ng")
    lib = c.CDLL(library)
    callback_type = c.CFUNCTYPE(c.c_int, c.POINTER(c.c_short), c.c_int, c.c_void_p)
    lib.espeak_Initialize.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_int]
    lib.espeak_Initialize.restype = c.c_int
    lib.espeak_SetSynthCallback.argtypes = [callback_type]
    lib.espeak_SetSynthCallback.restype = None
    lib.espeak_SetVoiceByName.argtypes = [c.c_char_p]
    lib.espeak_SetParameter.argtypes = [c.c_int, c.c_int, c.c_int]
    lib.espeak_Synth.argtypes = [
        c.c_void_p,
        c.c_size_t,
        c.c_uint,
        c.c_int,
        c.c_uint,
        c.c_uint,
        c.POINTER(c.c_uint),
        c.c_void_p,
    ]
    rate = lib.espeak_Initialize(2, 0, None, 0x8000)  # synchronous buffer retrieval
    if rate <= 0:
        raise RuntimeError("eSpeak initialization failed")
    chunks = []

    @callback_type
    def capture(samples, count, _events):
        if samples and count > 0:
            chunks.append(c.string_at(samples, count * 2))
        return 0

    try:
        lib.espeak_SetSynthCallback(capture)
        if lib.espeak_SetVoiceByName(b"en-us") != 0:
            raise RuntimeError("eSpeak English voice is unavailable")
        if lib.espeak_SetParameter(1, 145, 0) != 0:
            raise RuntimeError("eSpeak rate configuration failed")
        encoded = text.encode() + b"\0"
        if lib.espeak_Synth(encoded, len(encoded), 0, 1, 0, 1, None, None) != 0:
            raise RuntimeError("eSpeak synthesis failed")
        if not chunks:
            raise RuntimeError("eSpeak generated no speech")
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(b"".join(chunks))
    finally:
        lib.espeak_Terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    parser.add_argument("text")
    args = parser.parse_args()
    synthesize(args.text, args.output)
