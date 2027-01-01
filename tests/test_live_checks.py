"""No credential, network, real program or recording needed for the pre-call checks."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant import settings
from local_call_assistant.config import ClaudeConfig, config_path, load_config
from local_call_assistant.desktop import download
from local_call_assistant.integrations import claude_cli as cli
from local_call_assistant.live_help import cards, checks
from local_call_assistant.privacy import names
from local_call_assistant.web.controls import Busy, Controls, ROUTE_SPECS, post_check, post_download
from local_call_assistant.web.service import RequestError


@pytest.fixture
def controls(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    monkeypatch.setenv("PATH", os.pathsep.join(str(tmp_path / d) for d in ("first", "second")))
    for place in ("first", "second"):
        path = tmp_path / place / ("claude.exe" if os.name == "nt" else "claude")
        path.parent.mkdir()
        path.touch()
        path.chmod(0o755)
    worker = SimpleNamespace(add=lambda job: None, busy_with=lambda: (None, []))
    service = SimpleNamespace(config=load_config(tmp_path), worker=worker, calls=None,
                              start_recording=lambda: None, recorder_status=lambda: {"state": "idle"})
    made = Controls(SimpleNamespace(), service, None)
    monkeypatch.setattr(made, "_shut_down", lambda: None)
    return made


def test_only_current_number_can_pick_an_installation(controls, tmp_path, monkeypatch):
    shown = controls.settings()["claude"]
    assert str(tmp_path) not in json.dumps(shown)
    number = shown["choices"][1]["number"]
    for request in ({"program": str(tmp_path)}, {"program": True}, {"program": -1},
                    {"command": ["whoops"]}, {"values": {"command": ["whoops"]}}):
        with pytest.raises(RequestError):
            controls.save_settings({"values": {}, **request})
    monkeypatch.setenv("PATH", os.pathsep.join(reversed(os.get_exec_path())))
    body = {"values": {}, "program": number}
    with pytest.raises(RequestError):
        controls.save_settings(body)
    fresh = controls.settings()["claude"]["choices"]
    with pytest.raises(RequestError):
        controls.save_settings(body)
    assert not config_path(tmp_path).exists()
    controls.save_settings({**body, "program": fresh[1]["number"]})
    config = load_config(tmp_path)
    assert Path(config.claude.command[0]).parent == tmp_path / "first"
    assert cli.build_command(config.claude)[0] == config.claude.command[0]
    assert controls.settings()["needs_restart"]


def test_all_three_files_checked_without_download(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    calls = []

    def cached(repo, name, revision):
        calls.append((repo, name, revision))
        return str(tmp_path / name)

    monkeypatch.setattr(hub, "try_to_load_from_cache", cached)
    monkeypatch.setattr(hub, "hf_hub_download", lambda *a, **k: pytest.fail("download"))
    for name in names.FILES:
        file = tmp_path / name
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(name.encode())
        monkeypatch.setitem(names.FILES, name, hashlib.sha256(name.encode()).hexdigest())
    assert names.model_is_here()
    assert calls == [(names.REPOSITORY, name, names.REVISION) for name in names.FILES]
    for name in names.FILES:
        file = tmp_path / name
        file.write_bytes(b"damaged")
        assert not names.model_is_here()
        file.unlink()
        assert not names.model_is_here()
        file.write_bytes(name.encode())


@pytest.fixture
def finder(monkeypatch):
    seen = []

    def load(*, local_only):
        assert local_only

        def find(lines):
            seen.extend(lines)
            return [[(line.index("Okonkwo"), line.index("Okonkwo") + 7)]
                    if "Okonkwo" in line else [] for line in lines]
        return find
    monkeypatch.setattr(names, "LocalNameFinder", load)
    return seen


def test_local_checks_even_when_off(controls, tmp_path, finder, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("started a program or opened a connection")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    path = tmp_path / "live-help.toml"
    path.write_text(f"""
[[clients]]
id = "orchid"
names = ["Orchid"]
[[sources]]
id = "packs"
client = "orchid"
kind = "folder"
path = '{tmp_path.as_posix()}'
[[sources]]
id = "missing"
kind = "folder"
path = '{tmp_path.as_posix()}/absent'
[[sources]]
id = "tickets"
kind = "tracker"
project = "MOON"
client = "mine"
""")
    answer = controls.check("check")
    assert answer["can_try"]
    lines = answer["lines"]
    assert len(lines) == 9
    for line, part in zip(lines, ["Turn on live text", "speech model is not here", "Claude found",
                                  "passed its self test", "is valid", "1, folder, readable",
                                  "2, folder, cannot", "3, Plane, not asked", "1 of 3"], strict=True):
        assert part in line
    assert "Orchid" not in str(answer) and str(tmp_path) not in str(answer)
    assert not controls.check("notice")["warn"]
    config_path(tmp_path).write_text("[live]\nenabled = true\n[live_help]\nenabled = true")
    controls.service.config = load_config(tmp_path)
    assert controls.check("notice")["warn"]
    monkeypatch.setattr(settings, "model_is_here", lambda name: True)
    monkeypatch.setattr(names, "model_is_here", lambda: True)
    (tmp_path / "absent").mkdir()
    assert not controls.check("notice")["warn"]
    assert "is on" in controls.check("check")["lines"][0]


@pytest.mark.parametrize(("file", "reason"), [(None, "missing"), ("Orchid = [", "syntax"),
                                              ("Orchid = 1", "unknown"), ("[[clients]]", "name")])
def test_local_failures_are_safe(controls, tmp_path, monkeypatch, file, reason):
    if file:
        (tmp_path / "live-help.toml").write_text(file)
    monkeypatch.setenv("PATH", ".")
    monkeypatch.setattr(cli, "_fallbacks", lambda: [])

    def broken(**kwargs):
        raise RuntimeError("Orchid private error")

    monkeypatch.setattr(names, "LocalNameFinder", broken)
    answer = controls.check("check")
    assert not answer["can_try"] and reason in answer["lines"][-1]
    assert "Install Claude Code" in str(answer) and "failed its self test" in str(answer)
    assert "Orchid" not in str(answer) and str(tmp_path) not in str(answer)


def test_trial_sends_only_filtered_invention(controls, tmp_path, finder, monkeypatch):
    pytest.importorskip("numpy")
    (tmp_path / "live-help.toml").write_text('[[clients]]\nid="orchid"\nnames=["Orchid"]')
    sent = []

    def run(command, message, timeout):
        sent.append((command, message))
        return "raw reply"

    monkeypatch.setattr(cli, "run", run)
    result = controls.check("trial")
    assert "works" in str(result) and "raw" not in str(result)
    (command, message), = sent
    assert any("Okonkwo" in line for line in finder)
    assert "Thursday" in message and "Okonkwo" not in message and "Orchid" not in message
    assert str(tmp_path) not in message and cards.CARD_PROMPT in command
    assert command[command.index("--tools") + 1] == ""
    monkeypatch.setattr(cards, "card_message", lambda *args: (checks.SENTENCE, None))
    assert "failed" in controls.check("trial")["message"] and len(sent) == 1


@pytest.mark.parametrize(("failure", "words"), [("not logged in", "signed out"),
                                                ("timeout", "timed out"), ("oops", "could not")])
def test_trial_shows_no_raw_errors(controls, monkeypatch, finder, failure, words):
    pytest.importorskip("numpy")

    class Child:
        returncode = 1
        __enter__ = lambda self: self
        __exit__ = kill = lambda self, *args: None

        def communicate(self, timeout):
            if failure == "timeout":
                raise subprocess.TimeoutExpired("private", 1)
            return "private output", failure + " private"

    monkeypatch.setattr(cli.subprocess, "Popen", lambda *args, **kwargs: Child())
    reply = controls.check("trial")["message"]
    assert words in reply and "private" not in reply


def test_routes_and_busy_guards(controls, monkeypatch):
    routes = [(verb, path, local) for verb, path, _, local in ROUTE_SPECS
              if "check|" in path or "(download|speakers)" in path]
    assert len(routes) == 3 and all(local for _, _, local in routes)
    handler = SimpleNamespace(server=SimpleNamespace(controls=controls), _body=lambda: {"path": "x"})
    with pytest.raises(RequestError):
        post_check(handler, "trial")
    with pytest.raises(RequestError):
        post_download(handler)
    for state in ("recording", "paused", "saving", "setup"):
        controls.service.recorder_status = lambda: {"state": state}
        controls.setup = SimpleNamespace(running=lambda: state == "setup")
        for action in (controls.start_download, lambda: controls.start_download(speakers=True),
                       lambda: controls.check("check"),
                       lambda: controls.check("trial")):
            with pytest.raises(RequestError, match="recording or setup"):
                action()

    def checking(config):
        for action in (controls.start_download, lambda: controls.check("trial")):
            with pytest.raises(RequestError):
                action()
        controls.service.start_recording()  # a call never waits for a check
        return {}

    controls.setup = None
    monkeypatch.setattr(checks, "local", checking)
    controls.check("check")
    assert controls.busy() is None


def _wait(job, condition):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        state = job.state()
        if condition(state):
            return state
        time.sleep(0.01)
    pytest.fail(str(job.state()))


@pytest.mark.parametrize("outcome", ["cancel", "quit", "failed", "success", "self test"])
def test_download(controls, outcome, monkeypatch):
    script = 'import time; print("private", flush=True); print("next", flush=True); '
    if outcome in ("cancel", "quit"):
        script += "time.sleep(15); "
    elif outcome != "failed":
        script += 'print("next"); print("next"); '
    script += "raise SystemExit(" + ("0" if outcome == "success" else "1") + ")"
    job = controls.download
    job.command = [sys.executable, "-c", script]
    state = controls.start_download()
    assert state["running"]
    if outcome in ("cancel", "quit"):
        state = _wait(job, lambda s: s["done"] == 1)
        assert controls.busy() == "download" and "private" not in str(state)
        assert job.cancel(state["run"] + 1)["running"]
        for action in (controls.start_download, lambda: controls.check("trial")):
            with pytest.raises(RequestError):
                action()
        controls.service.start_recording()  # nor for a download
        with pytest.raises(Busy):
            controls.quit(False)
        child = job._child
        if outcome == "cancel":
            job.cancel(state["run"])
        else:
            controls.quit(True)
        assert child.poll() is not None and "cancelled" in job.state()["message"]
    else:
        state = _wait(job, lambda s: not s["running"])
        assert "private" not in str(state)
        assert ("passed" if outcome == "success" else "failed") in state["message"]
        assert ("self test" in state["message"]) == (outcome != "failed")
    assert controls.busy() is None


def test_disk_space_and_parent_exit(controls, monkeypatch):
    monkeypatch.setattr(download.shutil, "disk_usage", lambda path: SimpleNamespace(free=12))
    assert "Make room" in controls.start_download()["message"]
    script = ("from local_call_assistant.desktop.download import _watch_parent; "
              "import threading,time; threading.Thread(target=_watch_parent).start(); time.sleep(20)")
    with subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE) as child:
        child.stdin.close()
        assert child.wait(timeout=5) == 1


def test_isolation_for_summary_ask_and_web(controls):
    config = ClaudeConfig()
    for command, tool in [(cli.build_command(config), ""),
                          (cli.isolated_command(config, cards.CARD_PROMPT, "sonnet"), ""),
                          (cli.isolated_command(config, cards.WEB_PROMPT, "sonnet", "WebSearch"), "WebSearch")]:
        expected = ["-p", "--output-format", "json", "--tools", tool, "--strict-mcp-config",
                    "--setting-sources", "", "--no-session-persistence", "--disable-slash-commands"]
        if tool:
            expected += ["--allowedTools", tool]
        assert command[1:command.index("--system-prompt")] == expected


@pytest.mark.parametrize(("verb", "action"), [
    ("POST", "check"), ("POST", "trial"), ("POST", "notice"),
    ("POST", "download"), ("GET", "download"),
])
def test_pre_call_routes_refuse_a_signed_in_second_device(verb, action):
    from email.message import Message
    from local_call_assistant.web.server import Handler, addresses

    remote = addresses(1234, "https://phone.example")[-1]
    handler = object.__new__(Handler)
    handler.server = SimpleNamespace(addresses={remote.host: remote},
                                     gate=SimpleNamespace(is_session=lambda _: True))
    handler.headers = Message()
    handler.headers["Host"] = remote.host
    handler.headers["Origin"] = remote.origin
    handler.path = "/api/app/settings/" + action
    with pytest.raises(RequestError, match="computer itself") as error:
        handler._checked(verb)
    assert error.value.status == 403


def test_download_child_checks_every_file_and_runs_the_offline_self_test(monkeypatch, capsys):
    pytest.importorskip("tqdm")
    steps = []

    def fetch(name, checksum, *, local_only=False, force=False, progress=None):
        assert checksum == names.FILES[name]
        if local_only:
            raise names.MissingModel()
        assert force and progress
        steps.append(name)

    monkeypatch.setattr(names, "_fetch", fetch)
    monkeypatch.setattr(names, "LocalNameFinder", lambda *, local_only: steps.append(local_only))
    download._download_names()
    assert steps == [*names.FILES, True]
    assert capsys.readouterr().out.splitlines() == ["next"] * len(names.FILES)


def test_missing_or_damaged_model_blocks_the_trial(controls, monkeypatch):
    pytest.importorskip("numpy")

    def missing(*, local_only):
        assert local_only
        raise names.MissingModel("Orchid")

    monkeypatch.setattr(names, "LocalNameFinder", missing)
    monkeypatch.setattr(cli, "run", lambda *args: pytest.fail("ran Claude"))
    assert not controls.check("check")["can_try"]
    assert controls.check("trial") == {"message": checks.MISSING}


def test_hugging_face_disclosure_is_the_same_in_all_three_places():
    root = Path(__file__).parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    text = next(line for line in readme.splitlines() if line.startswith("| Hugging Face |")).split("|")[2].strip()
    assert "Web and Search everything never download it" in text
    for other in ("docs/privacy-and-consent.md", "src/local_call_assistant/web/static/page.html"):
        assert text in (root / other).read_text(encoding="utf-8")


def test_check_refuses_a_network_list_before_opening_it(controls, monkeypatch, finder):
    from dataclasses import replace

    config = controls.service.config
    controls.service.config = replace(config, live_help=replace(
        config.live_help, rule_file=Path("//example.invalid/share/Orchid.toml")))
    monkeypatch.setattr(checks.rule, "load_rule", lambda *a: pytest.fail("opened a network file"))
    answer = controls.check("check")
    assert "local copy" in str(answer) and "Orchid" not in str(answer)


def test_a_cloud_folder_is_named_as_one_and_does_not_count_as_broken(controls, tmp_path, monkeypatch, finder):
    (tmp_path / "live-help.toml").write_text(
        f"[[sources]]\nid = \"wiki\"\nclient = \"mine\"\nkind = \"folder\"\npath = '{(tmp_path / 'cloud').as_posix()}'\n")
    near = checks._local
    monkeypatch.setattr(checks, "_local", lambda path: path.name != "cloud" and near(path))
    monkeypatch.setattr(checks.reader, "_open_root", lambda source: pytest.fail("contacted the cloud"))
    lines, ready = checks._sources(controls.service.config)
    assert ready and any("Source 1, folder in cloud storage" in line for line in lines)


def test_a_link_is_never_followed_by_the_check(controls, tmp_path, monkeypatch, finder):
    (tmp_path / "far").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "far", target_is_directory=True)
    (tmp_path / "live-help.toml").write_text(
        f"[[sources]]\nid = \"wiki\"\nclient = \"mine\"\nkind = \"folder\"\npath = '{(tmp_path / 'link' / 'notes').as_posix()}'\n")
    monkeypatch.setattr(checks.reader, "_open_root", lambda source: pytest.fail("looked behind a link"))
    seen = []
    look = Path.lstat
    monkeypatch.setattr(Path, "lstat", lambda path: seen.append(path.name) or look(path))
    lines, ready = checks._sources(controls.service.config)
    assert not ready and any("Source 1, folder, cannot read it" in line for line in lines)
    assert "link" in seen and "notes" not in seen


@pytest.fixture
def slow_disk(monkeypatch):
    """The look at the disk before a download, held up until told."""
    entered, go = threading.Event(), threading.Event()
    look = download.shutil.disk_usage

    def slow(path):
        entered.set()
        go.wait(5)
        return look(path)

    monkeypatch.setattr(download.shutil, "disk_usage", slow)
    return entered, go


def test_a_slow_start_of_a_download_holds_up_neither_quit_nor_a_recording(controls, slow_disk):
    entered, go = slow_disk
    recorded, refused = threading.Event(), threading.Event()
    controls.download.command = [sys.executable, "-c", "import time; time.sleep(15)"]
    threading.Thread(target=controls.start_download, daemon=True).start()
    assert entered.wait(2)

    def leave():
        with pytest.raises(Busy):
            controls.quit(False)
        refused.set()

    threading.Thread(target=leave, daemon=True).start()
    assert refused.wait(1)
    threading.Thread(target=lambda: (controls.service.start_recording(), recorded.set()), daemon=True).start()
    assert recorded.wait(1)
    with pytest.raises(RequestError):
        controls.start_download()  # still one at a time
    go.set()
    _wait(controls.download, lambda s: controls.download._child is not None)
    controls.download.cancel()


@pytest.mark.parametrize("how", ["cancel", "quit"])
def test_a_download_stopped_while_it_starts_never_runs(controls, slow_disk, how):
    entered, go = slow_disk
    controls.download.command = [sys.executable, "-c", "import time; time.sleep(15)"]
    threading.Thread(target=controls.start_download, daemon=True).start()
    assert entered.wait(2)
    if how == "quit":
        controls.quit(True)
    else:
        controls.download.cancel(controls.download.state()["run"])
    go.set()
    state = _wait(controls.download, lambda s: not s["running"])
    assert controls.download._child is None and "cancelled" in state["message"]


def test_an_unexpected_problem_at_the_start_does_not_block_the_next_download(controls, monkeypatch):
    def broken(path):
        raise ValueError("private")

    monkeypatch.setattr(download.shutil, "disk_usage", broken)
    state = controls.start_download()
    assert not state["running"] and "private" not in state["message"]
    assert controls.download.reserve()


def test_checks_and_trial_skip_unused_model(controls, tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    config_path(tmp_path).write_text("[privacy]\nremove_names=false\nweb_remove_names=false\n"
                                    "[live]\nenabled=true\n[live_help]\nenabled=true")
    controls.service.config = load_config(tmp_path)
    path = tmp_path / "live-help.toml"
    path.write_text('[[clients]]\nid="orchid"\nnames=["Orchid"]')
    monkeypatch.setattr(settings, "model_is_here", lambda model: True)
    monkeypatch.setattr(names, "model_is_here", lambda: pytest.fail("checked model"))
    monkeypatch.setattr(names, "LocalNameFinder", lambda **kw: pytest.fail("loaded model"))
    sent = []
    monkeypatch.setattr(cli, "run", lambda command, message, timeout: sent.append(message))
    assert not controls.check("notice")["warn"]
    assert controls.check("check")["can_try"]
    assert "works" in controls.check("trial")["message"] and "Okonkwo" in sent[0]
    path.write_text(path.read_text() + "\nremove_names=true")
    monkeypatch.setattr(names, "model_is_here", lambda: False)
    monkeypatch.setattr(names, "LocalNameFinder", lambda **kw: (_ for _ in ()).throw(names.MissingModel()))
    assert controls.check("notice")["warn"]
    checked = controls.check("check")
    assert "client 1" in str(checked) and "Orchid" not in str(checked)
    assert checked["can_try"] and "works" in controls.check("trial")["message"]
