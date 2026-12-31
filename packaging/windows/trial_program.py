"""Stands in for the open program while Test-Installer.ps1 tries an update and the removal.

It is the real page of the program, with made-up sound in the place of the microphone and
one recording that runs: a tone, confirmed as "only me". It opens no device. The trial of an in-app update also opens the actual window.
While it records, the file says each second "recording", the seconds recorded, the pieces
of sound delivered and the bytes in its data folder, so the test sees that sound arrives
and is written. If anything in it fails, the file says "failed" and why.
Started with the Python of the installation, after the speech parts are there:

    python trial_program.py <file that says how it stands> [open [seconds]]

With "open" it records nothing: the program is only open, and ends when it is asked to.
With a number after that, it says yes when it is asked to end and then takes that many
seconds, like a program that still finishes something.

It keeps its recording in the folder LCA_HOME names, like the program does, so the test
gives it a folder of its own. For GitHub's machine; it has no use anywhere else.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import subprocess
import tempfile
import math
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from local_call_assistant.capture import Device, OnAudio
from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config, load_config
from local_call_assistant.desktop import (
    first_start, starter, update_files, update_manifest, updates, window)
from local_call_assistant.web import app
from local_call_assistant.web.controls import Controls
from local_call_assistant.web.server import LOOPBACK

RATE, FREQUENCY, CHANNELS = 48_000, 440, 1
SIDES = ("microphone", "computer")
# With an address for other devices the program does not end when no window is open.
ELSEWHERE = "https://calls.example.ts.net"
STREAM_SECONDS = 30.0
SEEN_SECONDS = 30.0


class Tone:
    """Both sides play a tone in real time, until it is closed."""

    def __init__(self, on_audio: OnAudio, told: Told) -> None:
        self.on_audio = on_audio
        self.told = told
        self.closed = threading.Event()
        self.selected = {side: Device(side, side, True) for side in SIDES}
        for side in SIDES:
            threading.Thread(target=self._play, args=(side,), daemon=True).start()

    def _play(self, side: str) -> None:
        frames, sent, begun = RATE // 50, 0, time.perf_counter()
        try:
            while not self.closed.wait(max(0.0, begun + (sent + frames) / RATE - time.perf_counter())):
                times = (np.arange(frames) + sent) / RATE
                samples = (8_000 * np.sin(2 * math.pi * FREQUENCY * times)).astype("<i2")
                self.on_audio(side, RATE, CHANNELS, samples.tobytes())
                sent += frames
                self.told.piece()
        except Exception as error:  # noqa: BLE001 - nobody else would hear of it
            self.told.fail(f"the sound of the {side}", error)

    def lost(self) -> set[str]:
        return set()

    def overflows(self) -> int:
        return 0

    def close_side(self, side: str) -> None:
        raise NotImplementedError("the trial changes no device")

    def close(self) -> None:
        self.closed.set()


class Told:
    """What the threads have to say to the test: sound delivered, the page seen, a failure."""

    def __init__(self) -> None:
        self.pieces = 0
        self.failure = ""
        self.seen = threading.Event()
        self._lock = threading.Lock()

    def piece(self) -> None:
        with self._lock:
            self.pieces += 1

    def fail(self, where: str, error: Exception) -> None:
        with self._lock:
            self.failure = self.failure or f"failed: {where}: {type(error).__name__}: {error}"


class MadeUp:
    """In the place of the sound system: nothing of this computer is ever opened."""

    def __init__(self, told: Told) -> None:
        self.told = told

    def devices(self) -> dict[str, list[Device]]:
        return {side: [Device(side, side, True)] for side in SIDES}

    def open(self, chosen: dict[str, str], on_audio: OnAudio) -> Tone:
        return Tone(on_audio, self.told)


def watch(port: int, cookie: str, told: Told) -> None:
    """What an open page does: it reads the status lines and answers each one. Without
    that the program takes the page for closed, and saves and ends the recording."""
    try:
        host = f"{LOOPBACK}:{port}"
        connection = http.client.HTTPConnection(LOOPBACK, port, timeout=STREAM_SECONDS)
        connection.request("GET", "/api/recorder", headers={"Host": host, "Cookie": cookie})
        stream = connection.getresponse()
        while stream.readline():
            starter._post(port, "/api/recorder/answer", {}, cookie)
            told.seen.set()
        if not told.seen.is_set():
            raise ConnectionError("the program closed the line before it said anything")
    except Exception as error:  # noqa: BLE001 - nobody else would hear of it
        told.fail("the open page", error)


def _bytes_in(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())


class LocalRelease:
    """Only this trial can supply an installer from disk instead of GitHub."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.raw = json.dumps(dict(
            format=1, program=update_manifest.APP_ID, version="9.9.9", windows_version="9.9.9.100",
            commit="1" * 40, file=path.name, size=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(), changes=["Trial update."],
            requirements_sha256="1" * 64, gpu_requirements_sha256="2" * 64,
            parts_megabytes=92, gpu_megabytes=553)).encode()
        with tempfile.TemporaryDirectory() as work:
            key, message = Path(work) / "key", Path(work) / "message"
            message.write_bytes(update_manifest.PREFIX + self.raw)
            subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", key], check=True)
            self.key = subprocess.check_output(
                ["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])[-32:]
            self.signature = subprocess.check_output(
                ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", message])

    def stream(self, url: str, *args: Any):
        if url.endswith("/update.json"):
            yield self.raw
        elif url.endswith("/update.json.sig"):
            yield self.signature
        elif url.endswith("/download/v9.9.9/" + self.path.name):
            with self.path.open("rb") as source:
                yield from iter(lambda: source.read(65536), b"")
        else:
            raise ValueError


def get_update(port: int, cookie: str, manager: updates.Updates) -> dict[str, object]:
    for action in ("check", "get"):
        body: dict[str, object] = {"action": action}
        if action == "get":
            body["offer"] = manager.ticket
        starter._post(port, "/api/app/updates", body, cookie)
        deadline = time.monotonic() + 60
        while manager.phase and time.monotonic() < deadline:
            time.sleep(0.1)
    if not manager.ready:
        raise RuntimeError("The installer was not ready.")
    return {"action": "install", "offer": manager.ticket, "wait": False}


def record(config: Config, port: int, kept: dict[str, Any], says: Path, only_open: bool,
           told: Told) -> None:
    try:
        cookie = starter._sign_in(config, port)
        threading.Thread(target=watch, args=(port, cookie, told), daemon=True).start()
        # The page is seen before anything is recorded: its first answer has arrived.
        if not told.seen.wait(SEEN_SECONDS):
            raise TimeoutError(told.failure or "the page was not seen")
        install = get_update(port, cookie, kept["updates"]) if "updates" in kept else None
        if only_open:
            if install:
                answer, _ = starter._post(port, "/api/app/code", {}, cookie)
                address = app.sign_in_address(port, str(answer["code"]))
                if not window._start(address, config.runtime_root, threading.Event()):
                    raise RuntimeError("The window for the update did not load.")
                starter._post(port, "/api/app/updates", install, cookie)
            says.write_text("open", encoding="ascii")
        else:
            # The answer names the state it was given for, as the page's own answer does.
            sequence = kept["service"].recorder.status()["sequence"]
            starter._post(port, "/api/recorder/start",
                          {"state": "only-me", "summary": False, "sequence": sequence,
                           "destinations": kept["service"].jobs()["destinations"]}, cookie)
            if install:
                try:
                    starter._post(port, "/api/app/updates", install, cookie)
                except starter.Refused as refusal:
                    if refusal.status != 409 or "recording" not in str(refusal.answer):
                        raise
                else:
                    raise RuntimeError("Install was accepted while recording.")
        while only_open and not told.failure:
            if install:  # how the handover stands, for the message of the test
                manager = kept["updates"]
                says.write_text(f"open, phase '{manager.phase}', message '{manager.message}', "
                                f"outcome '{manager.outcome}', start {kept.get('start', 'not reached')}",
                                encoding="utf-8")
            time.sleep(1.0)
        while not told.failure:
            status = kept["service"].recorder.status()
            says.write_text(f"{status['state']} {status.get('seconds', 0):.0f} {told.pieces} "
                            f"{_bytes_in(config.runtime_root)}", encoding="ascii")
            time.sleep(1.0)
        says.write_text(told.failure, encoding="utf-8")
    except Exception as error:  # noqa: BLE001 - the test reads this file, there is no console
        says.write_text(f"failed: {type(error).__name__}: {error}", encoding="utf-8")


def _take_long_to_end(seconds: float) -> None:
    shut_down = Controls._shut_down

    def later(self: Controls) -> None:
        time.sleep(seconds)
        shut_down(self)

    Controls._shut_down = later  # type: ignore[method-assign]


def main(says: Path, only_open: bool, seconds_to_end: float = 0.0) -> int:
    try:
        if seconds_to_end:
            _take_long_to_end(seconds_to_end)
        return _run(says, only_open)
    except Exception as error:  # noqa: BLE001 - the test reads this file, there is no console
        says.write_text(f"failed: before it was open: {type(error).__name__}: {error}",
                        encoding="utf-8")
        return 1


def _run(says: Path, only_open: bool) -> int:
    kept: dict[str, Any] = {}
    if len(sys.argv) == 5:
        local = LocalRelease(Path(sys.argv[4]))

        def controls(*args: Any, **kwargs: Any) -> Controls:
            c = Controls(*args, **kwargs)
            c.updates = updates.Updates(c, key=local.key, transport=local)
            kept["updates"] = c.updates
            return c

        app.Controls = controls
        launch = update_files.launch

        def launch_and_tell(path: Path) -> Any:
            try:
                child = launch(path)
            except Exception as error:
                kept["start"] = f"failed: {type(error).__name__}: {error}"
                raise
            kept["start"] = "done"
            return child

        update_files.launch = launch_and_tell
    told = Told()
    add_recorder = app._add_recorder

    def with_made_up_sound(service: Any, show_page: Any) -> None:
        add_recorder(service, show_page)
        kept["service"] = service

    app.system_backend = lambda: MadeUp(told)
    app._add_recorder = with_made_up_sound
    # The speech parts were put there by the test, not by the first start: no setup page.
    first_start.FirstStart.here = classmethod(lambda cls, config: None)  # type: ignore[method-assign]
    config = load_config(None)
    config = replace(config, page=replace(config.page, public_origin=ELSEWHERE))
    state = config.runtime_root / starter.STATE_FILE

    def started(port: int) -> None:
        starter._write_state(state, port)
        threading.Thread(target=record, args=(config, port, kept, says, only_open, told),
                         daemon=True).start()

    desktop = app.Desktop(open_url=lambda address: None, started=started)
    try:
        return app.serve(config, build_pipeline(config), open_browser=False, desktop=desktop)
    finally:
        window.close(config.runtime_root)
        starter._remove_own(state)


def check_reopened() -> None:
    config = load_config(None)
    port = starter.running_port(config)
    cookie = starter._sign_in(config, port)
    for path, key, expected in (("/api/app", "version", "9.9.9"),
                                ("/api/app/updates", "outcome", "Updated to 9.9.9.")):
        connection = http.client.HTTPConnection(LOOPBACK, port, timeout=STREAM_SECONDS)
        try:
            connection.request("GET", path, headers={"Host": f"{LOOPBACK}:{port}", "Cookie": cookie})
            response = connection.getresponse()
            if response.status != 200 or json.loads(response.read())[key] != expected:
                raise RuntimeError("The reopened program did not confirm the update.")
        finally:
            connection.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["reopened"]:
        check_reopened()
        raise SystemExit(0)
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[2:3] == ["open"],
                          float(sys.argv[3]) if len(sys.argv) > 3 else 0.0))
