"""The click on the icon: start, show what is running, pick another port, and end."""

import sys
import ctypes
import hashlib
import http.client
import json
import os
import re
import socket
import struct
import subprocess
import threading
import time
import zlib
from types import SimpleNamespace
from pathlib import Path

import pytest
from conftest import install_model

from local_call_assistant.capture import CaptureError
from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import APP_DIR_NAME, Config, PageConfig, load_config
from local_call_assistant import settings
from local_call_assistant.desktop import icon, installed, prepare, shortcuts, starter, window
from local_call_assistant.settings import MODELS, SettingsError
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.storage.ingest import INGEST_LOCK_NAME
from local_call_assistant.web import app as app_module, controls as controls_module
from local_call_assistant.web.app import ALREADY_RUNNING, PAGE_LOCK_NAME, Desktop, serve
from local_call_assistant.web.controls import CLOSED, QUIT

REPOSITORY = Path(__file__).resolve().parents[1]
LAUNCHER = REPOSITORY / "launcher" / "windows"
BYTE_ORDER_MARK = chr(0xFEFF)


@pytest.mark.parametrize("threads", [None, "4"])
def test_desktop_limits_numpy_before_import_but_children_keep_their_environment(threads, monkeypatch):
    if threads is None:
        monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
    else:
        monkeypatch.setenv("OPENBLAS_NUM_THREADS", threads)
    # A fresh interpreter, even when other tests have already imported numpy.
    code = """
import os, sys
from pathlib import Path
from types import SimpleNamespace

original = os.getenv("OPENBLAS_NUM_THREADS")
def observe(event, args):
    if event == "import" and args[0] == "numpy":
        print(os.getenv("OPENBLAS_NUM_THREADS"))

sys.addaudithook(observe)
from local_call_assistant.desktop import starter
from local_call_assistant.web import app
app.system_backend = object
app.sys = SimpleNamespace(platform="test")  # no Windows call watcher
service = SimpleNamespace(config=starter.Config(Path(".")), calls=None, spool=None,
                          recording_saved=None, recording_ended=None)
app._add_recorder(service, lambda: None)
check = 'import os, sys; sys.exit(str(os.getenv("OPENBLAS_NUM_THREADS")) != sys.argv[1])'
worker = app.Worker(Path("."), lambda root, job: [sys.executable, "-c", check, str(original)])
assert worker._start("job").wait(timeout=10) == 0
"""
    result = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True, timeout=30)
    assert result.stdout.splitlines() == [threads or "1"]


@pytest.fixture(autouse=True)
def no_sound_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests start the real program; it must never open a microphone here."""
    def none() -> None:
        raise CaptureError("no sound devices in tests")

    monkeypatch.setattr(app_module, "system_backend", none)


@pytest.fixture(autouse=True)
def no_real_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nor may they find, raise or close a window that is really open on this computer."""
    monkeypatch.setattr(window, "_page_windows", lambda root: [])
    monkeypatch.setattr(window, "_started", [])


def launcher_made(root: Path, monkeypatch: pytest.MonkeyPatch, record: object = None) -> Path:
    """Make this Python look like the one the Windows launcher set up in root."""
    setup = root / installed.SETUP_FOLDER
    (setup / "venv").mkdir(parents=True)
    (root / installed.LAUNCHER).mkdir(parents=True)
    monkeypatch.setattr(installed, "app_folder", lambda: root)
    monkeypatch.setattr(installed, "on_windows", lambda: True)
    monkeypatch.setattr(installed.sys, "prefix", str(setup / "venv"))
    if record is not None:  # PowerShell 5 can put a mark in front
        (setup / installed.SETUP_FILE).write_text(BYTE_ORDER_MARK + json.dumps(record), encoding="utf-8")
    return setup


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Running:
    """The program as the icon starts it, with a helper thread acting as the user."""

    def __init__(self, root: Path, act, port: int | None = None) -> None:
        self.config = Config(runtime_root=root, page=PageConfig(port=port or free_port()))
        self.opened: list[str] = []
        self.port: int | None = None
        self.error: BaseException | None = None
        self.desktop = Desktop(open_url=self.opened.append, started=self._started)
        self._act = act

    def _started(self, port: int) -> None:
        self.port = port
        starter._write_state(self.config.runtime_root / starter.STATE_FILE, port)
        threading.Thread(target=self._user, daemon=True).start()

    def _user(self) -> None:
        try:
            self._act(self)
        except BaseException as error:  # noqa: BLE001 - shown by the test
            self.error = error
            starter.ask_to_end(self.config, anyway=True)

    def run(self) -> int:
        code = serve(self.config, build_pipeline(self.config), open_browser=True,
                     desktop=self.desktop)
        if self.error is not None:
            raise self.error
        return code


def state_of(running: Running) -> dict:
    cookie = starter._sign_in(running.config, running.port)
    connection = http.client.HTTPConnection("127.0.0.1", running.port, timeout=5)
    try:
        connection.request("GET", "/api/app", headers={"Cookie": cookie})
        return json.loads(connection.getresponse().read())
    finally:
        connection.close()


def test_a_click_starts_the_page_in_its_window_and_quit_ends_it(tmp_path: Path) -> None:
    def user(running: Running) -> None:
        assert starter.running_port(running.config) == running.port == running.config.page.port
        assert starter.ask_to_end(running.config, anyway=False) == starter.ENDED

    running = Running(tmp_path, user)
    assert running.run() == 0 and running.desktop.outcome == QUIT
    assert re.fullmatch(rf"http://127\.0\.0\.1:{running.port}/sign-in#[\w-]{{43}}", running.opened[0])
    assert len(running.opened) == 1
    assert not starter._is_running(running.config)


def test_a_second_click_shows_the_page_that_is_already_running(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[str] = []
    monkeypatch.setattr(window, "open_page", lambda address, root: shown.append(address))

    def user(running: Running) -> None:
        in_front = iter([False, True])
        monkeypatch.setattr(window, "bring_to_front", lambda root: next(in_front))
        config = running.config
        assert serve(config, build_pipeline(config), open_browser=True,
                     desktop=Desktop(open_url=shown.append)) == ALREADY_RUNNING
        assert starter.bring_up(config) == 0  # no window is open: a new one, signed in
        assert starter.bring_up(config) == 0  # one is open: it only comes to the front
        starter.ask_to_end(config, anyway=False)

    running = Running(tmp_path, user)
    assert running.run() == 0
    assert len(shown) == 1 and shown[0].startswith(f"http://127.0.0.1:{running.port}/sign-in#")
    assert shown[0] != running.opened[0]  # a code of its own, which works once


def test_a_port_that_is_taken_does_not_stop_the_click(tmp_path: Path) -> None:
    def user(running: Running) -> None:
        assert running.port != taken
        assert starter.running_port(running.config) == running.port  # the next click finds it
        notice = state_of(running)["notice"]
        assert f"Port {taken} is used by another program" in notice and str(running.port) in notice
        starter.ask_to_end(running.config, anyway=False)

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        running = Running(tmp_path, user, port=taken)
        assert running.run() == 0
        assert running.opened[0].startswith(f"http://127.0.0.1:{running.port}/sign-in#")
        # Started with a command, the same port is an error with advice, as before.
        assert serve(running.config, build_pipeline(running.config), open_browser=False) == 2


def test_it_ends_by_itself_when_its_window_is_closed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(controls_module, "WATCH_SECONDS", 0.02)
    monkeypatch.setattr(controls_module, "CLOSED_SECONDS", 0.2)
    monkeypatch.setattr(controls_module, "FIRST_PAGE_SECONDS", 0.2)
    running = Running(tmp_path, lambda running: None)
    assert running.run() == 0 and running.desktop.outcome == CLOSED


def test_with_other_devices_it_stays_until_quit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(controls_module, "WATCH_SECONDS", 0.02)
    monkeypatch.setattr(controls_module, "CLOSED_SECONDS", 0.1)
    monkeypatch.setattr(controls_module, "FIRST_PAGE_SECONDS", 0.1)

    def user(running: Running) -> None:
        time.sleep(1)
        assert not state_of(running)["ends_with_window"]
        starter.ask_to_end(running.config, anyway=False)

    running = Running(tmp_path, user)
    running.config = Config(runtime_root=tmp_path, page=PageConfig(
        port=running.config.page.port, public_origin="https://calls.example.ts.net"))
    assert running.run() == 0 and running.desktop.outcome == QUIT


def test_new_settings_start_it_again_without_a_second_window(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    port = free_port()
    (tmp_path / "config.toml").write_text(f"[page]\nport = {port}\n", encoding="utf-8")
    rounds: list[tuple[bool, str | None]] = []
    opened: list[str] = []

    def one_round(config, pipeline, *, open_browser, desktop):
        rounds.append((open_browser, config.transcription.language))
        first = len(rounds) == 1

        def user() -> None:
            cookie = starter._sign_in(config, port)
            if first:
                starter._post(port, "/api/app/settings", {"values": {"language": "de"}}, cookie)
            else:
                starter._post(port, "/api/app/quit", {}, cookie)

        started = desktop.started
        desktop.started = lambda p: (started(p), threading.Thread(target=user, daemon=True).start())
        return serve(config, pipeline, open_browser=open_browser, desktop=desktop)

    monkeypatch.setattr(starter, "serve", one_round)
    monkeypatch.setattr(window, "open_page", lambda address, root: opened.append(address))
    monkeypatch.setattr(window, "close", lambda root: opened.append("closed"))
    assert starter.run(load_config(tmp_path), tmp_path) == 0
    assert rounds == [(True, None), (False, "de")]
    assert len(opened) == 2 and opened[1] == "closed"  # one window, closed at the very end
    assert not (tmp_path / starter.STATE_FILE).exists()


def restarted_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, between) -> tuple[list, list]:
    """Start from the icon, save new settings, end. ``between`` runs before the second round."""
    ports: list[int] = []
    windows: list[str] = []

    def one_round(config, pipeline, *, open_browser, desktop):
        first = not ports

        def user() -> None:
            cookie = starter._sign_in(config, ports[-1])
            if first:
                starter._post(ports[-1], "/api/app/settings", {"values": {"language": "de"}}, cookie)
            else:
                starter._post(ports[-1], "/api/app/quit", {}, cookie)

        if not first:
            between(ports[0])
        started = desktop.started
        desktop.started = lambda p: (started(p), ports.append(p),
                                     threading.Thread(target=user, daemon=True).start())
        return serve(config, pipeline, open_browser=open_browser, desktop=desktop)

    monkeypatch.setattr(starter, "serve", one_round)
    monkeypatch.setattr(window, "open_page", lambda address, root: windows.append(address))
    monkeypatch.setattr(window, "close", lambda root: windows.append("closed"))
    return ports, windows


def test_new_settings_keep_the_port_the_open_window_knows(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = socket.socket()  # another program has the port of the settings file ...
    other.bind(("127.0.0.1", 0))
    other.listen()
    taken = other.getsockname()[1]
    # ... and gives it up while the program runs: the open window still only knows its own.
    ports, windows = restarted_once(tmp_path, monkeypatch, lambda port: other.close())
    (tmp_path / "config.toml").write_text(f"[page]\nport = {taken}\n", encoding="utf-8")
    try:
        assert starter.run(load_config(tmp_path), tmp_path) == 0
    finally:
        other.close()
    assert len(ports) == 2 and ports[0] == ports[1] != taken
    assert len(windows) == 2 and windows[1] == "closed"  # one window, closed at the end


def test_a_port_that_is_lost_with_new_settings_gets_a_new_window(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from local_call_assistant.web import app

    thief = socket.socket()
    if sys.platform != "win32":  # else Linux keeps a port that was just closed for a minute
        thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    monkeypatch.setattr(app, "SAME_PORT_SECONDS", 0.5)
    monkeypatch.setattr(app, "SAME_PORT_RETRY_SECONDS", 0.1)
    ports, windows = restarted_once(
        tmp_path, monkeypatch, lambda port: (thief.bind(("127.0.0.1", port)), thief.listen()))
    (tmp_path / "config.toml").write_text(f"[page]\nport = {free_port()}\n", encoding="utf-8")
    try:
        assert starter.run(load_config(tmp_path), tmp_path) == 0
    finally:
        thief.close()
    assert len(ports) == 2 and ports[0] != ports[1]
    # The window that only knew the old port is closed, and a new one is signed in.
    assert [w if w == "closed" else w.split("/sign-in")[0] for w in windows] == [
        f"http://127.0.0.1:{ports[0]}", "closed", f"http://127.0.0.1:{ports[1]}", "closed"]


def test_asking_a_program_that_is_not_running_to_end(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config(runtime_root=tmp_path, page=PageConfig(port=free_port()))
    assert starter.ask_to_end(config, anyway=False) == starter.ENDED
    monkeypatch.setattr(starter, "_is_running", lambda config: True)  # held, but no answer
    assert starter.ask_to_end(config, anyway=False) == starter.NO_ANSWER


def test_the_lock_tells_whether_it_runs(tmp_path: Path) -> None:
    config = Config(runtime_root=tmp_path)
    assert not starter._is_running(config)
    if os.name == "nt":  # a lock of this very process only counts there
        lock = JobLock(tmp_path / "locks" / PAGE_LOCK_NAME)
        assert lock.acquire()
        try:
            assert starter._is_running(config)
        finally:
            lock.release()


def test_ending_for_an_update_never_cuts_a_recording(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Recording:
        def status(self) -> dict:
            return {"state": "recording", "message": ""}

    services: list = []

    class Kept(app_module.Service):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            services.append(self)

    def user(running: Running) -> None:
        service = services[0]
        real, service.recorder = service.recorder, Recording()
        try:
            assert starter.ask_to_end(running.config, anyway=True) == starter.STILL_RECORDING
        finally:
            service.recorder = real
        assert starter.ask_to_end(running.config, anyway=False) == starter.ENDED

    monkeypatch.setattr(app_module, "Service", Kept)
    assert Running(tmp_path, user).run() == 0


def test_ending_for_an_update_waits_for_a_transcript(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    services: list = []

    class Kept(app_module.Service):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            services.append(self)

    def user(running: Running) -> None:
        worker = services[0].worker
        real, worker.busy_with = worker.busy_with, lambda: ("a recording", [])
        try:
            assert starter.ask_to_end(running.config, anyway=False) == starter.STILL_WORKING
        finally:
            worker.busy_with = real
        assert starter.ask_to_end(running.config, anyway=False) == starter.ENDED

    monkeypatch.setattr(app_module, "Service", Kept)
    assert Running(tmp_path, user).run() == 0


def test_a_mistake_in_the_settings_file_is_said_in_a_window(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[str] = []
    monkeypatch.setattr(starter, "tell", told.append)
    (tmp_path / "config.toml").write_text("[page]\nport = 80\n", encoding="utf-8")
    assert starter.main(["--home", str(tmp_path)]) == 2
    assert "The settings file has a mistake" in told[0] and str(tmp_path / "config.toml") in told[0]
    assert "port must be a number from 1024 to 65535" in told[0]
    assert starter.main(["--home", str(tmp_path), "--quit"]) == 2 and len(told) == 1  # no window


def test_an_unexpected_problem_is_kept_for_a_report_and_said(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[str] = []
    monkeypatch.setattr(starter, "tell", told.append)
    monkeypatch.setattr(starter, "run", lambda config, home: 1 / 0)
    assert starter.main(["--home", str(tmp_path)]) == 1
    log = tmp_path / "logs" / starter.LOG_FILE
    assert str(log) in told[0] and "ZeroDivisionError" in log.read_text(encoding="utf-8")


def test_the_state_file_of_another_program_is_left_alone(tmp_path: Path) -> None:
    state = tmp_path / starter.STATE_FILE
    state.write_text(json.dumps({"pid": os.getpid() + 1, "port": 9000}), encoding="utf-8")
    starter._remove_own(state)
    config = Config(runtime_root=tmp_path)
    assert state.exists() and starter.running_port(config) == 9000
    for broken in ("", "{}", '{"port": "9000"}', '{"port": 70000}', "[1]"):
        state.write_text(broken, encoding="utf-8")
        assert starter.running_port(config) == config.page.port
    starter._write_state(state, 9001)
    starter._remove_own(state)
    assert not state.exists()


def test_an_update_is_only_noticed_in_the_environment_the_launcher_made(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert installed.record() is None and not starter._setup_changed()  # tests do not run from it
    setup = launcher_made(tmp_path, monkeypatch)
    wanted = {name: tmp_path / installed.LAUNCHER / name for _, name in starter.REQUIREMENTS}
    for file in wanted.values():
        file.write_bytes(b"numpy==1\r\n")
    assert not starter._setup_changed()  # no record of a setup: nothing to compare with
    digest = hashlib.sha256(b"numpy==1\r\n").hexdigest()
    record = {key: digest for key, _ in starter.REQUIREMENTS}
    (setup / installed.SETUP_FILE).write_text(BYTE_ORDER_MARK + json.dumps(record), encoding="utf-8")
    assert installed.record() == record and not starter._setup_changed()
    wanted["requirements-gpu.txt"].write_bytes(b"numpy==2\r\n")
    assert starter._setup_changed()
    wanted["requirements-gpu.txt"].unlink()
    assert not starter._setup_changed()  # nothing to compare with
    # A setup that was cut off, or a removal under way: the launcher looks first ...
    (setup / installed.UNFINISHED_FILE).write_text("setup started", encoding="utf-8")
    assert starter._setup_changed()
    (setup / installed.SETUP_FILE).write_text("", encoding="utf-8")  # ... also without a record
    assert installed.record() is None and starter._setup_changed()
    monkeypatch.setattr(installed.sys, "prefix", str(tmp_path / "another" / "venv"))
    assert not starter._setup_changed()  # not this program's business from another Python


def test_the_record_of_the_setup_only_counts_in_its_own_environment(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    setup = launcher_made(tmp_path, monkeypatch, {"model": "small"})
    assert installed.record() == {"model": "small"}
    (setup / installed.SETUP_FILE).write_text("[1]", encoding="utf-8")
    assert installed.record() is None  # not a record
    (setup / installed.SETUP_FILE).write_text('{"model": "small"}', encoding="utf-8")
    monkeypatch.setattr(installed.sys, "prefix", str(tmp_path / "another" / "venv"))
    assert installed.record() is None  # an environment of one's own
    monkeypatch.setattr(installed.sys, "prefix", str(setup / "venv"))
    monkeypatch.setattr(installed, "on_windows", lambda: False)
    assert installed.record() is None


def test_no_key_alone_starts_a_download_or_a_removal() -> None:
    launcher = REPOSITORY / installed.LAUNCHER
    setup = (launcher / "Setup-Window.ps1").read_text(encoding="ascii")
    assert "AcceptButton" not in setup and "$form.ActiveControl = $no" in setup
    assert "$form.AcceptButton = $cancel" in (launcher / "Remove-CallAssistant.ps1").read_text(encoding="ascii")


# ----- the icon on the desktop and the entry in the Start menu ---------------------------

def test_the_two_icons_are_switched_with_the_script_of_the_launcher(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    both_off = {"desktop": False, "start_menu": False}
    assert shortcuts.state() is None  # not set up by the launcher: nothing to offer
    with pytest.raises(SettingsError, match="not started from it"):
        shortcuts.change(both_off)
    on_desktop = tmp_path / "Call Assistant.lnk"
    on_desktop.write_bytes(b"")
    launcher_made(tmp_path, monkeypatch, {"shortcuts": {
        "desktop": str(on_desktop), "start_menu": str(tmp_path / "removed by hand.lnk")}})
    assert shortcuts.state() == {"desktop": True, "start_menu": False}
    ran: list[list[str]] = []

    def script(command: list[str], **_: object) -> subprocess.CompletedProcess:
        ran.append(command)
        on_desktop.unlink(missing_ok=True)
        return subprocess.CompletedProcess(command, len(ran) - 1)

    monkeypatch.setattr(shortcuts.subprocess, "run", script)
    assert shortcuts.change(both_off) == both_off
    assert ran[0][0] == "powershell.exe" and ran[0][-6:] == [
        "-File", str(tmp_path / installed.LAUNCHER / shortcuts.SCRIPT),
        "-Desktop", "0", "-StartMenu", "0"]
    with pytest.raises(SettingsError, match="could not be changed"):
        shortcuts.change({"desktop": True, "start_menu": True})  # the script failed
    assert ran[1][-4:] == ["-Desktop", "1", "-StartMenu", "1"]
    while len(ran) < shortcuts.NAME_TAKEN:  # the stand-in exits with the count of its runs
        ran.append([])
    with pytest.raises(SettingsError, match="belongs to something else"):
        shortcuts.change({"desktop": True, "start_menu": True})
    script_text = (REPOSITORY / installed.LAUNCHER / shortcuts.SCRIPT).read_text(encoding="ascii")
    assert f"exit {shortcuts.NAME_TAKEN} " in script_text


# ----- the window ----------------------------------------------------------------------

def test_the_window_is_a_browser_window_without_tabs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []
    monkeypatch.setattr(window.subprocess, "Popen", lambda command, **_: started.append(command))
    monkeypatch.setattr(window, "browser", lambda: Path("C:/Edge/msedge.exe"))
    window.open_page("http://127.0.0.1:8377/sign-in#code", tmp_path)
    command = started[0]
    assert command[0] == str(Path("C:/Edge/msedge.exe"))
    assert command[1] == "--app=http://127.0.0.1:8377/sign-in#code"
    assert f"--user-data-dir={tmp_path / 'window'}" in command  # not the user's own browser profile
    opened: list[str] = []
    monkeypatch.setattr(window, "browser", lambda: None)
    monkeypatch.setattr(window.webbrowser, "open", opened.append)
    window.open_page("http://127.0.0.1:8377/", tmp_path)
    assert opened == ["http://127.0.0.1:8377/"] and len(started) == 1


def test_the_browser_is_edge_or_chrome_and_only_on_windows() -> None:
    if os.name == "nt":
        assert window.browser() is None or window.browser().is_file()
    else:
        assert window.browser() is None
    assert not window.bring_to_front(REPOSITORY)  # no window in a test


class Browser:
    def __init__(self, ended: bool) -> None:
        self.ended, self.terminated = ended, False

    def poll(self) -> int | None:
        return 0 if self.ended else None

    def terminate(self) -> None:
        self.terminated = True


def test_when_the_program_ends_so_does_the_browser_it_started(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple] = []

    class User32:
        def PostMessageW(self, *message: int) -> None:  # noqa: N802 - the name Windows gives it
            asked.append(message)

    monkeypatch.setattr(window, "_page_windows", lambda root: [7] if root == tmp_path else [])
    monkeypatch.setattr(window, "_user32", User32)
    window.close(tmp_path)
    assert asked == []  # it opened no window, so it closes none
    mine = Browser(ended=False)
    monkeypatch.setattr(window, "_started", [mine])
    window.close(tmp_path)
    assert mine.terminated and asked == [] and window._started == []
    handed_over = Browser(ended=True)  # a browser that ran already took the window over
    monkeypatch.setattr(window, "_started", [handed_over])
    window.close(tmp_path)
    assert not handed_over.terminated and asked == [(7, window.WM_CLOSE, 0, 0)]


def test_only_the_windows_of_the_browser_with_this_profile_are_the_page(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    widget = window.BROWSER_WINDOW_CLASS
    mine, another_copy = tmp_path / "mine", tmp_path / "another copy"
    # handle: (class, process, visible, title). 90 and 91 are the hidden windows by which
    # two browsers are known, 5 is a helper window without a title.
    windows = {1: (widget, 10, True, "● REC · Local Call Assistant"),
               2: (widget, 20, True, "Local Call Assistant"), 3: ("Notepad", 10, True, "notes"),
               4: (widget, 10, False, "Local Call Assistant"), 5: (widget, 10, True, ""),
               90: (window.PROFILE_WINDOW_CLASS, 10, False, ""),
               91: (window.PROFILE_WINDOW_CLASS, 20, False, "")}
    profiles = {str(window.profile(mine)): 90, str(window.profile(another_copy)): 91}

    measured = []

    class User32:
        def FindWindowExW(self, parent, after, kind: str, title: str) -> int | None:  # noqa: N802
            assert parent.value == ctypes.c_void_p(window.HWND_MESSAGE).value
            assert kind == window.PROFILE_WINDOW_CLASS
            return profiles.get(title)

        def GetWindowThreadProcessId(self, handle: int, process) -> None:  # noqa: N802
            process._obj.value = windows[handle][1]

        def GetClassNameW(self, handle: int, text, length: int) -> None:  # noqa: N802
            text.value = windows[handle][0]

        def IsWindowVisible(self, handle: int) -> bool:  # noqa: N802
            return windows[handle][2]

        def GetWindowTextLengthW(self, handle: int) -> int:  # noqa: N802
            measured.append(handle)
            return len(windows[handle][3])

        def EnumWindows(self, look_at, _: int) -> None:  # noqa: N802
            for handle in (1, 2, 3, 4, 5):
                look_at(handle, 0)

    monkeypatch.undo()  # the real lookup, which the tests otherwise never reach
    monkeypatch.setattr(window, "_user32", User32)
    monkeypatch.setattr(window, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", lambda *args: lambda callback: callback, raising=False)
    assert window._page_windows(mine) == [1]
    assert measured == [1, 5]
    measured.clear()
    assert window._page_windows(another_copy) == [2]  # same title or not: never mixed up
    assert window._page_windows(tmp_path / "not running") == []
    assert measured == [2]


# ----- the icon --------------------------------------------------------------------------

def test_the_icon_is_a_windows_icon_with_every_size() -> None:
    data = icon.ico()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(icon.SIZES))
    end = 6 + 16 * count
    for index, size in enumerate(icon.SIZES):
        width, height, _, _, planes, bits, length, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * index)
        assert (width, height, planes, bits) == (size % 256, size % 256, 1, 32)
        assert offset == end
        picture = data[offset:offset + length]
        if size >= icon.PNG_FROM:
            assert picture.startswith(b"\x89PNG\r\n\x1a\n")
        else:
            assert struct.unpack_from("<Iii", picture) == (40, size, 2 * size)
        end += length
    assert end == len(data)


def test_the_icon_shows_the_sound_bars_on_a_dark_tile() -> None:
    size = 32
    picture = icon.pixels(size)

    def at(x: int, y: int) -> tuple[int, int, int, int]:
        return picture[y * size + x]

    assert at(0, 0)[3] < 64 and at(31, 31)[3] < 64     # the corners are rounded a little
    assert at(2, 16) == (*icon.PAPER, 255)             # the tile
    assert at(16, 16) == (*icon.GOLD, 255)             # the tallest bar, in the middle
    assert at(11, 16) == at(21, 16) == (*icon.INK, 255)
    assert at(6, 16) == at(26, 16) == (*icon.TEAL, 255)
    assert at(16, 3) == (*icon.PAPER, 255)             # above the tallest bar


def test_the_page_and_the_shortcut_show_the_same_logo() -> None:
    drawing = (REPOSITORY / "src/local_call_assistant/web/static/icon.svg").read_text(encoding="utf-8")
    for colour in (icon.PAPER, icon.INK, icon.GOLD, icon.TEAL):
        assert "#%02x%02x%02x" % colour in drawing
    for x, top, bottom, _ in icon.BARS:
        assert f"M{x:g} {top:g}v{bottom - top:g}" in drawing
    # The file the shortcut uses is the one this module draws. Other systems pack it differently.
    if LAUNCHER.is_dir() and sys.platform == "win32":
        assert (LAUNCHER / "call-assistant.ico").read_bytes() == icon.ico()


def test_the_icon_command_writes_the_file(tmp_path: Path) -> None:
    assert icon.main([str(tmp_path / "a.ico")]) == 0
    assert (tmp_path / "a.ico").read_bytes() == icon.ico()
    assert icon.main([]) == 2


def test_the_pictures_of_the_installer_are_the_same_drawing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wide, high, drawing = 64, 96, 32
    monkeypatch.setattr(icon, "INSTALLER_ICON", 16)
    monkeypatch.setattr(icon, "INSTALLER_PANEL", (wide, high, drawing))
    assert icon.main(["--installer", str(tmp_path)]) == 0
    assert (tmp_path / "small.png").read_bytes() == icon.png(16)
    panel = (tmp_path / "panel.png").read_bytes()
    assert panel.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack_from(">II", panel, 16) == (wide, high)
    start = panel.index(b"IDAT")
    rows = zlib.decompress(panel[start + 4:start + 4 + struct.unpack_from(">I", panel, start - 4)[0]])

    def at(x: int, y: int) -> tuple[int, ...]:
        begin = y * (1 + 4 * wide) + 1 + 4 * x
        return tuple(rows[begin:begin + 4])

    assert at(0, 0) == at(wide - 1, high - 1) == (*icon.PAPER, 255)  # filled to the corners
    assert at(wide // 2, high // 2) == (*icon.GOLD, 255)             # the tallest bar, in the middle
    assert at(wide // 2 - 5, high // 2) == (*icon.INK, 255)
    assert at(wide // 2, 8) == (*icon.PAPER, 255)                    # above the drawing


# ----- the last steps of the first start ---------------------------------------------------

def test_settings_are_made_once_and_never_written_over(tmp_path: Path) -> None:
    assert prepare.write_settings(tmp_path, "large-v3") == "created"
    config = load_config(tmp_path)
    assert (config.transcription.enabled, config.transcription.model) == (True, "large-v3")
    assert prepare.write_settings(tmp_path, "tiny") == "kept"
    assert load_config(tmp_path).transcription.model == "large-v3"
    (tmp_path / "config.toml").write_text("# my own\n", encoding="utf-8")
    assert not settings.create(tmp_path, [settings.Change("transcription", "model", "tiny")])
    assert (tmp_path / "config.toml").read_text(encoding="utf-8") == "# my own\n"


def test_only_a_model_that_was_not_here_at_all_counts_as_downloaded_by_the_setup(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    def download_model(model: str, local_files_only: bool = False) -> str:
        if local_files_only:
            raise FileNotFoundError("not complete on this computer")
        return str(install_model(model, 483_546_902))

    library = types.ModuleType("faster_whisper")
    library.download_model = download_model
    monkeypatch.setitem(sys.modules, "faster_whisper", library)
    monkeypatch.setattr(prepare.settings, "model_folder", lambda model: tmp_path / model)
    monkeypatch.setattr(prepare, "PROGRESS_SECONDS", 0.01)
    quiet = prepare.Progress(None)
    assert prepare.fetch_model("small", quiet) == (str(settings.model_snapshot("small")), True)
    (tmp_path / "tiny").mkdir()  # another program began this one
    assert prepare.fetch_model("tiny", quiet) == (str(settings.model_snapshot("tiny")), False)


def test_why_a_download_failed_is_told_apart() -> None:
    class ConnectError(Exception):
        pass

    try:
        try:
            raise ConnectError("[Errno 11001] getaddrinfo failed")
        except ConnectError as inner:
            raise RuntimeError("could not fetch the model") from inner
    except RuntimeError as error:
        assert prepare.kind_of(error) == prepare.OFFLINE
    assert prepare.kind_of(OSError(28, "No space left on device")) == prepare.DISK_FULL
    assert prepare.kind_of(ValueError("something else")) == prepare.OTHER


def test_progress_is_written_as_lines_the_launcher_reads(tmp_path: Path) -> None:
    progress = prepare.Progress(tmp_path / "progress.jsonl")
    progress.say("model", "Speech model small: 10 of 464 MB", 2)
    progress.say("check", "Trying the graphics card")
    lines = [json.loads(line) for line in (tmp_path / "progress.jsonl").read_text("utf-8").splitlines()]
    assert lines == [
        {"step": "model", "state": "running", "text": "Speech model small: 10 of 464 MB", "percent": 2},
        {"step": "check", "state": "running", "text": "Trying the graphics card", "percent": None}]
    prepare.Progress(None).say("model", "nowhere")  # without a file it says nothing


def test_a_failed_last_step_is_reported_as_one_line(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def no_network(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(prepare, "prepare", no_network)
    assert prepare.main(["--model", "small", "--home", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "ok": False, "kind": "offline", "error": "TimeoutError: timed out"}


# ----- the launcher's own files --------------------------------------------------------------

@pytest.mark.skipif(not LAUNCHER.is_dir(), reason="the launcher is not part of this copy")
def test_the_launcher_scripts_are_plain_ascii() -> None:
    # Windows PowerShell 5 reads a script without a mark as the local code page.
    scripts = [*LAUNCHER.glob("*.ps1"), *LAUNCHER.glob("*.psd1"), *LAUNCHER.glob("*.cmd"),
               *REPOSITORY.glob("*.cmd")]
    assert len(scripts) >= 5
    for script in scripts:
        script.read_bytes().decode("ascii")


@pytest.mark.skipif(not LAUNCHER.is_dir(), reason="the launcher is not part of this copy")
def test_every_package_the_launcher_installs_is_pinned_with_its_checksum() -> None:
    for name in ("requirements.txt", "requirements-gpu.txt"):
        text = (LAUNCHER / name).read_text(encoding="ascii")
        lines = [line for line in text.splitlines() if line and not line.lstrip().startswith("#")]
        packages = [index for index, line in enumerate(lines) if not line.startswith(" ")]
        assert packages, name
        for start, end in zip(packages, [*packages[1:], len(lines)]):
            assert re.fullmatch(r"[a-z0-9-]+==[\w.]+ \\", lines[start]), lines[start]
            sums = lines[start + 1:end]
            assert sums, lines[start]  # no package without a checksum of its own
            for position, line in enumerate(sums):
                last = " \\" if position < len(sums) - 1 else ""
                assert re.fullmatch(r"    --hash=sha256:[0-9a-f]{64}" + re.escape(last), line), line


@pytest.mark.skipif(not LAUNCHER.is_dir(), reason="the launcher is not part of this copy")
def test_the_first_start_offers_the_speech_models_of_the_settings() -> None:
    parts = (LAUNCHER / "Parts.psd1").read_text(encoding="ascii")
    # Where recordings are kept, which the scripts must know without asking Python.
    assert re.search(r"RuntimeFolder = '([^']+)'", parts).group(1) == APP_DIR_NAME
    assert (re.search(r"\$script:PageLock = '([^']+)'", (LAUNCHER / "Common.ps1").read_text(encoding="ascii"))
            .group(1) == f"locks\\{PAGE_LOCK_NAME}")
    assert f"$script:IngestLock = '{INGEST_LOCK_NAME}'" in (LAUNCHER / "Common.ps1").read_text(encoding="ascii")
    offered = re.findall(r"@\{ Name = '([^']+)';\s+Megabytes = (\d+);\s+About = '([^']+)' \}", parts)
    assert [(name, int(megabytes), about) for name, megabytes, about in offered] == [
        (model.name, model.megabytes, model.about) for model in MODELS]


def test_shutdown_disposes_idle_package(tmp_path, monkeypatch):
    from local_call_assistant.config import LiveHelpConfig
    config = Config(tmp_path, live_help=LiveHelpConfig(enabled=True, rule_file=tmp_path / "rule"))
    disposed = []

    def interrupted(config, service, gate, desktop):
        service.live_help.dispose = disposed.append
        raise KeyboardInterrupt

    monkeypatch.setattr(app_module, "_page_server", interrupted)
    monkeypatch.setattr(app_module.signal, "signal", lambda *args: None)
    app_module.serve(config, build_pipeline(config), open_browser=False)
    assert disposed


def test_prepare_uses_the_same_complete_snapshot_and_never_fetches_extras(tmp_path, monkeypatch):
    folder = install_model("tiny.en")
    quiet = prepare.Progress(None)
    assert prepare.fetch_model("tiny.en", quiet, False) == (str(folder), False)
    (folder / "tokenizer.json").unlink()
    with pytest.raises(prepare.ModelNotHere):
        prepare.fetch_model("tiny.en", quiet)
    install_model("tiny", 40)
    with pytest.raises(prepare.ModelNotHere):
        prepare.fetch_model("tiny", quiet, False)


@pytest.mark.parametrize("existing", [True, False])
def test_prepare_for_settings_only_tries_the_model(tmp_path, monkeypatch, existing):
    folder = install_model("tiny")
    tried = []
    monkeypatch.setattr(prepare, "try_out", lambda path, device: tried.append((path, device)))
    file = tmp_path / "config.toml"
    if existing:
        file.write_text("# kept")
    assert prepare.main(["--model", "tiny", "--home", str(tmp_path), "--no-settings"]) == 0
    assert tried == [(str(folder), "cuda")]
    assert file.read_text() == "# kept" if existing else not file.exists()


def test_sign_in_is_quiet_only_on_first_start(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('[recording]\nprograms = ["mint.exe|on|ask|same"]\n')
    seen, opened = [], []
    monkeypatch.setattr(window, "open_page", lambda url, root: opened.append(url))
    monkeypatch.setattr(starter, "tell", pytest.fail)
    monkeypatch.setattr(starter, "bring_up", lambda config: pytest.fail("brought forward"))

    def run_page(config, pipeline, *, open_browser, desktop):
        seen.append((open_browser, desktop.background))
        if len(seen) == 1:
            desktop.open_url("from tray")
            desktop.outcome = controls_module.RESTART
            (tmp_path / "config.toml").write_text("")
        return 0

    monkeypatch.setattr(starter, "serve", run_page)
    args = ["--home", str(tmp_path)]
    assert starter.main([*args, "--background"]) == 0
    assert seen == [(False, True), (False, False)] and opened == ["from tray"]
    assert starter.main(args) == 0
    assert seen[-1] == (True, False)


def test_second_sign_in_never_raises_the_page(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('[recording]\ncall_start = "ask"\n')
    raised = []
    monkeypatch.setattr(starter, "bring_up", lambda config: raised.append(True) or 0)
    monkeypatch.setattr(starter, "serve", lambda *a, **kw: ALREADY_RUNNING)
    args = ["--home", str(tmp_path)]
    assert starter.main([*args, "--background"]) == 0
    assert not raised
    assert starter.main(args) == 0
    assert raised == [True]


def test_nothing_to_watch_at_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(starter, "tell", pytest.fail)
    monkeypatch.setattr(starter, "serve", lambda *a, **kw: pytest.fail("started"))
    args = ["--home", str(tmp_path), "--background"]
    assert starter.main(args) == 0
    (tmp_path / "config.toml").write_text('[recording]\ncall_start = "ask"\n')
    monkeypatch.setattr(installed, "being_maintained", lambda: True)
    starter.main(args)
    monkeypatch.setattr(installed, "being_maintained", lambda: False)
    monkeypatch.setattr(starter, "_setup_changed", lambda: True)
    monkeypatch.setattr(starter, "_hand_over_to_launcher", lambda: pytest.fail("launcher"))
    starter.main(args)
    (tmp_path / "config.toml").write_text("[broken")
    starter.main(args)
    messages = []
    monkeypatch.setattr(starter, "tell", messages.append)
    assert starter.main(args[:-1]) == 2
    assert "mistake" in messages[0]


def test_sign_in_with_unfinished_setup_never_opens_a_port(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('[recording]\ncall_start = "ask"\n')
    monkeypatch.setattr(starter, "tell", pytest.fail)
    monkeypatch.setattr(app_module.first_start.FirstStart, "here",
                        lambda config: SimpleNamespace(held=True, stop=lambda: None))
    monkeypatch.setattr(app_module, "_page_server", lambda *a: pytest.fail("server opened"))
    starter.main(["--home", str(tmp_path), "--background"])


@pytest.mark.parametrize("available", [True, False])
def test_sign_in_only_serves_with_a_watcher_and_opens_from_tray(tmp_path, monkeypatch, available):
    from contextlib import nullcontext

    (tmp_path / "config.toml").write_text('[recording]\ncall_start = "ask"\n')
    opened, icons, served = [], [], []

    def add(service, show):
        if available:
            service.calls = SimpleNamespace(show_page=show, background=True, close=lambda: None,
                                            watcher=SimpleNamespace(cancel=threading.Event()))

    def wait():
        served.append(True)
        assert not opened and len(icons) == 1
        icons[0]()

    server = SimpleNamespace(server_address=("127.0.0.1", 9000), serve_forever=wait)
    monkeypatch.setattr(app_module, "_page_server", lambda *args: nullcontext(server))
    monkeypatch.setattr(app_module, "_add_recorder", add)
    monkeypatch.setattr(app_module.call_background, "tray", lambda show, stop: icons.append(show))
    monkeypatch.setattr(starter, "tell", pytest.fail)
    monkeypatch.setattr(window, "open_page", lambda url, root: opened.append(url))
    assert starter.main(["--home", str(tmp_path), "--background"]) == 0
    assert bool(served) == bool(icons) == bool(opened) == available
