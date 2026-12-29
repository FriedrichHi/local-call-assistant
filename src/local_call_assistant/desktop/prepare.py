"""The last steps of the first start: get the speech model, try it, write the settings.

Run by launcher/windows/Install-Parts.ps1 with the Python it has just set up. What
happens is written as lines of JSON to the progress file the launcher's window reads,
and the result as one line of JSON on standard output.

The model is only fetched from the network if it is not on this computer yet, and only
the one that was asked for, because that is what the window said before the user agreed.
"""

from __future__ import annotations

import argparse
import errno
import json
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path

from local_call_assistant import settings
from local_call_assistant.config import config_path, default_runtime_root

STEP_MODEL, STEP_CHECK = "model", "check"
PROGRESS_SECONDS = 0.5
TEST_SECONDS, SAMPLE_RATE = 3, 16_000
OFFLINE, DISK_FULL, OTHER = "offline", "disk", "other"
NOT_HERE = "not-here"  # the model was to be on this computer already, and is not


class ModelNotHere(RuntimeError):
    """Nothing was to be downloaded, but the speech model is not on this computer."""
NETWORK_WORDS = ("connect", "timeout", "timedout", "network", "offline", "resolve", "proxy",
                 "ssl", "getaddrinfo", "localentrynotfound")


class Progress:
    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._lock = threading.Lock()

    def say(self, step: str, text: str, percent: int | None = None) -> None:
        if self._path is None:
            return
        line = json.dumps({"step": step, "state": "running", "text": text, "percent": percent})
        with self._lock, self._path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prepare")
    parser.add_argument("--model", required=True)
    parser.add_argument("--home", help="runtime root (default: per-user app data folder)")
    parser.add_argument("--progress", help="file to append progress lines to")
    parser.add_argument("--no-graphics-card", action="store_true",
                        help="do not try the graphics card")
    parser.add_argument("--no-download", action="store_true",
                        help="use the model only if it is on this computer already")
    args = parser.parse_args(argv)
    progress = Progress(Path(args.progress) if args.progress else None)
    root = Path(args.home) if args.home else default_runtime_root()
    try:
        result = prepare(args.model, root, progress, try_graphics_card=not args.no_graphics_card,
                         may_download=not args.no_download)
    except Exception as error:  # noqa: BLE001 - reported in plain words by the launcher
        print(json.dumps({"ok": False, "kind": kind_of(error),
                          "error": f"{type(error).__name__}: {error}"[:500]}))
        return 1
    print(json.dumps({"ok": True, **result}))
    return 0


def prepare(model: str, root: Path, progress: Progress, *,
            try_graphics_card: bool, may_download: bool = True) -> dict[str, object]:
    folder, downloaded = fetch_model(model, progress, may_download)
    device, problem = "cpu", None
    if try_graphics_card:
        progress.say(STEP_CHECK, "Trying the graphics card")
        problem = try_out(folder, "cuda")
        device = "cuda" if problem is None else "cpu"
    if device == "cpu":
        progress.say(STEP_CHECK, "Trying the speech model on the processor")
        failure = try_out(folder, "cpu")
        if failure is not None:
            raise RuntimeError(f"the speech model does not run on this computer: {failure}")
    return {"model": model, "device": device, "graphics_card_problem": problem,
            "downloaded": downloaded, "settings": write_settings(root, model)}


def fetch_model(model: str, progress: Progress, may_download: bool = True) -> tuple[str, bool]:
    """The folder of the model, and whether this setup downloaded all of it.

    A model that was partly here already (another program began it) is completed, but it
    does not count as this setup's: removing the program must not take it away.
    """
    from faster_whisper import download_model

    try:
        folder = download_model(model, local_files_only=True)
        if (Path(folder) / "model.bin").is_file():  # not only the start of a download
            return folder, False
    except Exception:  # noqa: BLE001 - not on this computer yet, whatever the library calls it
        pass
    if not may_download:
        raise ModelNotHere(f"the speech model {model} is not on this computer")
    megabytes = next((m.megabytes for m in settings.MODELS if m.name == model), None)
    was_here = settings.model_folder(model).exists()
    done = threading.Event()
    watcher = threading.Thread(target=_report, args=(model, megabytes, progress, done), daemon=True)
    watcher.start()
    try:
        return download_model(model), not was_here
    finally:
        done.set()
        watcher.join()


def _report(model: str, megabytes: int | None, progress: Progress, done: threading.Event) -> None:
    folder = settings.model_folder(model)
    while not done.wait(PROGRESS_SECONDS):
        have = _megabytes_in(folder)
        if megabytes:
            percent = min(99, round(100 * have / megabytes))
            progress.say(STEP_MODEL, f"Speech model {model}: {have} of {megabytes} MB", percent)
        else:
            progress.say(STEP_MODEL, f"Speech model {model}: {have} MB")


def _megabytes_in(folder: Path) -> int:
    try:
        # Only the blobs: the snapshot folder holds links to them, or copies of them.
        return sum(f.stat().st_size for f in (folder / "blobs").glob("*") if f.is_file()) // 2**20
    except OSError:
        return 0


def try_out(model_folder: str, device: str) -> str | None:
    """Transcribe a few seconds of a made-up tone. None if it works, else why not."""
    try:
        import numpy
        from faster_whisper import WhisperModel

        from local_call_assistant.transcription import nvidia_libraries_on_path

        moments = numpy.arange(TEST_SECONDS * SAMPLE_RATE, dtype=numpy.float32) / SAMPLE_RATE
        tone = (0.1 * numpy.sin(2 * numpy.pi * 220 * moments)).astype(numpy.float32)
        with nvidia_libraries_on_path() if device == "cuda" else nullcontext():
            model = WhisperModel(model_folder, device=device,
                                 compute_type="default" if device == "cuda" else "int8")
            segments, _ = model.transcribe(tone, language="en")
            list(segments)  # the work happens while the segments are read
    except Exception as error:  # noqa: BLE001 - any reason means: not on this device
        return f"{type(error).__name__}: {error}"[:300]
    return None


def write_settings(root: Path, model: str) -> str:
    """Switch transcription on with this model, unless there is a settings file already."""
    made = settings.create(root, [settings.Change("transcription", "enabled", True),
                                  settings.Change("transcription", "model", model)])
    return "created" if made else "kept"


def kind_of(error: BaseException) -> str:
    """Why it failed, as far as the launcher can say something useful about it."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ModelNotHere):
            return NOT_HERE
        if isinstance(current, OSError) and current.errno == errno.ENOSPC:
            return DISK_FULL
        words = f"{type(current).__name__} {current}".lower()
        if any(word in words for word in NETWORK_WORDS):
            return OFFLINE
        current = current.__cause__ or current.__context__
    return OTHER


if __name__ == "__main__":
    raise SystemExit(main())
