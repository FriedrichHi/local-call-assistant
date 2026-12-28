"""One-second observations on a steady clock, without Windows or a sound device."""

import json

import pytest

from local_call_assistant.capture.session_watch import Families, Sample, decode
from local_call_assistant.recording.call_end import CallEnd


def observe(end, start, through, mic=(), playing=()):
    for now in range(start, through + 1):
        end.tick(now, Sample(now, frozenset(mic), frozenset(playing)), heard=now)
    return end.notice


def call(mode="auto"):
    end = CallEnd(mode, 0)
    observe(end, 0, 10, [1])
    return end


@pytest.mark.parametrize("mic, playing", [([1], []), ([], [1])])
def test_one_sign_is_enough_to_keep_recording(mic, playing):
    end = call()
    assert not observe(end, 11, 80, mic, playing)
    assert not end.due


def test_two_families_and_an_unrelated_player():
    end = call()
    observe(end, 11, 21, [1, 2])
    assert not observe(end, 22, 100, [], [2])
    assert not observe(end, 101, 120, [], [3])
    assert observe(end, 121, 123, [], [3]).status(123)["seconds"] == 28
    assert end.cut == 106
    observe(end, 124, 150)
    assert not end.due
    observe(end, 151, 151)
    assert end.due


def test_short_and_interrupted_microphone_use_does_not_count():
    end = CallEnd("auto", 0)
    observe(end, 0, 9, [1])
    observe(end, 10, 10)
    observe(end, 11, 19, [1])
    assert not observe(end, 20, 100)
    assert not end.due


@pytest.mark.parametrize("back", [30, 60, 61])
def test_reconnect_cancels_both_clocks_even_at_deadline(back):
    end = call()
    observe(end, 11, back - 1)
    assert not observe(end, back, back, [], [1])
    assert end.cut is None and not end.due
    assert not observe(end, back + 1, back + 20)
    assert observe(end, back + 21, back + 21)


def test_keep_waits_for_new_mic_not_playback():
    end = call()
    observe(end, 11, 40)
    end.keep(40)
    observe(end, 41, 42, [], [1])
    assert not observe(end, 43, 110)
    observe(end, 111, 121, [2])
    assert observe(end, 122, 142)


def test_missing_or_hung_watcher_cannot_finish_a_countdown():
    end = call()
    observe(end, 11, 60)
    for now in range(61, 90):
        end.tick(now, None, heard=now)
        assert not end.due
    assert not end.notice and end.cut is None
    assert not observe(end, 90, 150)


def test_never_saw_a_call():
    end = CallEnd("auto", 0)
    assert not observe(end, 0, 100)
    assert not end.due


@pytest.mark.parametrize("mode", ["auto", "ask", "off"])
def test_silence_without_watcher_and_pause(mode):
    end = CallEnd(mode, 0)
    for now in range(615):
        end.tick(now, None, heard=min(now, 15))
    assert not end.notice
    end.tick(615, None, heard=15)
    if mode == "off":
        assert not end.notice
        return
    assert end.notice.status(615)["seconds"] == (120 if mode == "auto" else None)
    end.tick(734, None, heard=15)
    assert not end.due
    end.tick(735, None, heard=15)
    assert end.due == (mode == "auto")
    end = call(mode)
    observe(end, 11, 35)
    end.reset(35)
    end.tick(1834, None, heard=15, paused=True)
    assert not end.notice
    end.tick(1835, None, heard=15, paused=True)
    assert end.notice.kind == "pause" and not end.due
    end.tick(5000, None, heard=15, paused=True)
    assert not end.due


def test_sound_cancels_silence_and_keep_buys_another_ten_minutes():
    end = CallEnd("auto", 0)
    end.tick(600, None, heard=0)
    end.tick(720, None, heard=720)
    assert not end.notice and not end.due
    end.tick(1320, None, heard=720)
    end.keep(1320)
    end.tick(1919, None, heard=720)
    assert not end.notice


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_no_countdown(mode):
    end = call(mode)
    observe(end, 11, 150)
    assert bool(end.notice) == (mode == "ask")
    assert not end.due and end.cut is None


def test_browser_parent_helpers_launcher_and_own_family():
    tree = {10: (0, "explorer.exe"), 20: (10, "Mist.exe"), 21: (20, "Mist.exe"),
            22: (20, "Cloud.exe"), 30: (10, "Launch.exe"), 31: (30, "Chat.exe"),
            40: (10, "Start.exe"), 41: (40, "Us.exe"), 42: (41, "Mic.exe")}
    families = Families(41)
    mic, playing = families.group(tree, {21, 31, 42}, {20, 30, 41, 40})
    assert len(mic) == 2 and mic == playing
    del tree[30], tree[21]
    assert families.group(tree, {31, 41}, {22, 42})[0] | families.group(tree, {41}, {22})[1] == mic
    assert families.group(tree, {41}, {42}) == (set(), set())
    with pytest.raises(ValueError):  # even the recorder is missing
        families.group(tree, set(), set())


@pytest.mark.parametrize("bad", [[], {}, None, [1, [True], []], [1, [-1], []], [1, ["Mist.exe"], []], [8, [], []], [-2, [], []]])
def test_nonsense_is_not_inactivity(bad):
    with pytest.raises(ValueError):
        decode(json.dumps(bad).encode(), 1)


def test_setting_round_trip(tmp_path):
    from local_call_assistant import settings
    from local_call_assistant.config import load_config

    config = load_config(tmp_path)
    assert config.call_end == "auto"
    for value in ("ask", "off", "auto"):
        config = settings.save(tmp_path, settings.changes_from({"call_end": value}, config))
        assert settings.describe(load_config(tmp_path))["values"]["call_end"] == value
    with pytest.raises(settings.SettingsError):
        settings.changes_from({"call_end": "perhaps"}, config)
    (tmp_path / "config.toml").write_text('[recording]\ncall_end = true')
    with pytest.raises(ValueError):
        load_config(tmp_path)


@pytest.mark.parametrize("failure", ["dead", "stuck", "partial", "nonsense"])
def test_watcher_process_is_bounded_and_quiet(failure, monkeypatch, caplog):
    import sys
    from local_call_assistant.capture import session_watch, side_process

    program = """
import sys, time
from local_call_assistant.capture.side_process import _read, _send, HEADER
_read(sys.stdin.buffer, (b"?",))
if sys.argv[1] == "dead":
    raise ValueError("Mist.exe")
if sys.argv[1] == "partial":
    sys.stdout.buffer.write(HEADER.pack(b"S", 200))
    sys.stdout.buffer.flush()
if sys.argv[1] == "nonsense":
    _send(sys.stdout.buffer, b"S", b"Mist.exe")
time.sleep(30)
"""
    assert session_watch.COMMAND == (sys.executable, "-B", "-m", session_watch.__name__)
    monkeypatch.setattr(session_watch, "COMMAND", (sys.executable, "-B", "-c", program, failure))
    monkeypatch.setattr(side_process, "START_TIMEOUT", 1.0)
    watcher = session_watch.Watcher()
    assert watcher.poll() is None
    assert watcher.cancel.wait(4)
    assert watcher.poll() is None
    assert "Mist.exe" not in caplog.text


def test_incomplete_look_or_device_change_invalidates_notice():
    end = call()
    assert observe(end, 11, 60)
    end.tick(61, Sample(61, frozenset(), frozenset(), complete=False), heard=0)
    assert not end.notice and not end.due and end.cut is None
    assert not observe(end, 62, 140)


def test_returning_family_after_keep_already_qualified():
    end = call()
    observe(end, 11, 40)
    end.keep(40)
    observe(end, 41, 41, [1])
    assert observe(end, 42, 62)


def test_process_killed_still_needs_both_clocks():
    table = {17: (0, "Wind.exe"), 18: (17, "Wave.exe"), 31: (0, "Mint.exe")}
    families = Families(31)
    mic, playing = families.group(table, {31, 18}, {17})
    end = CallEnd("auto", 0)
    observe(end, 0, 10, mic, playing)
    del table[17], table[18]
    mic, playing = families.group(table, {31}, set())
    assert not observe(end, 11, 30, mic, playing)
    assert observe(end, 31, 60, mic, playing)
    assert not end.due
    observe(end, 61, 61, mic, playing)
    assert end.due


def test_child_pipe_carries_only_temporary_numbers_and_ends_on_eof():
    import subprocess
    import sys
    from local_call_assistant.capture.side_process import _read, _send

    program = """
import sys, types
from local_call_assistant.capture.session_watch import _serve
tree = {99771:(0,"Mist.exe"), 99772:(99771,"Wind.exe"), 99773:(0,"Mint.exe")}
def snapshot():
    return tree, {99772,99773}, {99771}, (1, 1)
sys.modules["local_call_assistant.capture.windows_sessions"] = types.SimpleNamespace(snapshot=snapshot)
_serve()
"""
    with subprocess.Popen([sys.executable, "-B", "-c", program], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            _send(process.stdin, b"?", b'{"owner":"99773"}')
            _, data = _read(process.stdout, (b"S",))
            at, mic, output = json.loads(data)
            assert decode(data, at).mic == {2}
            assert mic == output and b"exe" not in data
            process.stdin.close()
            assert process.wait(3) == 0
            assert process.stderr.read() == b""
        finally:
            process.kill()


@pytest.mark.parametrize("reply", [b"keep", b"stop", b"wrong"])
def test_window_has_no_identifying_arguments_or_free_form_actions(reply, monkeypatch):
    import io
    import sys
    import threading
    from local_call_assistant.desktop import recording_notice
    from local_call_assistant.capture.side_process import _send

    actions = []
    calls = []

    class Child:
        def __init__(self, request, cancel, command):
            calls.append((request, command))
            self.process = self
            self.stdout = io.BytesIO()
            _send(self.stdout, b"H", b".")
            _send(self.stdout, b"B", reply)
            self.stdout.seek(0)

    monkeypatch.setattr(recording_notice, "_Child", Child)
    cancel = threading.Event()
    recording_notice.show(cancel, 34, False, actions.append)
    assert cancel.wait(2)
    assert calls == [({"deadline": "34", "paused": "no"},
                      (sys.executable, "-B", "-m", recording_notice.__name__))]
    assert actions == ([] if reply == b"wrong" else [reply.decode()])


def test_notice_route_is_private_and_bound_to_the_exact_body():
    from types import SimpleNamespace
    from local_call_assistant.web.server import Handler, ROUTES
    from local_call_assistant.web.service import RequestError

    route, = [r for r in ROUTES if r.pattern.fullmatch("/api/recorder/notice")]
    assert route.local and not route.public and route.method == "POST"
    actions = []
    body = {"job_id": "job", "token": "one", "choice": "keep"}
    service = SimpleNamespace(answer_notice=lambda *args: actions.append(args))
    handler = SimpleNamespace(_body=lambda: body, _json=lambda result: None,
                              server=SimpleNamespace(service=service))
    Handler.post_notice(handler)
    body["other"] = "unused"
    with pytest.raises(RequestError):
        Handler.post_notice(handler)
    assert actions == [("job", "one", "keep")]


def test_windows_walks_both_flows_and_releases_interfaces_on_failure(monkeypatch):
    """Stand in for COM at the vtable boundary. Two devices in each direction."""
    import ctypes
    import runpy
    from types import SimpleNamespace

    def create(*args):
        args[-1]._obj.value = 1
        return 0

    ole = SimpleNamespace(CoInitializeEx=lambda *_: 0, CoUninitialize=lambda: None,
                          CoCreateInstance=create)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: ole, raising=False)
    module = runpy.run_module("local_call_assistant.capture.windows_sessions")
    active = {1: ("enumerator", 0)}
    visited = []
    broken = False

    def method(pointer, slot, *args):
        kind, index = active[pointer.value]
        if slot == 2:
            del active[pointer.value]
            return 0
        if slot == 15:
            assert kind == "owner"
            return 1
        destination = args[-1]._obj
        if kind == "devices" and slot == 3:
            destination.value = 2
        elif kind in ("sessions", "control") and slot == 3:
            destination.value = 1
        elif kind == "owner" and slot == 14:
            if broken:
                raise OSError
            destination.value = 100 + index
        else:
            target = {("enumerator", 3): "devices", ("devices", 4): "device", ("device", 3): "manager",
                      ("manager", 5): "sessions", ("sessions", 4): "control", ("control", 0): "owner"}
            if kind == "enumerator":
                index = args[0]
                assert args[1] == 1
            if kind == "devices":
                visited.append((index, args[0]))
                index = 2 * index + args[0]
            destination.value = max(active) + 1
            active[destination.value] = target[kind, slot], index
        return 0

    snapshot = module["snapshot"]
    monkeypatch.setitem(snapshot.__globals__, "_call", method)
    monkeypatch.setitem(snapshot.__globals__, "_processes", dict)
    assert snapshot() == ({}, {102, 103}, {100, 101}, (2, 2))
    assert sorted(visited) == [(0, 0), (0, 1), (1, 0), (1, 1)]
    assert not active
    active[1] = ("enumerator", 0)
    broken = True
    with pytest.raises(OSError):
        snapshot()
    assert not active
