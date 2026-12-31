"""Private Windows call checks, with invented observations and no audio hardware."""

import io
import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant import call_programs as programs, settings
from local_call_assistant.call_programs import Choices, Rule
from local_call_assistant.capture import session_watch
from local_call_assistant.capture.session_watch import Sample
from local_call_assistant.capture.side_process import _send
from local_call_assistant.config import Config, HomeserverConfig, ObsidianConfig, load_config
from local_call_assistant.desktop import call_background, recording_notice
from local_call_assistant.recording.call_end import CallEnd
from local_call_assistant.recording.call_start import CallStart
from local_call_assistant.web.calls import Calls
from local_call_assistant.web.controls import Controls
from local_call_assistant.web.server import CONTROL_ROUTES, ROUTES
from local_call_assistant.web.service import RequestError, Service

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "src/local_call_assistant"
ZOOM = {1: "zoom.exe"}
OTHER = {2: "pebble.exe"}


def sample(at, mic=ZOOM, playing=()):
    return Sample(at, frozenset(mic), frozenset(playing), owners=mic)


def test_rows_and_inheritance():
    seen = {"pebble.exe": "Pebble", "pythonw.exe": "Self"}
    shown = programs.rows({}, seen,
                          {"chrome.exe", "zoom.exe", "telegram.exe"})
    rows = shown["rows"]
    assert all(r["enabled"] and r["start"] == r["end"] == "same" for r in rows)
    assert [r["name"] for r in rows if r["group"] == "first"] == [
        "Browsers", "Zoom", "Microsoft Teams", "Slack", "WhatsApp", "Proton Meet", "Discord"]
    assert [r["name"] for r in rows if r["group"] == "more"] == [
        "Telegram", "Webex", "Signal", "GoTo Meeting", "RingCentral", "Jitsi Meet", "Element",
        "Viber", "Skype for Business"]
    assert [r["name"] for r in rows if r["group"] == "browser"] == ["Chrome"]
    assert shown["hidden_browser_starts"] == ["same"]
    assert programs.rows({"Browsers": Rule(False), "Firefox": Rule(True, "ask")}, {}, {})[
        "hidden_browser_starts"] == ["ask", "same"]
    assert shown["add"] == [{"file": "pebble.exe", "product": "Pebble"}]
    lines = programs.changes({}, ["pebble.exe|on|ask|same"], seen)
    choices = Choices("off", "auto", programs.parse(lines))
    assert choices.watches() and choices.resolve("pebble.exe") == Rule(True, "ask", "auto")
    assert choices.resolve("zoom.exe") == Rule(True, "off", "auto")
    assert not Choices("off", "auto", {}).watches()
    assert {file for file, p in programs.BY_FILE.items() if p.files[file] == "seen"} == {
        "zoom.exe", "slack.exe", "discord.exe", "telegram.exe", "whatsapp.root.exe",
        "ms-teams.exe", "msedge.exe", "firefox.exe", "chrome.exe"}


def test_browser_switch_and_own_choices():
    rules = {"Browsers": Rule(True, "ask", "off"), "Chrome": Rule(True, "same", "ask"),
             "Firefox": Rule(False)}
    choices = Choices("off", "auto", rules)
    assert choices.resolve("chrome.exe") == Rule(True, "ask", "ask")
    for browser in ("msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe"):
        assert choices.resolve(browser) == Rule(True, "ask", "off")
    assert not choices.resolve("firefox.exe").enabled
    rules["Browsers"] = Rule(False)
    assert not choices.resolve("chrome.exe").enabled and not choices.watches()


@pytest.mark.parametrize("file", ["pythonw.exe", "python.exe", "lca.exe", "msedgewebview2.exe",
                                  "C:\\bad.exe", "../bad.exe", "new.exe", "bad|name.exe"])
def test_no_free_text_or_self(file):
    seen = {} if file == "new.exe" else {file: ""}
    with pytest.raises(ValueError):
        programs.changes({}, [file + "|on|ask|same"], seen)


def test_old_settings_and_only_picks_on_disk(tmp_path, caplog):
    path = tmp_path / "config.toml"
    path.write_text('[recording]\ncall_end = "ask" # keep\n')
    config = load_config(tmp_path)
    assert config.call_start == "off" and not config.programs
    service = Service(config, SimpleNamespace(spool=None), SimpleNamespace(add=lambda job: None, busy_with=lambda: (None, 0)))
    service.calls = calls = Calls(service, lambda: None)
    controls = Controls(None, service, None)
    calls.receive(Sample(1, frozenset({1, 2}), frozenset(), owners=OTHER | ZOOM,
                         products={"pebble.exe": "Pebble Product"}))
    assert "Pebble Product" in json.dumps(controls.settings())
    assert "pebble" not in json.dumps(service.recorder_status()).lower()
    controls.save_settings({"values": {"call_start": "ask"},
                            "programs": ["pebble.exe|on|same|off", "Zoom|off|same|same"]})
    after = load_config(tmp_path)
    assert after.call_end == "ask" and after.call_start == "ask"
    assert after.programs["Zoom"] == Rule(False)
    assert "pebble.exe" in path.read_text() and "# keep" in path.read_text()
    assert "Pebble Product" not in path.read_text() and "zoom.exe" not in path.read_text()
    assert "pebble" not in caplog.text.lower() and list(tmp_path.iterdir()) == [path]
    with pytest.raises(settings.SettingsError):
        settings.changes_from({"call_start": "auto"}, config)
    assert all(route.local for route in (*CONTROL_ROUTES, *ROUTES)
               if route.pattern.fullmatch("/api/app/settings") or "/api/recorder" in route.pattern.pattern)


@pytest.mark.parametrize("file", ["claude.exe", "chatgpt.exe", "copilot.exe", "textinputhost.exe"])
def test_assistant_needs_a_pick(file):
    start = CallStart(Choices("ask", "auto", {}))
    for at in range(10):
        assert not start.observe(sample(at, {1: file}), False)
    start.choices.rules[file] = Rule()
    for at in range(10, 15):
        assert not start.observe(sample(at, {1: file}), False)
    assert start.observe(sample(15, {1: file}), False).program == file


@pytest.mark.parametrize("other", ["claude.exe", "textinputhost.exe", "pebble.exe", "slack.exe"])
def test_other_program_neither_ends_nor_extends_a_call(other):
    end = CallEnd("auto", 0, Choices("ask", "auto", {"Slack": Rule(False)}))
    for at in range(110):
        mic = {2: other} if at < 12 or at >= 20 else {}
        if 15 <= at < 50:
            mic.update(ZOOM)
        end.tick(at, sample(at, mic, {2}), heard=at)
        if at < 50:
            assert end.cut is None and not end.due
    assert end.cut == 55 and end.due


@pytest.mark.parametrize("mode", ["same", "off", "ask", "auto"])
def test_end_override_even_if_global_is_off(mode):
    end = CallEnd("off", 0, Choices("off", "off", {"Zoom": Rule(True, "same", mode)}))
    for at in range(70):
        end.tick(at, sample(at, ZOOM if at <= 10 else {}), heard=at)
    assert bool(end.notice) == (mode in ("ask", "auto"))
    assert end.due == (mode == "auto")


def test_only_unlisted_can_ask_but_never_cut_or_stop():
    end = CallEnd("auto", 0, Choices("ask", "auto", {}))
    for at in range(800):
        end.tick(at, sample(at, OTHER if at <= 10 else {}), heard=0)
        assert not end.due and end.cut is None
    assert end.notice.kind == "call" and end.notice.deadline is None


def opened(start, base=0):
    for at in range(base, base + 5):
        assert not start.observe(sample(at), False)
    return start.observe(sample(base + 5), False)


def test_one_window_timeout_and_uninterrupted_release():
    start = CallStart(Choices("ask", "auto", {}))
    both = ZOOM | {3: "slack.exe"}
    assert start.observe(sample(0, both), False) is None
    assert start.observe(sample(3, both), False) is None
    first = start.observe(sample(6, both), False)
    for at in range(7, 67):
        assert not start.observe(sample(at, both), False)
    assert first.closed.is_set()
    for at in range(67, 110):
        assert not start.observe(sample(at, {} if at < 86 else both), False)
    for at in range(110, 130):
        start.observe(sample(at, {}), False)
    assert opened(start, 130).token != first.token


def test_reconnect_close_manual_stop_and_tokens():
    start = CallStart(Choices("ask", "auto", {}))
    q = opened(start)
    assert not start.claim(q, q.token, 5)  # no window has bound its pipe yet
    q.alive = lambda: True
    assert not start.claim(q, "wrong", 5)
    assert start.claim(q, q.token, 5)
    assert not start.claim(q, q.token, 5)
    start.observe(sample(6, {}), False)
    assert not start.valid(q, 6)
    for at in range(7, 27):
        assert not start.observe(sample(at, {}), False)
    new = opened(start, 27)
    new.alive = lambda: True
    assert not start.claim(new, q.token, 32)
    new.closed.set()
    assert not start.claim(new, new.token, 32)
    for at in range(33, 75):
        assert not start.observe(sample(at), at < 50)
    start = CallStart(Choices("ask", "auto", {}))
    for at in range(80):
        assert not start.observe(sample(at), at < 20)


@pytest.mark.parametrize("answer", list(recording_notice.YES))
@pytest.mark.parametrize("remote", [False, True])
def test_window_answer_allows_only_what_the_window_named(tmp_path, answer, remote):
    config = Config(tmp_path, call_start="ask")
    if remote:
        config = replace(config, homeserver=HomeserverConfig(enabled=True, host="invented-host"),
                         obsidian=ObsidianConfig(inbox=tmp_path / "notes"))
    service = Service(config, SimpleNamespace(spool=None), None)
    given = []
    service.recorder = SimpleNamespace(
        start=lambda consent, chosen, sequence, **more: given.append(consent) or "job")

    service.start_recording(answer, "", False, {}, question=lambda: True)
    service.start_recording(answer, "", False, {}, shown=service.overview_destinations())
    window, page = given

    assert window.confirmed and window.state.value == answer
    for stage in ("transcription", "note"):
        assert window.needs_confirmation(config, stage) is remote
        assert not page.needs_confirmation(config, stage)


@pytest.mark.parametrize("answer", ["everyone-agreed", "only-me", "no", "ended", "busy", "dead", "running", "lost", "failed"])
def test_answer_uses_real_recorder_without_opening_it_in_advance(tmp_path, monkeypatch, answer):
    from test_recorder import FakeBackend, Recorder
    from local_call_assistant.storage.spool import RecordingSpool
    config = Config(tmp_path, call_start="ask")
    spool = RecordingSpool(tmp_path)
    backend, shown = FakeBackend(), []
    service = Service(config, SimpleNamespace(spool=spool), SimpleNamespace(add=lambda job: None, busy_with=lambda: (None, 0)))
    service.calls = calls = Calls(service, lambda: shown.append(True))
    service.recorder = recorder = Recorder(spool, backend, lambda job: None, calls.show_page,
                                           watcher=calls.subscribe, choices=calls.choices)
    controls = Controls(None, service, None)
    question = opened(calls.start, int(time.perf_counter()) - 5)
    replies = []

    def prompt(q, names, press):
        q.alive = lambda: True
        assert names == {"microphone": "microphone", "computer": "computer"}
        assert not backend.captures
        status = service.recorder_status()
        assert status["call_question"] is True
        assert q.token not in json.dumps(status) and q.program not in json.dumps(status)
        if answer == "busy":
            controls.outcome = "quit"
        if answer == "dead":
            q.closed.set()
        if answer == "running":
            with recorder.visible():
                service.start_recording("only-me", "", False, {}, sequence=recorder.status()["sequence"],
                                        shown=service.overview_destinations())
        if answer == "lost":
            q.alive = lambda: False
        if answer == "failed":
            from local_call_assistant.capture import CaptureError
            backend.problem = CaptureError("Test microphone disconnected.")
        timer = threading.Timer(.05, lambda: calls.receive(
            sample(time.perf_counter(), {} if answer == "ended" else ZOOM)))
        timer.start()
        try:
            state = answer if answer in (*recording_notice.YES, "no") else "only-me"
            replies.append(press(q.token, state))
            replies.append(press(q.token, state))
        finally:
            timer.join()

    monkeypatch.setattr(recording_notice, "ask", prompt)
    try:
        calls._ask(question)
        assert not service.recorder_status().get("call_question")
        accepted = answer in recording_notice.YES
        assert len(replies) == 2 and replies[1]
        assert bool(replies[0]) != accepted
        assert len(shown) == int(accepted)
        assert len(backend.captures) == int(accepted or answer == "running")
        if answer == "failed":
            assert "disconnected" in replies[0]
        if accepted:
            status = recorder.status()
            consent = spool.consent.get(status["job_id"])
            assert not consent.live_help_allowed and consent.state.value == answer
            assert "zoom" not in json.dumps(status).lower()
    finally:
        recorder.close()


def test_texts_match_and_no_window_title_api():
    page = (SOURCE / "web/static/page.js").read_text(encoding="utf-8")
    assert f'consentQuestion("record", "{recording_notice.CONSENT}"' in page
    assert len(recording_notice.YES) == 2
    for value, label in recording_notice.YES.items():
        assert f'choice("{value}", "{label}")' in page
    for name in ("call_programs.py", "capture/session_watch.py", "capture/windows_sessions.py",
                 "capture/side_process.py", "recording/call_start.py", "recording/call_end.py",
                 "desktop/recording_notice.py", "desktop/notice_style.py",
                 "desktop/call_background.py", "web/calls.py", "recording/recorder.py",
                 "web/static/page.js", "web/static/controls.js"):
        text = (SOURCE / name).read_text(encoding="utf-8").lower()
        for forbidden in ("getwindowtext", "uiautomation", "ui automation", "mainwindowtitle", "wm_gettext"):
            assert forbidden not in text, name


def test_installed_only_current_user_startup_and_uninstall(monkeypatch, tmp_path):
    import contextlib
    registry = {}
    module = SimpleNamespace(HKEY_CURRENT_USER="mine", REG_SZ=1, KEY_SET_VALUE=2)

    def open_key(user, key, *args):
        assert (user, key) == ("mine", call_background.RUN)
        return contextlib.nullcontext(registry)

    def get(key, name):
        if name not in key:
            raise FileNotFoundError
        return key[name]

    module.OpenKey = module.CreateKeyEx = open_key
    module.QueryValueEx = get
    module.SetValueEx = lambda k, n, _, t, v: k.update({n: (v, t)})
    module.DeleteValue = lambda k, n: k.pop(n)
    monkeypatch.setitem(sys.modules, "winreg", module)
    monkeypatch.setattr(call_background.installed, "program_folder", lambda: None)
    assert call_background.enabled() is None
    with pytest.raises(ValueError):
        call_background.change(True)
    config = Config(tmp_path, call_start="ask")
    service = Service(config, SimpleNamespace(spool=None), SimpleNamespace(add=lambda job: None, busy_with=lambda: (None, 0)))
    controls = Controls(None, service, None)
    monkeypatch.setattr(call_background.installed, "program_folder", lambda: tmp_path / "A B")
    assert call_background.enabled() is False
    call_background.change(True)
    assert call_background.enabled()
    command, kind = registry[call_background.VALUE]
    assert command.endswith('pythonw.exe" -B -m local_call_assistant.desktop --background')
    registry[call_background.VALUE] = (command.removesuffix(" --background"), kind)
    assert call_background.enabled()
    with monkeypatch.context() as broken:
        def fail(*args):
            raise settings.SettingsError("Cannot write")
        broken.setattr(settings, "save", fail)
        with pytest.raises(RequestError, match="Cannot write"):
            controls.save_settings({"values": {"call_end": "ask"}})
        assert call_background.registration() == (True, True)
    controls.save_settings({"values": {}})
    assert registry[call_background.VALUE] == (command, kind)
    with pytest.raises(RequestError, match="Ask me"):
        controls.save_settings({"values": {"call_start": "off"}, "startup": True})
    controls.save_settings({"values": {"call_start": "off"}, "startup": True,
                            "programs": ["Browsers|on|ask|same"]})
    assert call_background.enabled()
    controls.save_settings({"values": {}, "programs": ["Browsers|on|same|same"]})
    assert not registry
    call_background.change(True)
    call_background.change(False)
    assert not registry
    uninstall = (ROOT / "packaging/windows/installer.iss").read_text(encoding="utf-8").split("if CurUninstallStep = usUninstall then")[1]
    assert f"RegDeleteValue(HKCU, '{call_background.RUN}', '{call_background.VALUE}')" in uninstall


def test_idle_fast_and_off(monkeypatch):
    waits = []
    recording = [False]
    asking = [False]
    watcher = session_watch.Watcher(lambda s: None, lambda: recording[0], lambda: asking[0], False)
    assert not watcher.child
    watcher.close()
    watcher.thread.join(1)
    watcher.cancel.clear()
    watcher.idle = True

    def wait(seconds):
        waits.append(seconds)
        asking[0] = len(waits) == 1
        recording[0] = len(waits) == 2
        if len(waits) == 3:
            watcher.close()

    watcher.wake.wait = wait
    pipe = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO())
    for i in range(3):
        _send(pipe.stdout, b"S", json.dumps([[i, [], [], []], {}, {}]).encode())
    pipe.stdout.seek(0)
    monkeypatch.setattr(session_watch.time, "perf_counter", lambda: len(waits))
    watcher._poll(SimpleNamespace(process=pipe))
    assert waits == [3, 1, 1]


def test_watcher_retries_and_reports(monkeypatch):
    attempts = []

    def killed(*args, **kwargs):
        attempts.append(1)
        raise EOFError

    assert session_watch.RETRY == (60, 300, 1800)
    monkeypatch.setattr(session_watch, "_Child", killed)
    monkeypatch.setattr(session_watch, "RETRY", (0, 0, 0))
    watcher = session_watch.Watcher(lambda s: None, lambda: False, lambda: False, True)
    watcher.thread.join(2)
    assert watcher.failed and len(attempts) == 4


def test_private_window_consumes_one_answer_from_its_own_child(monkeypatch):
    q = opened(CallStart(Choices("ask", "auto", {})))
    received = []

    class Child:
        def __init__(self, request, cancel, *, command, timeout):
            assert q.closed is cancel and command == recording_notice.COMMAND
            assert request["token"] == q.token and q.token not in str(command)
            assert "Zoom" not in str(command)
            self.process = SimpleNamespace(stdout=io.BytesIO(), poll=lambda: None)
            for value in ("only-me", "everyone-agreed"):
                _send(self.process.stdout, b"B", (q.token + "|" + value).encode())
            self.process.stdout.seek(0)

    monkeypatch.setattr(recording_notice, "_Child", Child)
    recording_notice.ask(q, {}, lambda token, choice: received.append((token, choice)))
    assert q.closed.is_set() and received == [(q.token, "only-me")]
    assert not any("call-start" in route.pattern.pattern for route in (*ROUTES, *CONTROL_ROUTES))


def test_device_choices_survive_and_failed_watcher_is_reported(tmp_path):
    service = Service(Config(tmp_path), SimpleNamespace(spool=None), SimpleNamespace(add=lambda job: None))
    service.calls = calls = Calls(service, lambda: None)
    with pytest.raises(ValueError):
        calls.remember("microphone", "mint.exe")
    calls.remember("microphone", "3" * 64)
    assert Calls(service, lambda: None).last == {"microphone": "3" * 64}
    controls = Controls(None, service, None)
    assert not controls.settings()["watch_failed"]
    calls.watcher = SimpleNamespace(failed=True)
    assert controls.settings()["watch_failed"]


def test_idle_family_needs_no_recorder_and_webview_belongs_to_host():
    tree = {10: (0, "pythonw.exe"), 11: (10, "pythonw.exe"),
            20: (0, "WhatsApp.Root.exe"), 21: (20, "msedgewebview2.exe"),
            30: (0, "ms-teams.exe"), 31: (30, "msedgewebview2.exe")}
    families = session_watch.Families(10, int)
    mic, _, _ = families.group(tree, {11, 21, 31}, set(), recording=False)
    assert {families.programs[n] for n in mic} == {"whatsapp.root.exe", "ms-teams.exe"}
    with pytest.raises(ValueError):
        families.group(tree, {21}, set(), recording=True)


def test_killing_real_watcher_invalidates_sample_and_retries(monkeypatch):
    script = """
import sys, time, json
from local_call_assistant.capture.side_process import _send, _read
_read(sys.stdin.buffer, (b"?",))
_read(sys.stdin.buffer, (b"P",))
_send(sys.stdout.buffer, b"S", json.dumps([[time.perf_counter(), [], [], []], {}, {}]).encode())
time.sleep(30)
"""
    monkeypatch.setattr(session_watch, "COMMAND", (sys.executable, "-B", "-c", script))
    monkeypatch.setattr(session_watch, "RETRY", (0,))
    observations = []
    first, retried = threading.Event(), threading.Event()

    def receive(value):
        observations.append(value.complete)
        if value.complete:
            (retried if first.is_set() else first).set()

    watcher = session_watch.Watcher(receive, lambda: False, lambda: True, True)
    try:
        assert first.wait(5)
        process = watcher.child.process
        process.kill()
        assert retried.wait(5)
        assert observations == [True, False, True]
        assert watcher.child.process is not process
    finally:
        watcher.close()
        watcher.thread.join(3)


def test_failed_settings_write_undoes_startup(tmp_path, monkeypatch):
    state = [False]
    monkeypatch.setattr(call_background, "registration", lambda: (state[-1], False))
    monkeypatch.setattr(call_background, "change", lambda value, **kw: state.append(value))
    from local_call_assistant.web.controls import _startup_change
    with pytest.raises(OSError):
        with _startup_change({"startup": True}, watches=True):
            raise OSError
    assert state == [False, True, False]


def test_devices_offer_only_valid_saved_choices_after_restart(tmp_path):
    from local_call_assistant.web.server import Handler

    service = SimpleNamespace(config=Config(tmp_path), devices=lambda: {"microphone": [], "computer": []})
    calls = Calls(service, lambda: None)
    calls.remember("microphone", "a" * 64)
    calls.remember("computer", "b" * 64)
    replies = []
    handler = SimpleNamespace(server=SimpleNamespace(service=service), _json=replies.append)

    def preferences():
        service.calls = Calls(service, lambda: None)
        Handler.get_devices(handler)
        return replies[-1]["preferences"]

    assert preferences() == {"microphone": "a" * 64, "computer": "b" * 64}
    for bad in ("A" * 64, "a" * 63, 42, None):
        calls.preferences.write_text(json.dumps({"other": "a" * 64, "computer": bad}))
        assert preferences() == {}
