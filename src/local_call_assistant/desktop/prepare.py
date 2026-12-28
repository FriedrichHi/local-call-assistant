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
import os
import sys
import threading
from contextlib import nullcontext
from pathlib import Path

from local_call_assistant import settings
from local_call_assistant.config import default_runtime_root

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

    def report_size(self, model: str, have: int, total: int | None) -> None:
        if total:
            percent = min(99, round(100 * have / total))
            self.say(STEP_MODEL, f"Speech model {model}: {have} of {total} MB", percent)
        else:
            self.say(STEP_MODEL, f"Speech model {model}: {have} MB")

    def say(self, step: str, text: str, percent: int | None = None) -> None:
        if self._path is None:
            return
        line = json.dumps({"step": step, "state": "running", "text": text, "percent": percent})
        with self._lock, self._path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")


class SettingsProgress(Progress):
    """Ask the parent before each try-out. Only the parent owns the write end."""

    def __init__(self) -> None:
        super().__init__(None)
        self._go = threading.Event()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        try:
            while os.read(0, 1) == b"1":
                self._go.set()
        finally:
            os._exit(1)  # parent gone

    def report_size(self, model: str, have: int, total: int | None) -> None:
        print(have, flush=True)

    def say(self, step: str, text: str, percent: int | None = None) -> None:
        if step == STEP_CHECK:
            print("check", flush=True)
            self._go.wait()
            self._go.clear()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prepare")
    parser.add_argument("--model", required=True)
    parser.add_argument("--home", help="runtime root (default: per-user app data folder)")
    parser.add_argument("--progress", help="file to append progress lines to")
    parser.add_argument("--no-graphics-card", action="store_true",
                        help="do not try the graphics card")
    parser.add_argument("--no-download", action="store_true",
                        help="use the model only if it is on this computer already")
    parser.add_argument("--no-settings", action="store_true", help="leave the settings file alone")
    parser.add_argument("--wait-for-check", action="store_true", help="wait for the page before trying")
    args = parser.parse_args(argv)
    if args.no_settings and args.model not in settings.DOWNLOADABLE:
        parser.error("Choose a speech model from the download list.")
    progress = (SettingsProgress() if args.wait_for_check else
                Progress(Path(args.progress) if args.progress else None))
    root = Path(args.home) if args.home else default_runtime_root()
    try:
        result = prepare(args.model, root, progress, try_graphics_card=not args.no_graphics_card,
                         may_download=not args.no_download, save_settings=not args.no_settings)
    except Exception as error:  # noqa: BLE001 - reported in plain words by the launcher
        if args.wait_for_check:
            print(kind_of(error))
            return 1
        print(json.dumps({"ok": False, "kind": kind_of(error),
                          "error": f"{type(error).__name__}: {error}"[:500]}))
        return 1
    print("ready" if args.wait_for_check else json.dumps({"ok": True, **result}))
    return 0


def prepare(model: str, root: Path, progress: Progress, *,
            try_graphics_card: bool, may_download: bool = True,
            save_settings: bool = True) -> dict[str, object]:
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
            "downloaded": downloaded, "settings": write_settings(root, model) if save_settings else "kept"}


def fetch_model(model: str, progress: Progress, may_download: bool = True) -> tuple[str, bool]:
    """The folder of the model, and whether this setup downloaded all of it.

    A model that was partly here already (another program began it) is completed, but it
    does not count as this setup's: removing the program must not take it away.
    """
    if model in settings.KNOWN:
        snapshot = settings.model_snapshot(model)
        if snapshot is not None:
            return str(snapshot), False
        if not may_download or model not in settings.DOWNLOADABLE:
            raise ModelNotHere(model)

    from faster_whisper import download_model

    if model not in settings.KNOWN:
        try:
            folder = download_model(model, local_files_only=True)
            if (Path(folder) / "model.bin").is_file():
                return folder, False
        except Exception:  # noqa: BLE001 - library has no cached copy
            pass
    if not may_download:
        raise ModelNotHere(f"the speech model {model} is not on this computer")
    known = settings.DOWNLOADABLE.get(model)
    megabytes = known.megabytes if known else None
    was_here = settings.model_folder(model).exists()
    done = threading.Event()
    watcher = threading.Thread(target=_report, args=(model, megabytes, progress, done), daemon=True)
    watcher.start()
    try:
        folder = download_model(model)
        if model in settings.KNOWN:
            snapshot = settings.model_snapshot(model)
            if snapshot is None:
                raise RuntimeError("The speech model download is incomplete.")
            folder = str(snapshot)
        return folder, not was_here
    finally:
        done.set()
        watcher.join()


def _report(model: str, megabytes: int | None, progress: Progress, done: threading.Event) -> None:
    folder = settings.model_folder(model)
    while not done.wait(PROGRESS_SECONDS):
        progress.report_size(model, _megabytes_in(folder), megabytes)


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
