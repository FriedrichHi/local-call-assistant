"""Offline release and handover tests. No socket, accounts or real key material."""
from __future__ import annotations

import hashlib
import io
import json
import os
import runpy
import shutil
import subprocess
import threading
import time
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from local_call_assistant.desktop import installed, update_files as files, update_manifest as m
from local_call_assistant.desktop import update_transport as net, updates as u
from local_call_assistant.web.controls import Busy, Controls, post_updates
from local_call_assistant.web.service import RequestError

ROOT = Path(__file__).resolve().parents[1]
BODY = b"trial installer"
KEY = b"q" * 32
OFFER = dict(format=1, program=m.APP_ID, version="9.9.9", windows_version="9.9.9.100",
             commit="a" * 40, file=m.filename("9.9.9"), size=len(BODY),
             sha256=hashlib.sha256(BODY).hexdigest(), changes=["<em>Launch</em>"],
             requirements_sha256="b" * 64, gpu_requirements_sha256="c" * 64,
             parts_megabytes=92, gpu_megabytes=553)


def test_known_answers_and_missing_library(monkeypatch):
    runpy.run_path(str(ROOT / "packaging/windows/trial_signature.py"))
    monkeypatch.setattr(m, "_library", Mock(side_effect=OSError))
    assert not m.verify(KEY, b"", bytes(64))


def test_authentication_precedes_parsing(monkeypatch):
    parse = Mock(side_effect=AssertionError)
    monkeypatch.setattr(m, "parse", parse)
    for signature in (bytes(64), bytes(63), bytes(65)):
        with pytest.raises(ValueError):
            m.authenticate(KEY, b"not-json", signature)
    parse.assert_not_called()


@pytest.mark.parametrize("field", sorted(m.FIELDS))
def test_every_field_required_unique_and_typed(field):
    changed = OFFER.copy()
    del changed[field]
    for raw in (json.dumps(changed), json.dumps(OFFER | {field: True}),
                '{"' + field + '":null,' + json.dumps(OFFER)[1:]):
        with pytest.raises(ValueError):
            m.parse(raw.encode())


@pytest.mark.parametrize("change", [
    {"url": "https://example.invalid"}, {"format": 2}, {"program": "different"}, {"version": "9.9.9b1"},
    {"version": "09.9.9"}, {"version": "65536.9.9"}, {"windows_version": "9.9.9.99"},
    {"file": "../" + OFFER["file"]}, {"commit": "g" * 40}, {"commit": "f" * 39},
    {"size": 0}, {"size": 2**31}, {"size": 1.0}, {"sha256": "0" * 63}, {"changes": []},
    {"changes": ["a"] * 4}, {"changes": [" "]}, {"changes": [None]}, {"changes": ["a\nb"]},
    {"changes": ["a\x7f"]}, {"changes": ["a" * 161]}, {"changes": ["a\u202eb"]},
    {"requirements_sha256": "0" * 65}, {"gpu_requirements_sha256": "g" * 64},
    {"parts_megabytes": -5}, {"gpu_megabytes": 100001},
])
def test_bad_values(change):
    with pytest.raises(ValueError):
        m.parse(json.dumps(OFFER | change).encode())


def test_bytes_and_versions():
    assert m.parse(json.dumps(OFFER).encode()) == OFFER
    for raw in (b"[]", b"\xff", json.dumps(OFFER).encode("utf-16"), b"{}{}"):
        with pytest.raises(ValueError):
            m.parse(raw)
    for suffix, last in (("a7", 7), ("b1", 31), ("rc30", 90), ("", 100)):
        assert m.windows("0.2.0" + suffix) == f"0.2.0.{last}"
    assert m.number("0.2.0") > m.number("0.2.0b1", stable=False)
    for bad in ("1.0", "1.0.0a0", "1.0.0rc31", "1.2.3+1"):
        with pytest.raises(ValueError):
            m.windows(bad)


class Response(io.BytesIO):
    def __init__(self, data=b"", redirect=None):
        super().__init__(data)
        self.status = 302 if redirect else 200
        self.headers = Message()
        self.length = None
        if redirect:
            self.headers["Location"] = redirect


def stream(monkeypatch, replies, limit=64, seconds=1):
    constructor = Mock()
    monkeypatch.setattr(net.http.client, "HTTPSConnection", constructor)
    conn = constructor.return_value
    conn.getresponse.side_effect = replies
    return constructor, net.Transport().stream("https://github.com/x", limit,
                                               time.monotonic() + seconds, threading.Event())


@pytest.mark.parametrize("location", ["http://github.com/x", "https://github.com:80/",
                                       "https://github.com.example/", "//other.invalid/",
                                       "https://u:p@github.com/", "https://github.com\\@other/"])
def test_redirect_refused_before_following(monkeypatch, location):
    conn, blocks = stream(monkeypatch, [Response(redirect=location)])
    with pytest.raises(ValueError):
        list(blocks)
    assert conn.call_count == 1


def test_redirects_headers_and_limits(monkeypatch):
    host = "https://release-assets.githubusercontent.com/path?token=trial"
    for count in (5, 6):
        conn, blocks = stream(monkeypatch, [Response(redirect=host) for _ in range(count)]
                              + [Response(b"x" * 64)])
        if count == 5:
            assert b"".join(blocks) == b"x" * 64
            assert conn.call_args.args == ("release-assets.githubusercontent.com", 443)
            ctx = conn.call_args.kwargs["context"]
            assert ctx.verify_mode == net.ssl.CERT_REQUIRED and ctx.check_hostname
            assert conn.return_value.request.call_args.kwargs == {"headers": {"User-Agent": "LocalCallAssistant"}}
        else:
            with pytest.raises(ValueError):
                list(blocks)
        assert conn.call_count == 6
    for limit in (64, 16384, len(BODY)):
        _, blocks = stream(monkeypatch, [Response(b"x" * (limit + 1))], limit)
        with pytest.raises(ValueError):
            list(blocks)
    _, blocks = stream(monkeypatch, [], seconds=-1)
    with pytest.raises(TimeoutError):
        list(blocks)


class Source:
    def __init__(self):
        self.offer = OFFER
        self.calls = []
        self.before = lambda: None

    def stream(self, url, limit, deadline, stop, tags=None):
        self.calls.append((url, limit, deadline))
        if tags is not None:
            tags.add(getattr(self, "tag", "v" + self.offer["version"]))
        self.before()
        if url.endswith(".sig"):
            yield bytes(64)
        elif url.endswith(".json"):
            yield json.dumps(self.offer).encode()
        else:
            yield BODY


REAL_HOLD = files.hold  # the fixture below puts a plain open() in its place


@pytest.fixture
def manager(tmp_path, monkeypatch):
    service = Mock(recorder=None, live_help=None)
    service.config.runtime_root = tmp_path / "data"
    service.config.runtime_root.mkdir()
    service.recorder_status.return_value = {"state": "idle"}
    service.worker.busy_with.return_value = (None, [])
    service._loading, service._card_busy = threading.Lock(), threading.Lock()
    c = Controls(Mock(), service, Mock())
    monkeypatch.setattr(installed, "program_folder", lambda: tmp_path / "program")
    monkeypatch.setattr(m, "verify", lambda *args: True)
    monkeypatch.setattr(files, "hold", lambda path: path.open("rb"))
    monkeypatch.setattr(files, "launch", Mock(side_effect=OSError("private")))
    c.updates = u.Updates(c, key=KEY, transport=Source(), local=tmp_path)
    return c.updates


def finish(manager):
    end = time.monotonic() + 4
    while manager.phase:
        assert time.monotonic() < end
        time.sleep(0.005)


def ready(manager):
    manager.start("check")
    finish(manager)
    manager.start("get", manager.ticket)
    finish(manager)
    assert manager.ready.read_bytes() == BODY
    return manager.ticket


def test_permission_frequency_and_tag(manager):
    a = manager
    a.start("check", automatic=True)
    a.preference(None)
    a.start("check", automatic=True)
    a.preference(False)
    a.start("check", automatic=True)
    assert not a.transport.calls
    ready(a)
    check, sig, get = a.transport.calls
    assert check[2] == sig[2] and check[0].endswith("/latest/download/update.json")
    assert sig[0] == check[0] + ".sig"
    assert get[0].endswith("/download/v9.9.9/" + OFFER["file"])
    a.preference(True)
    a.start("check", automatic=True)
    assert len(a.transport.calls) == 3
    a.save(last=int(time.time()) - u.DAY)
    a.start("check", automatic=True)
    finish(a)
    assert len(a.transport.calls) == 5
    assert u.history(a.store) == a.data


@pytest.mark.parametrize("key", [b"", *m.EXAMPLES])
def test_no_request_for_placeholder(manager, key):
    a = u.Updates(manager.controls, key=key, transport=Source(), local=manager.local)
    a.preference(True)
    for automatic in (True, False):
        with pytest.raises(u.Refused, match="not set up"):
            a.start("check", automatic=automatic)
    assert not a.transport.calls


def test_source_and_corrupt_state_fail_closed(manager, monkeypatch):
    manager.store.write_bytes(b"[]")
    a = u.Updates(manager.controls, key=KEY, local=manager.local)
    assert a.broken and not a.enabled
    monkeypatch.setattr(installed, "program_folder", lambda: None)
    a = u.Updates(manager.controls, key=KEY, transport=Source())
    with pytest.raises(u.Refused):
        a.start("check")
    assert not a.state()["installed"] and not a.transport.calls


def test_replay_equivocation_and_later(manager):
    a = manager
    ticket = ready(a)
    a.start("later", ticket)
    finish(a)
    assert "offer" not in a.state()
    for action in ("get", "cancel", "install", "later"):
        with pytest.raises(u.Refused):
            a.start(action, ticket)
    original = a.data["digest"]
    for change in (dict(changes=["Other"]), dict(version="9.9.8", windows_version="9.9.8.100",
                                                 file=m.filename("9.9.8"))):
        a.transport.offer = OFFER | change
        a.start("check")
        finish(a)
        assert a.data["digest"] == original and a.data["result"] == "failed"
    a.transport.offer = OFFER | dict(version="10.0.0", windows_version="10.0.0.100", file=m.filename("10.0.0"))
    a.start("check")
    finish(a)
    assert a.ticket != ticket and a.ready is None
    for action in ("get", "cancel", "install", "later"):
        with pytest.raises(u.Refused):
            a.start(action, ticket)


def test_parts_and_acknowledgement(manager):
    a = manager
    assert u.parts_size(OFFER, OFFER) == 0
    assert u.parts_size(dict(requirements_sha256="old"), OFFER) == 92
    assert u.parts_size(OFFER | dict(gpu_requirements_sha256="old"), OFFER) == 645
    a.controls.setup = Mock(held=False)
    a.controls.setup.record.return_value = OFFER | dict(requirements_sha256="old")
    a.controls.setup.gpu_here.return_value = False
    assert u.parts_size(a.controls.setup.record(), OFFER, a.controls.setup) == 645
    a.controls.setup.gpu_here.return_value = True
    ticket = ready(a)
    assert a.parts == 92
    with pytest.raises(u.Refused, match="Confirm"):
        a.start("install", ticket)


@pytest.mark.parametrize("phase", ["check", "get", "install", "last"])
def test_recording_always_wins(manager, phase, monkeypatch):
    a, c = manager, manager.controls
    entered, release = threading.Event(), threading.Event()

    def stall():
        entered.set()
        release.wait(5)

    if phase == "get":
        a.start("check")
        finish(a)
    if phase in ("check", "get"):
        a.transport.before = stall
    else:
        ready(a)
        if phase == "install":
            real = files.verify

            def verify(*args):
                stall()
                real(*args)

            monkeypatch.setattr(files, "verify", verify)
        else:
            real = c.admit_update

            def admit(*, final):
                if final:
                    stall()
                real(final=final)

            monkeypatch.setattr(c, "admit_update", admit)
    a.start("install" if phase == "last" else phase, a.ticket)
    assert entered.wait(2)
    if phase == "get":
        assert c.busy() == "update"
        with pytest.raises(Busy):
            c.quit(False)
    c.service.start_recording()
    assert a.stop.is_set()
    release.set()
    finish(a)
    assert "recording" in a.message and not files.launch.called


@pytest.mark.parametrize("reason", ["recording", "paused", "saving", "live text", "upload",
                                     "transcript", "summary", "package", "setup", "speech parts",
                                     "model download", "check", "current work"])
def test_busy(manager, reason, monkeypatch):
    c = manager.controls
    if reason in ("recording", "paused", "saving"):
        c.service.recorder = Mock()
        c.service.recorder.status.return_value = {"state": reason}
        with pytest.raises(u.Refused):
            manager.start("check")
    elif reason == "live text":
        monkeypatch.setattr(threading, "enumerate", lambda: [SimpleNamespace(name="lca-live-transcript")])
    elif reason == "upload":
        c._requests.append("/api/import")
    elif reason in ("transcript", "summary"):
        c.service.worker.busy_with.return_value = ("x", []) if reason == "transcript" else (None, ["x"])
    elif reason == "package":
        c.service.live_help = Mock(_lock=threading.RLock())
        c.service.live_help.state.return_value = {"stage": "review"}
    elif reason in ("setup", "speech parts"):
        c.setup = Mock(held=True)
        c.setup.running.return_value = reason == "setup"
    elif reason == "model download":
        c.download = Mock()
        c.download.state.return_value = {"running": True}
    elif reason == "check":
        c._checking = True
    else:
        c._requests.append("work")
    with pytest.raises(u.Refused, match="recording" if reason in ("paused", "saving") else reason):
        c.admit_update(final=True)
    assert not manager.phase


def test_tampering_low_disk_and_private_errors(manager, monkeypatch):
    a = manager
    ticket = ready(a)
    a.ready.write_bytes(b"x" * len(BODY))
    a.start("install", ticket)
    finish(a)
    assert not files.launch.called
    assert a.ready is None
    a.start("get", ticket)
    finish(a)
    a.start("install", ticket)
    finish(a)
    assert files.launch.called and a.outcome == u.FAILED
    a.transport.before = Mock(side_effect=OSError("https://private.invalid user:pass"))
    a.start("check")
    finish(a)
    answer = json.dumps(a.state())
    assert "private" not in answer and str(a.local) not in answer and "https:" not in answer
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=files.MARGIN))
    with pytest.raises(files.LowSpace):
        files.download(a._directory(), [BODY], OFFER, threading.Event(), [0])


def test_files_and_links(manager, tmp_path):
    a = manager
    here = a._directory()
    keep = here / "personal.exe"
    keep.write_bytes(BODY)
    for data in (BODY[:-1], BODY + b"x", b"z" * len(BODY)):
        with pytest.raises(ValueError):
            files.download(here, [data], OFFER, threading.Event(), [0])
    path = files.download(here, [BODY], OFFER, threading.Event(), [0])
    files.clean(here)
    assert not path.exists() and list(here.iterdir()) == [keep]
    with pytest.raises(OSError):
        files.folder(tmp_path, a.root, tmp_path)
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("cannot make links")
    with pytest.raises(OSError):
        files.folder(a.program, a.root, alias)


@pytest.mark.parametrize("timeout", [True, False])
def test_handover_returns(manager, monkeypatch, timeout):
    a, c = manager, manager.controls
    ticket = ready(a)
    launched = threading.Event()
    release = threading.Event()
    child = Mock()
    child.poll.return_value = None if timeout else 1

    def launch(path):
        launched.set()
        release.wait(3)
        return child

    monkeypatch.setattr(files, "launch", launch)
    assert u.HANDOVER == 180
    monkeypatch.setattr(u, "HANDOVER", 0.4 if timeout else 180)
    a.start("install", ticket)
    assert launched.wait(2) and a.note.exists()
    with pytest.raises(RequestError, match="updated"):
        c.service.start_recording()
    with pytest.raises(RequestError, match="updated"), c.work("/api/import"):
        pass
    if timeout:
        # The system call has not returned, so polling the child cannot help.
        finish(a)
        c.service.start_recording()
        assert a.outcome == u.FAILED
    release.set()
    finish(a)
    assert a.outcome == u.FAILED and c.outcome is None
    c.service.start_recording()


def test_attempt_results(manager, monkeypatch):
    a = manager
    note = dict(time=int(time.time()), digest="d" * 64, to="9.9.9")
    note["from"] = u.VERSION
    a.note.write_text(json.dumps(note))
    assert u.result(a.note) == u.FAILED
    monkeypatch.setattr(u, "VERSION", "9.9.9")
    assert u.result(a.note) == "Updated to 9.9.9."
    monkeypatch.setattr(u, "VERSION", "8.0.0")
    assert u.result(a.note) == u.UNKNOWN
    a.note.write_text("{}")
    assert u.result(a.note) == u.UNKNOWN


@pytest.mark.parametrize("raw", [b"{}", b"[]", b" " * 257, b'{"action":"get","offer":true}',
                                 b'{"action":"check","action":"check"}', b'{"action":"daily","yes":1}',
                                 b'{"action":"check","url":"other"}', b'{"action":"install","offer":1}'])
def test_routes_strict(manager, raw):
    handler = Mock(rfile=io.BytesIO(raw))
    handler.server.controls = manager.controls
    handler._length.return_value = len(raw)
    with pytest.raises(RequestError):
        post_updates(handler)
    assert not manager.transport.calls


def test_cancel_one_download_and_explicit_retry(manager):
    a = manager
    a.start("check")
    finish(a)
    started = threading.Event()

    def downloading():
        started.set()
        a.stop.wait(2)

    a.transport.before = downloading
    a.start("get", a.ticket)
    assert started.wait(2)
    with pytest.raises(u.Refused):
        a.start("get", a.ticket)
    a.start("cancel", a.ticket)
    finish(a)
    assert a.ready is None and "cancelled" in a.message
    a.transport.before = lambda: None
    a.start("get", a.ticket)
    finish(a)
    assert a.ready.read_bytes() == BODY


def test_duplicate_check_is_not_an_upgrade(manager, monkeypatch):
    monkeypatch.setattr(u, "VERSION", "9.9.9")
    manager.start("check")
    finish(manager)
    assert not manager.offer and manager.data["result"] == "current"


@pytest.mark.skipif(os.name == "nt", reason="fake gh uses a POSIX executable")
def test_trusted_signer_and_mutations(tmp_path, monkeypatch):
    import secrets
    import sys

    trusted = tmp_path / "trusted"
    trusted.mkdir()
    script = trusted / "sign_update.py"
    shutil.copyfile(ROOT / "packaging/release/sign_update.py", script)
    key = trusted / "throwaway.pem"
    phrase = secrets.token_hex(20).encode() + b"\n"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-aes-256-cbc", "-pass", "stdin",
                    "-out", key], input=phrase, check=True)
    public = subprocess.check_output(["openssl", "pkey", "-in", key, "-passin", "stdin",
                                      "-pubout", "-outform", "DER"], input=phrase)[-32:]
    (trusted / "update_manifest.py").write_text(Path(m.__file__).read_text().replace(
        f'PUBLIC_KEY = bytes.fromhex("{m.PUBLIC_KEY.hex()}")', f'PUBLIC_KEY = bytes.fromhex("{public.hex()}")'))
    fake_gh = trusted / "gh"
    fake_gh.write_text("""#!/bin/sh
printf '%s\\n' "$@" > arguments
test ! -f refuse
""")
    fake_gh.chmod(0o700)
    repo = tmp_path / "repo"
    repo.mkdir()
    installer = tmp_path / OFFER["file"]
    installer.write_bytes(BODY)
    tag = "refs/tags/v9.9.9"
    commit = "f" * 40
    fake_git = trusted / "git"
    fake_git.write_text(f"""#!/bin/sh
case "$*" in
  *rev-parse*'{tag}^{{commit}}') echo {commit} ;;
  *:pyproject.toml) echo '[project]'; echo 'version = "9.9.9"' ;;
  *show*) cat '{ROOT}/'"${{5#*:}}" ;;
  *diff*) echo summary ;;
  *) exit 1 ;;
esac
""")
    fake_git.chmod(0o700)
    monkeypatch.setenv("PATH", str(trusted) + os.pathsep + os.environ["PATH"])
    command = [sys.executable, "-I", script, "sign", installer, "--key", key, "--repo", repo,
               "--previous", "1" * 40, "--change", "A trial."]
    answers = (commit + "\nsign 9.9.9\n").encode()
    openssl = shutil.which("openssl")
    wrapper = trusted / "openssl"
    # OpenSSL normally reads the controlling terminal. Here only the test
    # subprocess receives an anonymous pipe with a random one-use phrase.
    for refuse in (True, False):
        flag = tmp_path / "refuse"
        if refuse:
            flag.touch()
        else:
            flag.unlink()
        wrapper.write_text(f"""#!/bin/sh
if test "$1" = pkeyutl; then set -- "$@" -passin stdin; fi
exec '{openssl}' "$@"
""")
        wrapper.chmod(0o700)
        with subprocess.Popen(command, cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as child:
            child.stdin.write(answers)
            child.stdin.flush()
            prefix = b""
            if not refuse:
                while not prefix.endswith(b"Type sign 9.9.9 > "):
                    one = child.stdout.read(1)
                    if not one:
                        break
                    prefix += one
            out, err = child.communicate(None if refuse else phrase, timeout=15)
            proc = subprocess.CompletedProcess(command, child.returncode, prefix + out, err)
        assert phrase.strip() not in proc.stdout + proc.stderr
        if refuse:
            assert proc.returncode and not (tmp_path / "update.json").exists()
        else:
            assert proc.returncode == 0, proc.stderr.decode()
    args = (tmp_path / "arguments").read_text().splitlines()
    assert args[:2] == ["attestation", "verify"] and args[2].endswith(OFFER["file"])
    for name, value in (("--repo", m.REPOSITORY), ("--source-ref", tag),
                        ("--source-digest", commit), ("--signer-digest", commit),
                        ("--signer-workflow", m.REPOSITORY + "/.github/workflows/release.yml")):
        assert args[args.index(name) + 1] == value
    raw = (tmp_path / "update.json").read_bytes()
    sig = (tmp_path / "update.json.sig").read_bytes()
    assert m.authenticate(public, raw, sig)["sha256"] == OFFER["sha256"]
    assert m.PREFIX == b"local-call-assistant update v1\0"
    assert not m.verify(public, b"wrong\0" + raw, sig)
    for changed, signature in ((raw + b" ", sig), (raw, bytes([sig[0] ^ 1]) + sig[1:])):
        with pytest.raises(ValueError):
            m.authenticate(public, changed, signature)


def test_release_redirect_tag_must_match(manager):
    manager.transport.tag = "v9.9.8"
    manager.start("check")
    finish(manager)
    assert not manager.offer and manager.data["result"] == "failed"


def test_launch_contract(tmp_path, monkeypatch):
    process = Mock()
    monkeypatch.setattr(subprocess, "Popen", process)
    for n, flag in enumerate(("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_BREAKAWAY_FROM_JOB")):
        monkeypatch.setattr(subprocess, flag, 1 << n, raising=False)
    exe = tmp_path / "test.exe"
    files.launch(exe)
    process.assert_called_once_with(
        [str(exe), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={tmp_path / 'install.log'}"],
        executable=str(exe), cwd=tmp_path, shell=False, close_fds=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=7)
    # A job that lets no child leave: the same call without that flag, and nothing else changed.
    process.reset_mock()
    process.side_effect = [PermissionError, Mock()]
    files.launch(exe)
    first, second = process.call_args_list
    assert first.args == second.args
    assert {**first.kwargs, "creationflags": 3} == second.kwargs
    process.side_effect = OSError
    process.reset_mock()
    with pytest.raises(OSError):
        files.launch(exe)
    assert process.call_count == 1


def test_same_privacy_words_in_all_three_places():
    words = ("GitHub: if you allow the daily look for new versions, or press Check for updates, "
             "the program asks GitHub for the newest version's description. Get the update downloads "
             "the installer from there. GitHub sees your internet address. Nothing from your calls "
             "and no number of yours is sent.")
    for name in ("README.md", "docs/privacy-and-consent.md", "src/local_call_assistant/web/static/page.html"):
        assert (ROOT / name).read_text(encoding="utf-8").count(words) == 1


def test_worker_finishing_after_idle(manager, monkeypatch):
    monkeypatch.setattr(threading, "enumerate", lambda: [SimpleNamespace(name="lca-recorder")])
    with pytest.raises(u.Refused, match="saving"):
        manager.controls.admit_update(final=True)


def test_open_directory_and_file_rules(manager, tmp_path, monkeypatch):
    directory = manager._directory()
    fixed = "a" * 32
    monkeypatch.setattr(files.secrets, "token_hex", lambda _: fixed)
    target = directory / f"lca-{fixed}.part"
    target.write_bytes(b"existing file")
    with pytest.raises(FileExistsError):
        files.download(directory, [BODY], OFFER, threading.Event(), [0])
    assert target.read_bytes() == b"existing file"
    with pytest.raises(OSError):
        files.folder(manager.program, tmp_path, tmp_path)


def test_untrusted_reply_cannot_hold_up_the_check(monkeypatch):
    waiting = threading.Event()
    def slow():
        waiting.wait(1)
        return Response(b"late")

    started = time.monotonic()
    _, blocks = stream(monkeypatch, slow, seconds=0.15)
    try:
        with pytest.raises(TimeoutError):
            list(blocks)
        assert time.monotonic() - started < 0.8
    finally:
        waiting.set()


def test_stale_install_during_a_check(manager):
    a = manager
    ticket = ready(a)
    started, release = threading.Event(), threading.Event()

    def stall():
        started.set()
        release.wait(2)

    a.transport.before = stall
    a.start("check")
    assert started.wait(1)
    try:
        with pytest.raises(u.Refused, match="finish"):
            a.start("install", ticket)
    finally:
        release.set()
    finish(a)


def test_preference_and_replay_survive_restart(manager):
    a = manager
    a.preference(True)
    ready(a)
    b = u.Updates(a.controls, key=KEY, transport=Source(), local=a.local)
    assert b.data["daily"] and b.data["highest"] == "9.9.9"
    b.transport.offer = OFFER | dict(changes=["Other"])
    b.start("check")
    finish(b)
    assert not b.offer and b.data["digest"] == a.data["digest"]


@pytest.mark.skipif(os.name != "nt", reason="Windows handle and Internet zone")
def test_windows_handle_and_zone(manager):
    path = files.download(manager._directory(), [BODY], OFFER, threading.Event(), [0])
    with open(str(path) + ":Zone.Identifier", "rb") as zone:
        assert b"ZoneId=3" in zone.read()
    with REAL_HOLD(path) as locked:
        with pytest.raises(OSError):
            path.write_bytes(b"tamper")
        with pytest.raises(OSError):
            path.unlink()
        assert path.read_bytes() == locked.read() == BODY


def test_local_authenticated_post_only_without_a_listening_socket(manager):
    from local_call_assistant.web.server import Handler, addresses

    c = manager.controls
    local, remote = "127.0.0.1:8080", "outside.example"
    gate = Mock()
    server = SimpleNamespace(controls=c, gate=gate,
                             addresses={a.host: a for a in addresses(8080, "https://" + remote)})

    def send(host=local, origin="http://" + local, session=True, method="POST"):
        handler = object.__new__(Handler)
        handler.server, handler.path = server, "/api/app/updates"
        handler.headers = Message()
        handler.headers["Host"] = host
        handler.headers["Origin"] = origin
        raw = b'{"action":"daily","yes":true}'
        handler.headers["Content-Length"] = str(len(raw))
        handler.rfile = io.BytesIO(raw)
        handler._json = Mock()
        gate.is_session.return_value = session
        handler._serve(method)
        return handler._json.call_args.args

    assert send("unknown.example")[1] == 421
    assert send(origin="https://outside.example")[1] == 403
    assert send(session=False)[1] == 401
    assert send(remote, "https://" + remote)[1] == 403
    assert send(method="GET")[0]["daily"] is False
    assert send()[0]["daily"] is True
    assert not manager.transport.calls


def test_a_check_neither_asks_before_quit_nor_turns_an_installer_away(manager):
    manager.phase = "check"
    assert manager.controls.busy() is None
    for phase in ("get", "install", "updating"):
        manager.phase = phase
        assert manager.controls.busy() == "update"


def test_a_version_without_a_key_does_not_ask_for_permission(manager):
    assert manager.state()["question"]
    manager.enabled = False
    assert not manager.state()["question"]


def test_an_installer_that_gives_up_leaves_no_file_held(manager, monkeypatch):
    manager.start("check")
    until = time.monotonic() + 3
    while manager.phase and time.monotonic() < until:
        time.sleep(0.01)
    manager.start("get", manager.ticket)
    while manager.phase and time.monotonic() < until:
        time.sleep(0.01)
    assert manager.ready
    closed = []
    hold = files.hold

    def held(path):
        stream = hold(path)
        closed.append(stream)
        return stream

    monkeypatch.setattr(files, "hold", held)
    monkeypatch.setattr(files, "launch", lambda path: Mock(poll=lambda: 7))
    manager.start("install", manager.ticket)
    while manager.phase and time.monotonic() < until:
        time.sleep(0.01)
    assert manager.outcome == u.FAILED and not manager._held and closed[0].closed
