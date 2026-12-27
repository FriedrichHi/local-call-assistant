"""Speak the kit's calls with voices already on this machine, two voices per call.

Run from the checkout: python -m tests.live_help_kit.voices [--out runtime/live-help-kit]

Two engines are used, both installed as system packages, nothing is downloaded:

- libespeak-ng (German and English variants), called through ctypes because the espeak-ng
  program itself is not installed;
- ffmpeg's flite filter (English only).

If either is missing the script names it and stops. Each call becomes one stereo WAV at
16 kHz, like the recorder's files: Fred on the left, the other side on the right. A JSON
timeline beside it gives each turn's start and end in seconds.
"""

from __future__ import annotations

import argparse
import array
import ctypes
import ctypes.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

from .kit import CALLS, FRED, Call, Voice

RATE = 16000
LEAD_IN = 0.5  # seconds of silence before the first turn
GAP = 0.7  # seconds between turns
ESPEAK_WORDS_PER_MINUTE = 160
_ESPEAK_SYNCHRONOUS = 2  # AUDIO_OUTPUT_SYNCHRONOUS
_ESPEAK_RATE = 1  # espeakRATE
_ESPEAK_UTF8 = 1  # espeakCHARS_UTF8
_ESPEAK_OK = 0  # EE_OK
# ffmpeg reads the text file's path inside a filter description, where ":", "'", "\\", "[",
# "]", "," and ";" mean something. Rather than escape them, only plain paths are accepted.
_PLAIN_PATH = re.compile(r"[A-Za-z0-9_./-]+")


class MissingTool(RuntimeError):
    pass


class Espeak:
    def __init__(self) -> None:
        name = ctypes.util.find_library("espeak-ng")
        if name is None:
            raise MissingTool("libespeak-ng (the espeak-ng speech library)")
        self._lib = ctypes.CDLL(name)
        self._samples = array.array("h")
        callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short),
                                         ctypes.c_int, ctypes.c_void_p)
        self._declare(callback_type)
        self._callback = callback_type(self._collect)  # kept alive for the library
        self.rate = self._lib.espeak_Initialize(_ESPEAK_SYNCHRONOUS, 500, None, 0)
        if self.rate <= 0:
            raise MissingTool("libespeak-ng data (espeak_Initialize failed)")
        self._lib.espeak_SetSynthCallback(self._callback)

    def _declare(self, callback_type: Any) -> None:
        """The C signatures from speak_lib.h, so ctypes passes each argument at its size."""
        lib, c = self._lib, ctypes
        lib.espeak_Initialize.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_int]
        lib.espeak_Initialize.restype = c.c_int
        lib.espeak_SetSynthCallback.argtypes = [callback_type]
        lib.espeak_SetSynthCallback.restype = None
        lib.espeak_SetVoiceByName.argtypes = [c.c_char_p]
        lib.espeak_SetVoiceByName.restype = c.c_int
        lib.espeak_SetParameter.argtypes = [c.c_int, c.c_int, c.c_int]
        lib.espeak_SetParameter.restype = c.c_int
        lib.espeak_Synth.argtypes = [c.c_void_p, c.c_size_t, c.c_uint, c.c_int, c.c_uint,
                                     c.c_uint, c.POINTER(c.c_uint), c.c_void_p]
        lib.espeak_Synth.restype = c.c_int
        lib.espeak_Synchronize.argtypes = []
        lib.espeak_Synchronize.restype = c.c_int

    def _collect(self, wav, count, _events) -> int:
        if wav and count > 0:
            self._samples.extend(wav[:count])
        return 0

    def speak(self, voice: str, text: str) -> bytes:
        if self._lib.espeak_SetVoiceByName(voice.encode()) != 0:
            raise MissingTool(f"espeak-ng voice {voice}")
        self._lib.espeak_SetParameter(_ESPEAK_RATE, ESPEAK_WORDS_PER_MINUTE, 0)
        self._samples = array.array("h")
        data = text.encode()
        status = self._lib.espeak_Synth(data, len(data) + 1, 0, 0, 0, _ESPEAK_UTF8, None, None)
        if status != _ESPEAK_OK or self._lib.espeak_Synchronize() != _ESPEAK_OK:
            raise RuntimeError(f"espeak-ng could not speak with {voice} (error {status})")
        if not self._samples:
            raise RuntimeError(f"espeak-ng gave no sound for: {text[:40]}")
        return _resample(self._samples.tobytes(), self.rate)


def _ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if path is None:
        raise MissingTool("ffmpeg")
    filters = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True,
                             text=True, check=True).stdout
    if " flite " not in filters:
        raise MissingTool("ffmpeg's flite filter (ffmpeg built with --enable-libflite)")
    return path


def _resample(raw: bytes, rate: int) -> bytes:
    command = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(rate),
               "-ac", "1", "-i", "-", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"]
    return subprocess.run(command, input=raw, capture_output=True, check=True).stdout


def _flite(voice: str, text: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        text_file = Path(folder) / "turn.txt"
        if not _PLAIN_PATH.fullmatch(str(text_file)) or not _PLAIN_PATH.fullmatch(voice):
            raise RuntimeError(f"temporary folder {folder!r} has characters ffmpeg's filter "
                               "syntax would misread; set TMPDIR to a plain path")
        text_file.write_text(text, encoding="utf-8")
        command = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                   f"flite=textfile={text_file}:voice={voice}", "-ar", str(RATE), "-ac", "1",
                   "-f", "s16le", "-"]
        return subprocess.run(command, capture_output=True, check=True).stdout


def speak(espeak: Espeak, voice: Voice, text: str) -> bytes:
    return espeak.speak(voice.name, text) if voice.engine == "espeak" else _flite(voice.name, text)


def build_call(espeak: Espeak, call: Call) -> tuple[bytes, list[dict]]:
    """Stereo 16-bit samples for the whole call, and the timeline of its turns."""
    left, right = array.array("h"), array.array("h")
    silence = array.array("h", bytes(int(LEAD_IN * RATE) * 2))
    left.extend(silence)
    right.extend(silence)
    timeline = []
    for index, turn in enumerate(call.turns):
        samples = array.array("h", speak(espeak, call.voices[turn.speaker][turn.language], turn.text))
        start = len(left) / RATE
        mine, theirs = (left, right) if turn.speaker == FRED else (right, left)
        mine.extend(samples)
        theirs.extend(array.array("h", bytes(len(samples) * 2)))
        timeline.append({"turn": index, "speaker": turn.speaker, "language": turn.language,
                         "question": turn.question, "text": turn.text,
                         "start": round(start, 3), "end": round(len(left) / RATE, 3)})
        gap = array.array("h", bytes(int(GAP * RATE) * 2))
        left.extend(gap)
        right.extend(gap)
    stereo = array.array("h", (0,)) * (2 * len(left))
    stereo[0::2], stereo[1::2] = left, right
    return stereo.tobytes(), timeline


def write_call(folder: Path, call: Call, frames: bytes, timeline: list[dict]) -> None:
    with wave.open(str(folder / f"{call.id}.wav"), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(frames)
    (folder / f"{call.id}.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1),
                                            encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("runtime/live-help-kit"))
    args = parser.parse_args(argv)
    try:
        _ffmpeg()
        espeak = Espeak()
    except MissingTool as missing:
        print(f"Missing: {missing}. Stopping here; nothing was made.", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    for call in CALLS:
        frames, timeline = build_call(espeak, call)
        write_call(args.out, call, frames, timeline)
        print(f"{call.id}: {timeline[-1]['end']:.1f} s, {len(timeline)} turns")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
