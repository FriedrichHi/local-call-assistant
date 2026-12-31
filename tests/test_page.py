"""The local page: who may use it, uploads, consent, and stopping work."""

import http.client
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote

import pytest
from conftest import FakeTranscriber

from local_call_assistant.capture import Device
from local_call_assistant.cli import build_pipeline, main
from local_call_assistant.config import ClaudeConfig, Config, TranscriptionConfig, load_config
from local_call_assistant.consent import ConsentState, confirmed_now
from local_call_assistant.models import Manifest, StageStatus
from local_call_assistant.storage.consent_store import expect_revision
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.web import auth
from local_call_assistant.web import server as server_module
from local_call_assistant.web import service as service_module
from local_call_assistant.web.auth import Gate, KeyFileError, SignInLocked
from local_call_assistant.web.server import PageServer, ROUTES
from local_call_assistant.web.service import Service, clean_name
from local_call_assistant.web.worker import Worker

PUBLIC = "https://calls.example.ts.net"
AUDIO = b"not really audio " * 1000
NO_JOB = "0" * 32

# Stands in for "lca process": runs the pipeline with a fake transcriber. With a
# file named "slow" in the runtime folder it starts a child and hangs instead.
FAKE_PROCESS = """
import subprocess, sys, time
from pathlib import Path
root, job = Path(sys.argv[1]), sys.argv[2]
from conftest import FakeTranscriber
from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config, TranscriptionConfig
from local_call_assistant.transcription import transcription_handler
class Transcriber(FakeTranscriber):
    def transcribe(self, path):
        if (root / "slow").exists():
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            (root / "pids").write_text(f"{child.pid}")
            time.sleep(60)
        return super().transcribe(path)
config = Config(runtime_root=root)
pipeline = build_pipeline(config)
pipeline.handlers["transcription"] = transcription_handler(TranscriptionConfig(enabled=True), Transcriber())
if (root / "claude").exists():  # its text is a mode of fake_claude.py
    import os
    from conftest import knows
    from local_call_assistant.config import ClaudeConfig
    from local_call_assistant.integrations import claude_cli
    os.environ.update(FAKE_CLAUDE_MODE=(root / "claude").read_text(), FAKE_CLAUDE_RECORD=str(root / "record"))
    claude_cli.ENV_ALLOWLIST |= {"FAKE_CLAUDE_MODE", "FAKE_CLAUDE_RECORD"}
    command = (sys.executable, str(Path(sys.modules["conftest"].__file__).with_name("fake_claude.py")))
    pipeline.handlers["analysis"] = claude_cli.claude_handler(ClaudeConfig(enabled=True, command=command), knows("invoice"))
pipeline.process(job)
"""


@dataclass
class Page:
    server: PageServer
    service: Service
    root: Path
    cookie: str = ""

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def call(self, method: str, path: str, body: object = None, *, host: str | None = None,
             origin: str | None = "same", cookie: str | None = None,
             headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        host = host or f"127.0.0.1:{self.port}"
        sent = {"Host": host, **(headers or {})}
        if method != "GET" and origin is not None:
            sent["Origin"] = f"http://{host}" if origin == "same" else origin
        if (self.cookie if cookie is None else cookie):
            sent["Cookie"] = self.cookie if cookie is None else cookie
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            connection.request(method, path, data if method != "GET" else None, sent)
            answer = connection.getresponse()
            content = answer.read()
            return answer.status, {k.lower(): v for k, v in answer.getheaders()}, content
        finally:
            connection.close()

    def json(self, method: str, path: str, body: object = None, expect: int = 200, **options):
        status, _, content = self.call(method, path, body, **options)
        assert status == expect, content
        return json.loads(content)

    def upload(self, data: bytes = AUDIO, name: str = "call.m4a", consent: str = "everyone-agreed",
               expect: int = 200, **headers: str):
        return self.json("POST", "/api/import", data, expect=expect, headers={
            "X-Destinations": self.service.overview_destinations(),
            "X-File-Name": quote(name), "X-Consent": consent, **headers})

    def wait_for(self, job_id: str, condition, seconds: float = 20):
        deadline = time.monotonic() + seconds
        while not condition(job := self.json("GET", f"/api/jobs/{job_id}")):
            assert time.monotonic() < deadline, job
            time.sleep(0.05)
        return job


@pytest.fixture
def page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Page]:
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        [str(Path(__file__).parent), *(p for p in sys.path if p)]))
    root = tmp_path / "runtime"
    config = Config(runtime_root=root, transcription=TranscriptionConfig(enabled=True))
    worker = Worker(root, lambda root, job: [sys.executable, "-c", FAKE_PROCESS, str(root), job])
    service = Service(config, build_pipeline(config), worker)
    gate = Gate(auth.load_or_create_key(root))
    with PageServer(0, service, gate, PUBLIC) as server:
        service.prepare()
        worker.start()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        page = Page(server, service, root)
        _, headers, _ = page.call("POST", "/api/sign-in", {"key": auth.load_or_create_key(root)})
        page.cookie = headers["set-cookie"].split(";")[0]
        try:
            yield page
        finally:
            server.shutdown()
            worker.close()


# ----- who may use it ---------------------------------------------------------

def _example(route) -> str:
    return (route.pattern.pattern.replace("([0-9a-f]{32})", NO_JOB)
            .replace("(", "").replace(")", "").replace("\\", ""))


def test_the_route_table_is_what_the_tests_below_walk_through() -> None:
    assert len(ROUTES) == 40
    assert {_example(r) for r in ROUTES if r.public} == {
        "/sign-in", "/api/sign-in", "/static/sign-in.js", "/static/page.css", "/static/icon.svg"}


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: f"{r.method} {r.pattern.pattern}")
def test_every_route_checks_host_origin_and_session(page: Page, route) -> None:
    path = _example(route)
    for host in ("evil.example", f"evil.example:{page.port}", "127.0.0.1", "127.0.0.1:1",
                 f"127.0.0.1:{page.port}.evil.example"):
        assert page.call(route.method, path, host=host)[0] == 421, host
    if route.method == "POST":
        for origin in (None, "null", "http://evil.example", "http://127.0.0.1:1",
                       f"https://127.0.0.1:{page.port}", f"http://localhost:{page.port}", PUBLIC):
            assert page.call("POST", path, origin=origin)[0] == 403, origin
    if not route.public:
        key = auth.load_or_create_key(page.root)
        for cookie in ("", "x=y", "lca_session=", f"lca_session={key}", page.cookie[:-1] + "!",
                       page.cookie.replace("lca_session", "__Host-lca_session")):
            status, headers, _ = page.call(route.method, path, cookie=cookie)
            if path == "/":
                assert (status, headers["location"]) == (303, "/sign-in")
            else:
                assert status == 401, cookie


def test_the_microphone_cannot_be_controlled_from_another_device(page: Page) -> None:
    host = PUBLIC.removeprefix("https://")
    _, headers, _ = page.call("POST", "/api/sign-in", {"key": auth.load_or_create_key(page.root)},
                              cookie="", host=host, origin=PUBLIC)
    cookie = headers["set-cookie"].split(";")[0]
    recorder_routes = [r for r in ROUTES if "/api/recorder" in r.pattern.pattern]
    assert len(recorder_routes) == 11
    for route in recorder_routes:
        assert page.call(route.method, _example(route), host=host, origin=PUBLIC,
                         cookie=cookie)[0] == 403
def test_live_help_answers_only_on_the_computer_itself(page: Page) -> None:
    host = PUBLIC.removeprefix("https://")
    _, headers, _ = page.call("POST", "/api/sign-in", {"key": auth.load_or_create_key(page.root)},
                              cookie="", host=host, origin=PUBLIC)
    cookie = headers["set-cookie"].split(";")[0]
    routes = [r for r in ROUTES if "/api/live-help" in r.pattern.pattern]
    assert len(routes) == 12 and all(r.local for r in routes)
    for route in routes:
        assert page.call(route.method, _example(route), host=host, origin=PUBLIC,
                         cookie=cookie)[0] == 403
        status, _, body = page.call(route.method, _example(route))
        assert status == 404 and b"live help is switched off" in body


@pytest.mark.parametrize("value", ["?1", "", "?0"])
def test_nothing_is_served_to_the_public_internet(page: Page, value: str) -> None:
    for route in ROUTES:
        for host in (f"127.0.0.1:{page.port}", PUBLIC.removeprefix("https://")):
            status, _, body = page.call(route.method, _example(route), host=host, origin="same",
                                        headers={"tailscale-funnel-request": value})
            assert status == 403 and b"public internet" in body


def test_unknown_paths_do_not_reveal_themselves_without_a_session(page: Page) -> None:
    assert page.call("GET", "/static/../../page-key", cookie="")[0] == 401
    for path in ("/nothing", "/static/server.py", "/static/..%2fauth.py", "/api/jobs/../../page-key",
                 f"/api/jobs/{NO_JOB}", f"/api/jobs/{NO_JOB}/audio"):
        assert page.call("GET", path)[0] == 404, path


def test_every_file_that_the_page_asks_for_is_delivered(page: Page) -> None:
    _, _, body = page.call("GET", "/")
    files = re.findall(r'(?:href|src)="(/static/[^"]+)"', body.decode())
    assert len(files) >= 3
    for path in files:
        status, headers, _ = page.call("GET", path)
        assert status == 200, path
        assert headers["content-type"].startswith("text/css") == path.endswith(".css")


def test_every_answer_has_the_protective_headers(page: Page) -> None:
    for path in ("/", "/sign-in", "/api/jobs", "/nothing", "/static/page.css"):
        _, headers, _ = page.call("GET", path)
        assert headers["cache-control"] == "no-store"
        assert headers["x-content-type-options"] == "nosniff"
        policy = headers["content-security-policy"]
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
        assert "unsafe" not in policy


def test_sign_in_cookie_is_secure_behind_https(page: Page) -> None:
    secret = {"key": auth.load_or_create_key(page.root)}
    _, local, _ = page.call("POST", "/api/sign-in", secret, cookie="")
    _, public, _ = page.call("POST", "/api/sign-in", secret, cookie="", origin=PUBLIC,
                             host=PUBLIC.removeprefix("https://"))
    for cookie in (local["set-cookie"], public["set-cookie"]):
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert "Secure" not in local["set-cookie"]
    assert public["set-cookie"].startswith("__Host-") and "; Secure" in public["set-cookie"]
    host = {"host": PUBLIC.removeprefix("https://"), "origin": PUBLIC}
    assert page.call("GET", "/api/jobs", cookie=public["set-cookie"].split(";")[0], **host)[0] == 200


def test_wrong_keys_lock_sign_in_and_nothing_is_logged(
        page: Page, capfd: pytest.CaptureFixture[str]) -> None:
    key = auth.load_or_create_key(page.root)
    for malformed in (7, None, [key], {"key": key}):
        assert page.call("POST", "/api/sign-in", {"key": malformed})[0] == 400
    for _ in range(auth.MAX_WRONG_KEYS * 2):  # what another website could trigger
        assert page.call("POST", "/api/sign-in", {"code": "junk"})[0] == 403
    wrong_keys = ("", "x", key[:-1], key + "x", "ü")
    assert len(wrong_keys) == auth.MAX_WRONG_KEYS
    for wrong in wrong_keys:
        assert page.call("POST", "/api/sign-in", {"key": wrong})[0] == 403
    assert page.call("POST", "/api/sign-in", {"key": key})[0] == 429
    page.call("GET", f"/?{key}")
    out, err = capfd.readouterr()
    assert key not in out + err


def test_sessions_codes_and_lock_over_time() -> None:
    now = [1_000_000.0]
    gate = Gate("k" * 43, now=lambda: now[0])
    code = gate.new_code()
    session = gate.sign_in_with_code(code)
    assert gate.is_session(session)
    assert gate.sign_in_with_code(code) is None  # works once
    assert gate.sign_in(gate.new_code()) is None  # and is not a key
    late = gate.new_code()
    now[0] += auth.CODE_SECONDS
    assert gate.sign_in_with_code(late) is None  # and only for a minute
    assert Gate("k" * 43, now=lambda: now[0]).is_session(session)  # survives a restart
    assert not Gate("n" * 43, now=lambda: now[0]).is_session(session)  # but not a new key
    for _ in range(auth.MAX_WRONG_KEYS - 1):
        assert gate.sign_in("wrong") is None
    with pytest.raises(SignInLocked):
        gate.sign_in("k" * 43)
    now[0] += auth.LOCKED_SECONDS
    assert gate.sign_in("k" * 43)
    now[0] += auth.SESSION_SECONDS
    assert not gate.is_session(session)
    assert not gate.is_session(None) and not gate.is_session("1.2.3")


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_key_file_is_private_and_a_readable_one_is_refused(tmp_path: Path) -> None:
    key = auth.load_or_create_key(tmp_path)
    path = tmp_path / auth.KEY_FILE_NAME
    assert path.stat().st_mode & 0o777 == 0o600
    assert auth.load_or_create_key(tmp_path) == key
    auth.replace_key(tmp_path)
    assert auth.load_or_create_key(tmp_path) != key
    path.chmod(0o644)
    with pytest.raises(KeyFileError):
        auth.load_or_create_key(tmp_path)
    path.chmod(0o600)
    path.write_text("short\n")
    with pytest.raises(KeyFileError):
        auth.load_or_create_key(tmp_path)


def test_a_refused_body_is_never_read_as_a_second_request(page: Page) -> None:
    smuggled = (f"POST /api/jobs/{NO_JOB}/delete HTTP/1.1\r\nHost: 127.0.0.1:{page.port}\r\n\r\n").encode()
    head = (f"POST /api/import HTTP/1.1\r\nHost: evil.example\r\nConnection: keep-alive\r\n"
            f"Content-Length: {len(smuggled)}\r\n\r\n").encode()
    with socket.create_connection(("127.0.0.1", page.port), timeout=10) as raw:
        raw.sendall(head + smuggled)
        raw.settimeout(10)
        answer = b""
        while chunk := raw.recv(4096):
            answer += chunk
    assert answer.count(b"HTTP/1.0 ") == 1 and b" 421 " in answer


# ----- uploads -------------------------------------------------------------------

def _stray_files(page: Page) -> list[str]:
    return [str(p.relative_to(page.root)) for folder in ("incoming", "recordings", "manifests", "consent")
            for p in (page.root / folder).rglob("*") if p.is_file()]


def test_an_upload_with_consent_becomes_a_transcript_by_itself(page: Page) -> None:
    modified = 1_790_000_000_000
    answer = page.upload(name="Gespräch <b>1.m4a", **{"X-Remark": quote("Anna: ja, gern"),
                                                        "X-Modified": str(modified)})
    assert answer["outcome"] == "ingested"
    job = page.wait_for(answer["job_id"], lambda j: j["stages"]["transcription"]["status"] == "done")
    assert [s["text"] for s in job["segments"]] == ["We agreed to ship on Friday.",
                                                    "Anna will send the invoice."]
    assert job["name"] == "Gespräch <b>1.m4a" and job["remark"] == "Anna: ja, gern"
    assert job["consent"] == "everyone-agreed"
    assert job["started_at"].startswith("2026-09-21")  # the file's own time, not the upload's
    assert not list((page.root / "incoming").iterdir())
    status, headers, audio = page.call("GET", f"/api/jobs/{answer['job_id']}/audio")
    assert (status, audio, headers["content-type"]) == (200, AUDIO, "audio/mp4")


def test_an_upload_without_consent_is_held_until_confirmed(page: Page) -> None:
    job_id = page.upload(consent="")["job_id"]
    time.sleep(0.5)
    job = page.json("GET", f"/api/jobs/{job_id}")
    assert (job["confirmed"], job["activity"], job["segments"]) == (False, None, [])
    assert job["stages"]["transcription"]["status"] == "pending"
    for state in ("", "withdrawn", "deleted", "yes"):
        page.json("POST", f"/api/jobs/{job_id}/consent", {"state": state}, expect=400)
    page.json("POST", f"/api/jobs/{job_id}/consent", {"state": "only-me", "destinations": job["destinations"]})
    page.wait_for(job_id, lambda j: j["segments"])


def test_refused_uploads_leave_nothing(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    page.upload(name="virus.exe", expect=415)
    page.upload(name="../../page-key", expect=415)
    page.upload(consent="maybe", expect=400)
    page.upload(data=b"", expect=400)
    monkeypatch.setattr(service_module, "MAX_UPLOAD_BYTES", 10)
    page.upload(expect=413)
    monkeypatch.undo()
    monkeypatch.setattr(service_module, "DISK_RESERVE_BYTES", 1 << 62)
    page.upload(expect=507)
    assert _stray_files(page) == []


def test_an_upload_cut_off_halfway_leaves_nothing(page: Page) -> None:
    head = (f"POST /api/import HTTP/1.1\r\nHost: 127.0.0.1:{page.port}\r\n"
            f"Origin: http://127.0.0.1:{page.port}\r\nCookie: {page.cookie}\r\n"
            f"X-Destinations: {page.service.overview_destinations()}\r\n"
            f"X-File-Name: call.m4a\r\nX-Consent: everyone-agreed\r\n"
            f"Content-Length: 1000000\r\n\r\n").encode()
    with socket.create_connection(("127.0.0.1", page.port), timeout=10) as raw:
        raw.sendall(head + b"x" * 5000)
        deadline = time.monotonic() + 5
        while not list((page.root / "incoming").iterdir()):  # it has really started
            assert time.monotonic() < deadline
            time.sleep(0.01)
    while _stray_files(page):
        assert time.monotonic() < deadline, _stray_files(page)
        time.sleep(0.01)
    assert page.json("GET", "/api/jobs")["jobs"] == []


def test_file_names_are_only_ever_displayed() -> None:
    assert clean_name("C:\\calls\\Anna.m4a") == "Anna.m4a"
    assert clean_name("../../etc/\x00pass\nwd.wav") == "passwd.wav"
    assert len(clean_name("a" * 999)) == service_module.MAX_NAME_CHARS


# ----- withdrawing, deleting, retrying -----------------------------------------------

def _alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in out.stdout
    # Not /proc, which macOS doesn't have. Z: ended, but not collected yet.
    result = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return False  # no matching PID
    result.check_returncode()
    assert result.stdout.strip(), "ps returned no process state"
    return not result.stdout.strip().startswith("Z")


@pytest.mark.parametrize("action", ["withdraw", "delete"])
def test_withdraw_and_delete_stop_running_work_and_its_children(page: Page, action: str) -> None:
    (page.root / "slow").touch()
    job_id = page.upload()["job_id"]
    deadline = time.monotonic() + 20
    while not (page.root / "pids").exists() or not (page.root / "pids").read_text():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    child = int((page.root / "pids").read_text())
    assert _alive(child) and page.json("GET", f"/api/jobs/{job_id}")["activity"] == "working"
    begun = time.monotonic()
    assert page.json("POST", f"/api/jobs/{job_id}/{action}")["finished"] is True
    assert time.monotonic() - begun < 5  # not after the hour the work would have taken
    while _alive(child):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    if action == "delete":
        page.json("GET", f"/api/jobs/{job_id}", expect=404)
        return
    job = page.json("GET", f"/api/jobs/{job_id}")
    assert (job["consent"], job["activity"], job["problem"]) == ("withdrawn", None, None)
    assert job["stages"]["transcription"]["status"] == "pending"
    # The same worker carries on with the next confirmed job.
    (page.root / "slow").unlink()
    page.json("POST", f"/api/jobs/{job_id}/consent", {"state": "everyone-agreed", "destinations": job["destinations"]})
    page.wait_for(job_id, lambda j: j["segments"])


def test_a_job_queued_just_after_its_withdrawal_is_not_processed(page: Page) -> None:
    # A confirmation that raced the withdrawal may still queue the job. The worker
    # then starts "lca process", which reads consent itself before every stage.
    job_id = page.upload(consent="")["job_id"]
    page.json("POST", f"/api/jobs/{job_id}/withdraw")
    page.service.worker.add(job_id)
    time.sleep(0.1)
    job = page.wait_for(job_id, lambda j: not j["activity"])
    assert job["stages"]["transcription"]["status"] == "pending" and not job["problem"]
    assert list((page.root / "transcripts").glob("*")) == []
    command = [sys.executable, "-m", "local_call_assistant", "--home", str(page.root), "process", job_id]
    real = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert "held: consent was withdrawn" in real.stdout


def test_a_worker_that_cannot_work_is_shown(page: Page) -> None:
    crash = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    for command, words in (([sys.executable, "-c", "raise SystemExit(3)"], "ended with code 3"),
                           ([sys.executable, "-c", crash], "ended with code"),
                           (["/no/such/program"], "could not be started")):
        page.service.worker._command = lambda root, job, command=command: command
        job_id = page.upload(data=words.encode() * 9)["job_id"]
        job = page.wait_for(job_id, lambda j: j["problem"])
        assert words in job["problem"] and job["activity"] is None


@pytest.mark.skipif(os.name == "nt", reason="process groups")
def test_what_a_crashed_worker_started_is_ended(page: Page) -> None:
    script = ("import os, subprocess, sys; "
              "p = subprocess.Popen(['sleep', '60']); "
              f"open({str(page.root / 'orphan')!r}, 'w').write(str(p.pid)); os._exit(9)")
    page.service.worker._command = lambda root, job: [sys.executable, "-c", script]
    page.wait_for(page.upload()["job_id"], lambda j: j["problem"])
    deadline = time.monotonic() + 5
    while _alive(int((page.root / "orphan").read_text())):
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_a_withdrawn_transcript_is_not_shown(page: Page) -> None:
    job_id = page.upload()["job_id"]
    page.wait_for(job_id, lambda j: j["segments"] and not j["activity"])
    blocker = JobLock(page.service.spool.lock_path(job_id))
    assert blocker.acquire()  # clean-up cannot run yet
    try:
        page.service.spool.consent.withdraw(job_id)
        assert page.json("GET", f"/api/jobs/{job_id}")["segments"] == []
    finally:
        blocker.release()


def _switch_on_claude(page: Page, mode: str) -> None:
    (page.root / "claude").write_text(mode)
    page.service.config = replace(page.service.config, claude=ClaudeConfig(enabled=True))


def test_the_page_shows_what_was_sent_and_takes_a_summary_back(page: Page) -> None:
    assert page.json("GET", "/api/jobs")["summaries_by"] is None
    _switch_on_claude(page, "ok")
    assert page.json("GET", "/api/jobs")["summaries_by"] == "Claude"
    job_id = page.upload(**{"X-Summary": "yes"})["job_id"]
    job = page.wait_for(job_id, lambda j: j["stages"]["note"]["status"] == "skipped")
    assert job["summary_allowed"] is True and "Ship on Friday." in job["analysis"]
    assert job["sent"] == "We agreed to ship on Friday.\nAnna will send the [Person 1].\n"
    assert json.loads((page.root / "record").read_text())["stdin"].endswith("\n\n" + job["sent"].strip())
    for wrong in ({"allowed": "no"}, {"allowed": None}):
        page.json("POST", f"/api/jobs/{job_id}/summary", wrong, expect=400)
    page.service.spool.consent.set_summary(job_id, False)  # marked, not cleaned up yet
    job = page.json("GET", f"/api/jobs/{job_id}")
    assert (job["analysis"], job["sent"]) == (None, None)
    assert page.json("POST", f"/api/jobs/{job_id}/summary", {"allowed": False})["finished"] is True
    job = page.json("GET", f"/api/jobs/{job_id}")
    assert (job["analysis"], job["sent"], job["summary_allowed"]) == (None, None, False)
    assert job["confirmed"] and job["segments"]
    approval = {"allowed": True, "destinations": job["destinations"]}
    assert page.json("POST", f"/api/jobs/{job_id}/summary", approval)["finished"] is True
    page.wait_for(job_id, lambda j: j["analysis"])


@pytest.mark.parametrize("header", [{}, {"X-Summary": "no"}, {"X-Summary": "true"}])
def test_without_a_yes_an_upload_is_not_summarised(page: Page, header: dict[str, str]) -> None:
    _switch_on_claude(page, "ok")
    job_id = page.upload(**header)["job_id"]
    page.wait_for(job_id, lambda j: j["stages"]["note"]["status"] == "skipped")
    assert not (page.root / "record").exists()


def test_a_confirmation_later_carries_the_answer_about_the_summary(page: Page) -> None:
    _switch_on_claude(page, "ok")
    for number, summary in enumerate((True, False)):
        job_id = page.upload(data=bytes([number]) * 99, consent="", **{"X-Summary": "yes"})["job_id"]
        shown = page.json("GET", f"/api/jobs/{job_id}")["destinations"]
        page.json("POST", f"/api/jobs/{job_id}/summary", {"allowed": True, "destinations": shown}, expect=409)
        page.json("POST", f"/api/jobs/{job_id}/consent", {"state": "only-me", "summary": summary,
                                                         "destinations": shown})
        job = page.wait_for(job_id, lambda j: j["stages"]["note"]["status"] == "skipped")
        assert bool(job["analysis"]) is summary


def test_switching_the_summary_off_stops_the_service_at_once(page: Page) -> None:
    _switch_on_claude(page, "slow")
    job_id = page.upload(**{"X-Summary": "yes"})["job_id"]
    page.wait_for(job_id, lambda j: (page.root / "record").exists())
    begun = time.monotonic()
    assert page.json("POST", f"/api/jobs/{job_id}/summary", {"allowed": False})["finished"] is True
    assert time.monotonic() - begun < 5
    job = page.wait_for(job_id, lambda j: j["stages"]["note"]["status"] == "skipped")  # the rest goes on
    assert job["segments"] and (job["sent"], job["problem"]) == (None, None)
    assert job["stages"]["analysis"]["status"] == "skipped"


def test_summaries_cannot_be_switched_on_without_a_service(page: Page) -> None:
    job_id = page.upload()["job_id"]
    page.json("POST", f"/api/jobs/{job_id}/summary", {"allowed": True}, expect=409)


def test_failed_stage_can_be_retried(page: Page) -> None:
    job_id = page.upload()["job_id"]
    page.wait_for(job_id, lambda j: j["segments"] and not j["activity"])
    page.json("POST", f"/api/jobs/{job_id}/retry", {"stage": "transcription"}, expect=409)
    spool = page.service.spool
    manifest = spool.load(job_id)
    manifest.stages = {}
    manifest.stage("transcription").status = StageStatus.FAILED
    spool.save(manifest)
    page.json("POST", f"/api/jobs/{job_id}/retry", {"stage": "transcription"})
    page.wait_for(job_id, lambda j: j["segments"])


def test_parts_of_the_audio_for_the_player(page: Page) -> None:
    job = page.upload(consent="")["job_id"]
    path = f"/api/jobs/{job}/audio"
    assert page.call("GET", path)[0] == 409
    shown = page.json("GET", f"/api/jobs/{job}")["destinations"]
    page.json("POST", f"/api/jobs/{job}/consent", {"state": "only-me", "destinations": shown})
    size = len(AUDIO)
    for asked, start, end in (("bytes=0-9", 0, 9), ("bytes=100-", 100, size - 1),
                              ("bytes=-5", size - 5, size - 1), (f"bytes=5-{size * 2}", 5, size - 1)):
        status, headers, part = page.call("GET", path, headers={"Range": asked})
        assert (status, part) == (206, AUDIO[start:end + 1])
        assert headers["content-range"] == f"bytes {start}-{end}/{size}"
    for unusual in (f"bytes={size}-", "bytes=9-1", "bytes=-", "bytes=-0", "bytes=-000", "bytes=0-1,3-4", "x"):
        assert page.call("GET", path, headers={"Range": unusual})[::2] == (200, AUDIO)


# ----- recording ------------------------------------------------------------------------

def _read_line(page: Page, connection: socket.socket) -> dict:
    data = b""
    while not data.partition(b"\r\n\r\n")[2].endswith(b"\n"):
        data += connection.recv(4096)
    return json.loads(data.partition(b"\r\n\r\n")[2].splitlines()[-1])


def _follow(page: Page) -> socket.socket:
    connection = socket.create_connection(("127.0.0.1", page.port), timeout=10)
    connection.sendall(f"GET /api/recorder HTTP/1.1\r\nHost: 127.0.0.1:{page.port}\r\n"
                       f"Cookie: {page.cookie}\r\n\r\n".encode())
    return connection


def test_without_a_recorder_the_page_says_why(page: Page) -> None:
    page.service.no_recorder_reason = "Windows only"
    with _follow(page) as stream:
        assert _read_line(page, stream) == {"state": "unavailable", "message": "Windows only"}
    for action in ("start", "pause", "resume", "stop"):
        answer = page.json("POST", f"/api/recorder/{action}",
                           {"state": "only-me", "destinations": page.service.overview_destinations()}, expect=409)
        assert answer["error"] == "Windows only"


class StandInRecorder:
    """Only counts who is watching and what was asked for."""

    def __init__(self) -> None:
        self.watching, self.calls = 0, []

    @contextmanager
    def visible(self) -> Iterator[None]:
        self.watching += 1
        try:
            yield
        finally:
            self.watching -= 1

    def status(self) -> dict:
        return {"state": "idle", "message": ""}

    def answered(self) -> None:
        self.calls.append(("answered",))

    def devices(self) -> dict:
        return {"microphone": [Device("m", "Mic", True)], "computer": []}

    def start(self, consent, chosen, sequence) -> str:
        self.calls.append((str(consent.state), consent.remark, consent.summary, chosen))
        return NO_JOB

    def stop_job(self, job_id: str) -> None:
        self.calls.append(("stop_job", job_id))

    def stop(self) -> None:
        self.calls.append(("stop",))


def test_an_open_page_is_noticed_and_so_is_its_end(page: Page) -> None:
    page.service.recorder = recorder = StandInRecorder()
    with _follow(page) as first, _follow(page) as second:
        assert _read_line(page, first)["state"] == _read_line(page, second)["state"] == "idle"
        assert recorder.watching == 2
    deadline = time.monotonic() + 2  # at once, not at the next status line
    while recorder.watching:
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_many_tabs_leave_connections_free_for_the_buttons(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_module, "IDLE_STATUS_SECONDS", 0.1)
    page.service.recorder = recorder = StandInRecorder()
    tabs = [_follow(page) for _ in range(7)]
    try:
        deadline = time.monotonic() + 5
        while recorder.watching != server_module.MAX_STATUS_STREAMS:
            assert time.monotonic() < deadline, recorder.watching
            time.sleep(0.02)
        tabs[0].settimeout(5)  # the oldest was ended, cleanly, and can connect again
        while tabs[0].recv(4096):
            pass
        assert _read_line(page, tabs[-1])["state"] == "idle"
    finally:
        for tab in tabs:
            tab.close()
    page.json("POST", "/api/recorder/answer")
    assert recorder.calls == [("answered",)]


def test_recording_is_started_with_a_fresh_answer(page: Page) -> None:
    page.service.recorder = recorder = StandInRecorder()
    for state in ("", "withdrawn", "yes"):
        page.json("POST", "/api/recorder/start", {"state": state}, expect=400)
    page.json("POST", "/api/recorder/start", {"microphone": 5}, expect=400)
    page.json("POST", "/api/recorder/start", {"state": "only-me", "summary": "yes"}, expect=400)
    assert recorder.calls == []
    shown = page.json("GET", "/api/jobs")["destinations"]
    page.json("POST", "/api/recorder/start",
              {"destinations": shown, "state": "everyone-agreed", "remark": "Anna", "microphone": "m", "computer": ""})
    page.json("POST", "/api/recorder/start", {"destinations": shown, "state": "only-me", "summary": True})
    assert recorder.calls == [("everyone-agreed", "Anna", False, {"microphone": "m"}),
                              ("only-me", "", True, {})]
    assert page.json("GET", "/api/recorder/devices")["microphone"] == [
        {"id": "m", "name": "Mic", "default": True}]


def test_withdraw_and_delete_also_stop_a_recording(page: Page) -> None:
    page.service.recorder = recorder = StandInRecorder()
    for action in ("withdraw", "delete"):
        job_id = page.upload(data=action.encode() * 99, consent="")["job_id"]
        page.json("POST", f"/api/jobs/{job_id}/{action}")
        assert recorder.calls.pop() == ("stop_job", job_id)


# ----- starting -------------------------------------------------------------------------

def test_starting_clears_cut_off_uploads_and_continues_waiting_work(
        tmp_path: Path, recorded: Manifest, spool) -> None:
    added: list[str] = []

    class Recorder(Worker):
        def add(self, job_id: str) -> None:
            added.append(job_id)

    config = Config(runtime_root=spool.root)
    (spool.root / "incoming").mkdir()
    (spool.root / "incoming" / "old.m4a").write_bytes(b"x")
    service = Service(config, build_pipeline(config), Recorder(spool.root))
    service.prepare()
    assert added == [recorded.job_id] and not list(service.incoming.iterdir())
    added.clear()
    spool.withdraw_consent(recorded.job_id)
    service.prepare()
    assert added == []


def test_jobs_reads_each_manifest_once_per_listing(spool, recorded, monkeypatch) -> None:
    from local_call_assistant.storage import spool as storage

    config = Config(runtime_root=spool.root)
    service = Service(config, build_pipeline(config), Worker(spool.root))
    bad, gone = spool.manifests / "bad.json", spool.manifests / "gone.json"
    bad.write_text("{")
    gone.touch()
    reads = []
    read = storage._read_manifest

    def counted(path: Path) -> Manifest:
        reads.append(path)
        if path == gone:
            path.unlink()
        return read(path)

    monkeypatch.setattr(storage, "_read_manifest", counted)
    for _ in range(2):
        expected = sorted(spool.manifests.glob("*.json"))
        listing = service.jobs()
        assert [j["job_id"] for j in listing["jobs"]] == [recorded.job_id]
        assert listing["damaged"] == ["bad"]
        assert sorted(reads) == expected
        reads.clear()


def test_the_list_can_be_read_while_jobs_are_saved(page: Page) -> None:
    spool = page.service.spool
    job_id = page.upload(consent="")["job_id"]
    manifest, stop = spool.load(job_id), threading.Event()

    def save() -> None:
        while not stop.is_set():
            spool.save(manifest)

    saver = threading.Thread(target=save)
    saver.start()
    try:
        for _ in range(60):
            listing = page.json("GET", "/api/jobs")
            assert [j["job_id"] for j in listing["jobs"]] == [job_id] and not listing["damaged"]
    finally:
        stop.set()
        saver.join()


@pytest.mark.parametrize("section, message", [
    ('port = 80', "port"), ('port = "8377"', "port"), ('port = true', "port"),
    ('public_origin = "http://calls.example"', "https"),
    ('public_origin = "https://calls.example/"', "https"),
    ('public_origin = "https://Calls.example"', "https"),
    ('public_origin = "https://u:p@calls.example"', "https"),
    ('address = "0.0.0.0"', "unknown"),
])
def test_page_settings_are_checked(tmp_path: Path, section: str, message: str) -> None:
    (tmp_path / "config.toml").write_text(f"[page]\n{section}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_config(tmp_path)


def test_serve_command_listens_on_loopback_only_and_once(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (tmp_path / "config.toml").write_text(f"[page]\nport = {port}\n", encoding="utf-8")
    command = [sys.executable, "-u", "-m", "local_call_assistant", "--home", str(tmp_path), "serve", "--no-browser"]
    first = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        assert f"http://127.0.0.1:{port}/" in first.stdout.readline()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", "/sign-in")
        answer = connection.getresponse()
        assert answer.status == 200 and answer.read()
        connection.close()  # leaves the server's side of it waiting for a minute
        if os.name != "nt":
            with pytest.raises(OSError):  # any other address of this machine, even loopback
                socket.create_connection(("127.0.0.2", port), timeout=2)
        second = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert second.returncode == 2 and "already running" in second.stderr
    finally:
        first.kill()
        first.wait(timeout=10)
    # It can be started again at once, although the old connection is still closing.
    again = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        assert f"http://127.0.0.1:{port}/" in again.stdout.readline()
    finally:
        again.kill()
        again.wait(timeout=10)


def test_a_port_in_use_is_explained(tmp_path: Path) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        (tmp_path / "config.toml").write_text(f"[page]\nport = {other.getsockname()[1]}\n")
        done = subprocess.run([sys.executable, "-m", "local_call_assistant", "--home", str(tmp_path),
                               "serve", "--no-browser"], capture_output=True, text=True, timeout=30)
    assert done.returncode == 2 and "used by another program" in done.stderr


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGTERM to handle")
def test_terminating_the_page_stops_its_work_and_leaves_it_resumable(
        tmp_path: Path, recorded: Manifest, spool: RecordingSpool) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # An "ssh" that never answers keeps the work going until it is stopped.
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!/bin/sh\necho $$ > {tmp_path}/pid\nexec sleep 60\n")
    ssh.chmod(0o755)
    (spool.root / "config.toml").write_text(
        f'[page]\nport = {port}\n[transcription]\nenabled = true\n[homeserver]\nenabled = true\n'
        f'host = "somewhere"\nssh_command = "{ssh}"\nremote_command = "/opt/lca"\n')
    # Without a yes for this second computer the recording would be held.
    spool.consent.confirm(recorded.job_id, confirmed_now(ConsentState.ONLY_ME,
                                                         config=load_config(spool.root)),
                          check=expect_revision(spool.consent.get(recorded.job_id)))
    running = subprocess.Popen([sys.executable, "-m", "local_call_assistant", "--home",
                                str(spool.root), "serve", "--no-browser"], stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60  # GitHub's Mac takes more than 20 s to start the page
        while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        running.terminate()
        assert running.wait(timeout=15) == 0
        deadline = time.monotonic() + 20
        while _alive(int((tmp_path / "pid").read_text())):
            assert time.monotonic() < deadline
            time.sleep(0.05)
    finally:
        running.kill()
    pipeline = build_pipeline(Config(runtime_root=spool.root))
    assert pipeline.recover_stages() == [recorded.job_id]
    assert pipeline.has_work(spool.load(recorded.job_id))


def test_page_key_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--home", str(tmp_path), "page-key"]) == 0
    key = capsys.readouterr().out.strip()
    assert key == auth.load_or_create_key(tmp_path)
    assert main(["--home", str(tmp_path), "page-key", "--replace"]) == 0
    assert key not in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="ps is used on Unix")
def test_failed_ps_does_not_count_as_exit(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, "", "ps failed"))
    with pytest.raises(subprocess.CalledProcessError):
        _alive(1)
