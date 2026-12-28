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


@pytest.mark.parametrize("mode", ["auto", "ask"])
def test_playback_only_asks_once_then_yields_to_the_normal_rule(mode):
    end = call(mode)
    assert not observe(end, 11, 190, playing=[1])
    question = observe(end, 191, 191, playing=[1])
    assert question.kind == "playback" and question.deadline is None
    for now in range(192, 1000):
        end.tick(now, Sample(now, frozenset(), frozenset({1})), heard=now)
        assert end.notice is question and not end.due and end.cut is None
    end.keep(999)
    assert not observe(end, 1000, 1300, playing=[1])
    assert not observe(end, 1301, 1320)
    assert observe(end, 1321, 1321).kind == "call"
    observe(end, 1322, 1351)
    assert end.due == (mode == "auto")


@pytest.mark.parametrize("dismiss", [False, True])
def test_open_speakers_without_a_sound_do_not_record_for_hours(dismiss):
    # A browser that keeps its sound path open after the call: ten minutes of silence on
    # both sides end it, also after "Keep recording" on the question before.
    end = call()

    def look(first, last, heard):
        for now in range(first, last + 1):
            end.tick(now, Sample(now, frozenset(), frozenset({1})), heard=heard)
        return end.notice

    assert look(11, 191, 10).kind == "playback"
    if dismiss:
        end.keep(191)
    look(192, 609, 10)
    question = look(610, 610, 10)
    assert question.kind == "quiet" and question.deadline == 730
    assert look(611, 611, 611) is None or end.notice.kind == "playback"  # a sound: go on
    assert end.cut is None and not end.due
    look(612, 1210, 611)
    assert look(1211, 1211, 611).kind == "quiet"
    look(1212, 1331, 611)
    assert end.due


def test_playback_question_dismisses_on_either_change_and_restarts_from_zero():
    end = call()
    observe(end, 11, 21, [1, 2])
    assert not observe(end, 22, 201, playing=[2])
    assert not observe(end, 202, 202, [1], [2])
    assert not observe(end, 203, 382, playing=[2])
    question = observe(end, 383, 383, playing=[2])
    assert question.kind == "playback"
    assert not observe(end, 384, 384, [2])
    assert observe(end, 385, 565, playing=[1]).token != question.token
    assert not observe(end, 566, 566, playing=[3])
    assert end.cut == 571
    assert observe(end, 567, 586, playing=[3]).deadline == 616


def test_playback_requires_complete_continuous_observations():
    end = call()
    observe(end, 11, 190, playing=[1])
    end.tick(191, Sample(191, frozenset(), frozenset(), complete=False), heard=191)
    assert not observe(end, 192, 400, playing=[1])
    assert not observe(call("off"), 11, 400, playing=[1])


def test_recorder_launcher_python_children_and_browser_it_opened():
    tree = {10: (0, "explorer.exe"), 40: (10, "Start.exe"), 41: (40, "pythonw.exe"),
            42: (41, "Pythonw.exe"), 43: (42, "pythonw.exe"), 44: (41, "Mist.exe"),
            45: (44, "Mist.exe"), 46: (41, "Cloud.exe")}
    families = Families(41, int)
    mic, playing, nearby = families.group(tree, {43, 45}, {40, 41, 42, 44})
    assert len(mic) == 1 and mic == playing and not nearby
    assert families.group(tree, {41}, {46})[1] - mic
    tree[47] = (42, "msedgewebview2.exe")
    assert families.group(tree, {41}, {47})[1] - mic
    with pytest.raises(ValueError):
        families.group(tree, {45}, set())


@pytest.mark.parametrize("starter", ["Mist.exe", "Slack.exe", "Post.exe"])
@pytest.mark.parametrize("child", [True, False])
def test_unlisted_audio_neighbour_can_only_ask(starter, child):
    tree = {1: (0, "Us.exe"), 2: (99, starter), 3: (2, starter),
            4: (3, "Zoom.exe"), 5: (4, "Zoom.exe")}
    families = Families(1, int)
    source, other = (2, 5) if child else (5, 2)
    mic, _, _ = families.group(tree, {1, source}, set())
    end = CallEnd("auto", 0)
    observe(end, 0, 10, mic)
    inputs, playing, nearby = families.group(tree, {1}, {other})
    assert not inputs and playing.isdisjoint(mic) and nearby >= mic
    for now in range(11, 100):
        end.tick(now, Sample(now, frozenset(), frozenset(playing), nearby=frozenset(nearby)), heard=now)
        assert end.cut is None and not end.due
    assert end.notice.kind == "call" and end.notice.deadline is None
    assert families.group(tree, {1, other}, set())[2] >= mic


def test_unknown_helper_appearing_at_deadline_cancels_the_cut():
    end = call()
    countdown = observe(end, 11, 60)
    end.tick(61, Sample(61, frozenset(), frozenset({2}), nearby=frozenset({1})), heard=61)
    assert end.notice.deadline is None and end.notice.token != countdown.token
    assert not end.due and end.cut is None


def test_shell_and_webview_groups_belong_to_their_own_hosts():
    from local_call_assistant.capture.session_watch import SHELLS

    assert "sihost.exe" in SHELLS
    tree = {1: (0, "Us.exe"), 2: (0, "sihost.exe"), 3: (2, "WhatsApp.Root.exe"),
            4: (3, "msedgewebview2.exe"), 5: (4, "msedgewebview2.exe"),
            6: (2, "Cloud.exe"), 7: (0, "Zoom.exe"), 8: (7, "msedgewebview2.exe"),
            9: (7, "aomhost64.exe"), 10: (7, "CptHost.exe"), 11: (0, "ms-teams.exe"),
            12: (11, "ms-teams_modulehost.exe"), 13: (6, "CptHost.exe")}
    families = Families(1, int)
    for host, helpers in [(3, {5}), (7, {8, 9, 10}), (11, {12})]:
        mic, playing, _ = families.group(tree, {1, host}, helpers)
        assert len(mic) == 1 and mic == playing
    assert len(families.group(tree, {1, 5, 6, 8, 12, 13}, set())[0]) == 5
    before, _, _ = families.group(tree, {1, 5}, set())
    del tree[3]
    after, playing, _ = families.group(tree, {1, 5}, {8})
    assert before == after and after.isdisjoint(playing)


def test_two_browser_roots_missing_parents_and_launcher_exit():
    tree = {1: (0, "Us.exe"), 2: (99, "Mist.exe"), 3: (98, "MIST.EXE"),
            4: (3, "Mist.exe"), 5: (0, "Start.exe"), 6: (5, "Chat.exe")}
    families = Families(1, int)
    mic, playing, _ = families.group(tree, {1, 2}, {4})
    assert mic & playing
    chat = families.group(tree, {1, 6}, set())[0]
    del tree[5]
    assert families.group(tree, {1}, {6})[1] == chat


def test_reused_parent_number_and_only_looked_at_chains_are_queried():
    tree = {1: (0, "python.exe"), 2: (1, "python.exe"), 3: (0, "Mist.exe"),
            4: (3, "msedgewebview2.exe"), 5: (0, "Unused.exe")}
    born = {1: 20, 2: 10, 3: 40, 4: 30}
    reads = []

    def created(pid):
        reads.append(pid)
        return born[pid]

    families = Families(1, created)
    mic, playing, nearby = families.group(tree, {1, 2, 4}, {3})
    assert len(mic) == 2 and playing.isdisjoint(mic) and not nearby
    assert sorted(reads) == [1, 2, 3, 4]
    born[3] = 15
    joined, host, _ = families.group(tree, {1, 4}, {3})
    assert joined == host and host.isdisjoint(playing)
    born[3] = 50
    born[4] = 45
    child, host, _ = families.group(tree, {1, 4}, {3})
    assert child.isdisjoint(joined | host)
    born[3] = None
    with pytest.raises(ValueError):
        families.group(tree, {1, 4}, set())


@pytest.mark.parametrize("bad", [
    [], {}, None, [1, [], []], [1, [True], [], []], [1, [-1], [], []],
    [1, ["Mist.exe"], [], []], [1, [], [], ["Mist.exe"]], [8, [], [], []], [-2, [], [], []],
])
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
    monkeypatch.setattr(session_watch, "RETRY", ())
    samples = []
    watcher = session_watch.Watcher(samples.append, lambda: True, lambda: False, False)
    watcher.thread.join(4)
    assert watcher.failed and len(samples) == 1 and not samples[0].complete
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
    families = Families(31, int)
    mic, playing, _ = families.group(table, {31, 18}, {17})
    end = CallEnd("auto", 0)
    observe(end, 0, 10, mic, playing)
    del table[17], table[18]
    mic, playing, _ = families.group(table, {31}, set())
    assert not observe(end, 11, 30, mic, playing)
    assert observe(end, 31, 60, mic, playing)
    assert not end.due
    observe(end, 61, 61, mic, playing)
    assert end.due


def test_private_pipe_carries_only_microphone_basenames_and_ends_on_eof():
    import subprocess
    import sys
    from local_call_assistant.capture.side_process import _read, _send

    program = """
import sys, types
from local_call_assistant.capture.session_watch import _serve
tree = {99771:(0,"Mist.exe"), 99772:(99771,"Mist.exe"), 99773:(0,"Mint.exe")}
def snapshot(*, playback):
    return tree, {99772,99773}, {99771}, (1, 1)
checks = types.SimpleNamespace(snapshot=snapshot, created=int, close=lambda: None)
sys.modules["local_call_assistant.capture.windows_sessions"] = types.SimpleNamespace(Snapshots=lambda: checks, product=lambda *args: "")
_serve()
"""
    with subprocess.Popen([sys.executable, "-B", "-c", program], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            _send(process.stdin, b"?", b'{"owner":"99773"}')
            _send(process.stdin, b"P", b"record")
            _, data = _read(process.stdout, (b"S",))
            from local_call_assistant.capture.session_watch import read_sample
            sample = read_sample(data, json.loads(data)[0][0])
            assert len(sample.mic) == 1 and not sample.nearby
            assert sample.mic == sample.playing and list(sample.owners.values()) == ["mist.exe"]
            assert b"mint" not in data and b"99772" not in json.dumps(json.loads(data)[1]).encode()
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
    recording_notice.show(cancel, 34, "call", actions.append)
    assert cancel.wait(2)
    assert calls == [({"deadline": "34", "kind": "call"},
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
    inactive = False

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
        elif kind == "control" and slot == 3 and inactive:
            destination.value = 0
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
    inactive = True
    assert snapshot() == ({}, set(), set(), (2, 2))
    assert not active
    active[1] = ("enumerator", 0)
    inactive = False
    broken = True
    with pytest.raises(OSError):
        snapshot()
    assert not active


def test_separate_instances_cannot_pool_short_mic_bursts_but_either_can_play():
    tree = {1: (0, "Us.exe"), 2: (99, "Mist.exe"), 3: (98, "MIST.EXE")}
    families = Families(1, int)
    one, _, _ = families.group(tree, {1, 2}, set())
    two, _, _ = families.group(tree, {1, 3}, set())
    end = CallEnd("auto", 0)
    observe(end, 0, 6, one)
    observe(end, 7, 13, two)
    assert not observe(end, 14, 64)
    observe(end, 65, 75, two)
    _, playing, _ = families.group(tree, {1}, {2})
    assert not observe(end, 76, 130, playing=playing)


def test_audio_child_exits_but_its_program_still_has_a_playing_parent():
    tree = {1: (0, "Us.exe"), 2: (0, "Mist.exe"), 3: (2, "Zoom.exe"), 4: (3, "Zoom.exe")}
    families = Families(1, int)
    mic, _, _ = families.group(tree, {1, 4}, set())
    del tree[4]
    _, playing, nearby = families.group(tree, {1}, {2})
    assert playing.isdisjoint(mic) and nearby >= mic


def test_creation_query_uses_limited_right_and_closes_even_on_failure(monkeypatch):
    import ctypes
    import runpy
    from types import SimpleNamespace

    closed = []

    def open_process(rights, inherit, pid):
        assert (rights, inherit, pid) == (0x1000, False, 8)
        return 42

    def times(handle, start, *unused):
        assert handle.value == 42
        start._obj.dwHighDateTime = 3
        start._obj.dwLowDateTime = 9
        return True

    kernel = SimpleNamespace(OpenProcess=open_process, GetProcessTimes=times,
                             CloseHandle=lambda handle: closed.append(handle.value))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    created = runpy.run_module("local_call_assistant.capture.windows_sessions")["created"]
    assert created(8) == (3 << 32) + 9
    kernel.GetProcessTimes = lambda *args: False
    with pytest.raises(OSError):
        created(8)
    assert closed == [42, 42]
    kernel.OpenProcess = lambda *args: None
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    with pytest.raises(PermissionError):
        created(8)
    assert closed == [42, 42]


@pytest.fixture
def windows_checks(monkeypatch):
    import ctypes
    import runpy
    from unittest.mock import Mock

    ole = Mock()
    ole.CoInitializeEx.return_value = 0

    def create(*args):
        args[-1]._obj.value = 1
        return 0

    ole.CoCreateInstance.side_effect = create
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: ole, raising=False)
    module = runpy.run_module("local_call_assistant.capture.windows_sessions")
    return module["snapshot"].__globals__, ole


def test_empty_microphone_needs_no_process_access(windows_checks):
    from unittest.mock import Mock

    module, _ = windows_checks
    snapshot = module["snapshot"]
    forbidden = Mock(side_effect=AssertionError("opened a process"))
    module.update(_active=lambda *_: (set(), 1), _processes=forbidden, _call=Mock())
    families = Families(1, forbidden)
    for recording in (False, True):
        tree, mic, playing, counts = snapshot(playback=recording)
        if recording:
            with pytest.raises(ValueError):
                families.group(tree, mic, playing)
        else:
            assert families.group(tree, mic, playing, recording=False) == (set(), set(), set())
    forbidden.assert_not_called()


def test_changed_birth_invalidates_cached_process_name(windows_checks):
    from unittest.mock import Mock

    module, _ = windows_checks
    module.update(_active=lambda *_: ({1, 2}, 1), _call=Mock(),
                  _processes=lambda: {1: (0, "Pear.exe"), 2: (0, "Mint.exe")},
                  created=Mock(side_effect=[10, 20]))
    checks = module["Snapshots"]()
    try:
        checks.snapshot(playback=True)
        assert checks.created(2) == 10
        checks.snapshot(playback=True)
        with pytest.raises(ValueError):
            checks.created(2)
    finally:
        checks.close()


def test_only_access_denied_can_fall_back_to_the_process_list(windows_checks):
    from unittest.mock import Mock

    module, _ = windows_checks
    module.update(created=Mock(side_effect=[PermissionError(), OSError()]))
    checks = module["Snapshots"]()
    families = Families(1, checks.created)
    tree = {1: (0, "Pear.exe"), 2: (0, "Mint.exe")}
    mic, _, _ = families.group(tree, {2}, set(), recording=False)
    assert [families.programs[n] for n in mic] == ["mint.exe"]
    with pytest.raises(ValueError):
        families.group(tree, {2}, set(), recording=False)


def test_watcher_reuses_only_enumerator_and_bounded_process_list(monkeypatch, windows_checks):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock
    from local_call_assistant.capture import session_watch

    module, ole = windows_checks
    table = {1: (0, "Mint.exe"), 2: (0, "Pear.exe")}
    processes = Mock(return_value=table)
    released = Mock()
    # Two active idle looks, ten identical recording looks, a refresh,
    # a playback change, a hotplug, a failure, a recovery and a missing recorder.
    captures = iter([{2}]*2 + [{1}]*14 + [set()])
    renders = iter([set()]*11 + [{2}]*3)

    def active(pointer, flow):
        if flow == module["CAPTURE"]:
            mic = next(captures)
            if len(replies) == 14:
                raise OSError
            return mic, 1 if len(replies) < 13 else 2
        return next(renders), 1

    module.update(_active=active, _processes=processes, _call=released, created=int)
    monkeypatch.setitem(sys.modules, "local_call_assistant.capture.windows_sessions",
                        SimpleNamespace(Snapshots=module["Snapshots"], product=lambda *_: ""))
    replies = []
    modes = [b"idle"]*2 + [b"record"]*15
    reads = [(b"?", b'{"owner":"1"}')] + [(b"P", mode) for mode in modes]
    monkeypatch.setattr(session_watch, "_read", Mock(side_effect=[*reads, EOFError()]))
    monkeypatch.setattr(session_watch, "_send", lambda pipe, tag, data: replies.append(
        (tag, processes.call_count, ole.CoCreateInstance.call_count)))
    session_watch._serve()
    assert replies == ([(b"S", 1, 1), (b"S", 2, 1)] + [(b"S", 3, 1)]*10 +
                       [(b"S", 4, 1), (b"?", 5, 1), (b"?", 5, 2), (b"S", 6, 3), (b"?", 6, 3)])
    assert ole.CoInitializeEx.call_count == ole.CoUninitialize.call_count == released.call_count == 3


@pytest.mark.parametrize("recording", [False, True])
def test_unrelated_parent_is_never_opened(recording):
    tree = {1: (0, "Mint.exe"), 2: (3, "Pear.exe"), 3: (0, "Bark.exe")}

    def created(pid):
        assert pid != 3
        return pid

    families = Families(1, created)
    mic, _, _ = families.group(tree, {1, 2}, set(), recording=recording)
    assert [families.programs[n] for n in mic] == ["pear.exe"]


def test_inaccessible_parent_and_session_stay_separate_and_cannot_prove_ownership(monkeypatch):
    from local_call_assistant.capture import session_watch
    monkeypatch.setitem(session_watch.HELPERS, "bud.exe", "pear.exe")
    tree = {1: (0, "Mint.exe"), 2: (1, "Mint.exe"), 3: (0, "Pear.exe"),
            4: (3, "Bud.exe"), 5: (6, "Leaf.exe"), 6: (0, "Leaf.exe")}

    def created(pid):
        if pid in (2, 4, 6):
            raise OSError
        return pid

    families = Families(1, created)
    mic, playing, _ = families.group(tree, {1, 2, 4, 5}, {3, 4})
    assert {families.programs[n] for n in mic} == {"mint.exe", "bud.exe", "leaf.exe"}
    assert {families.programs[n] for n in playing} == {"pear.exe", "bud.exe"}
    with pytest.raises(ValueError):
        families.group(tree, {2, 4, 5}, set())
    with pytest.raises(ValueError):
        Families(2, created).group(tree, {2}, set())
    with pytest.raises(ValueError):
        families.group(tree, {1, 9}, set())
