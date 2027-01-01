"""The page's HTTP server: loopback only, standard library only.

Every request passes the same checks in the same order, whatever the route:
not from the public internet, Host, then (for changes) Origin, then the session, then size. Responses are
never cached, never framed and may load nothing from elsewhere. One request per
connection: a refused request's unread body can then never be taken for a second
request.

Requests are not logged: their addresses contain job IDs, and file names and
remarks travel in headers.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import select
import shutil
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any
from urllib.parse import unquote, urlsplit

from local_call_assistant.capture import CaptureError
from local_call_assistant.consent import ConsentError
from local_call_assistant.storage.spool import SpoolError
from local_call_assistant.web.controls import ROUTE_SPECS, Controls
from local_call_assistant.web.auth import Gate, SESSION_SECONDS, SignInLocked
from local_call_assistant.web.service import LIVE_HELP_OFF, RequestError, Service, live_help

LOOPBACK = "127.0.0.1"
MAX_JSON_BYTES = 64 * 1024
SOCKET_TIMEOUT_SECONDS = 60.0
DISCARD_SECONDS = 5.0
LOCAL_COOKIE = "lca_session"
# Tailscale sets this on requests from the public internet (Funnel), and removes it
# from all others, so neither side can fake it.
FUNNEL_HEADER = "Tailscale-Funnel-Request"
SECURE_COOKIE = "__Host-lca_session"  # browsers accept this name only over HTTPS
STATUS_SECONDS = 0.5
IDLE_STATUS_SECONDS = 2.0
MAX_STATUS_STREAMS = 4
RANGE = re.compile(r"bytes=(\d{0,18})-(\d{0,18})")
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "media-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
}
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
AUDIO_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4",
               ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg",
               ".flac": "audio/flac", ".webm": "audio/webm", ".aac": "audio/aac",
               ".3gp": "audio/3gpp", ".amr": "audio/amr"}

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Address:
    """One way to reach the page."""
    host: str    # as in the Host header, lower case
    origin: str  # as in the Origin header, lower case

    local: bool  # this computer itself, not a proxy

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https://")


def addresses(port: int, public_origin: str | None) -> list[Address]:
    local = [Address(f"{name}:{port}", f"http://{name}:{port}", local=True)
             for name in (LOOPBACK, "localhost")]
    if public_origin is None:
        return local
    return [*local, Address(urlsplit(public_origin).netloc, public_origin, local=False)]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: re.Pattern[str]
    handler: Callable[..., None]
    public: bool = False  # reachable without a session
    local: bool = False   # only from this computer, never through public_origin


class StatusStreams:
    """Keeps the number of open status connections below a browser's limit.

    A browser opens six connections to one address at most. With six tabs, their
    status connections would leave none for pressing Stop. A new one therefore ends
    the oldest, whose page simply connects again.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: list[object] = []
        self._ended = False

    def count(self) -> int:
        """How many pages on this computer are open right now."""
        with self._lock:
            return len(self._open)

    def end_all(self) -> None:
        """End every open connection, for good: the program closes, or starts again in
        place. One that comes after this ends at once, so none outlives this server."""
        with self._lock:
            self._ended, self._open = True, []

    @contextmanager
    def one(self) -> Iterator[Callable[[], bool]]:
        """Yields a function that tells whether this connection may stay open."""
        me = object()
        with self._lock:
            if not self._ended:
                self._open = [*self._open, me][-MAX_STATUS_STREAMS:]
        try:
            yield lambda: me in self._open
        finally:
            with self._lock:
                self._open = [other for other in self._open if other is not me]


class PageServer(ThreadingHTTPServer):
    daemon_threads = True
    # Without this, Linux refuses a restart for a minute. On Windows the same
    # option would let another program take over the port, so there the opposite
    # is asked for in server_bind.
    allow_reuse_address = os.name != "nt"
    controls: Controls | None = None  # set by whoever starts the page, see web/app.py

    def __init__(self, port: int, service: Service, gate: Gate,
                 public_origin: str | None = None) -> None:
        super().__init__((LOOPBACK, port), Handler)
        self.service = service
        self.gate = gate
        self.streams = StatusStreams()
        self.addresses = {a.host: a for a in addresses(self.server_address[1], public_origin)}

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request: Any, client_address: Any) -> None:
        # The default prints a traceback with request details.
        kind = sys.exc_info()[0]
        logger.warning("a request ended with an unexpected error: %s", kind and kind.__name__)


class Handler(BaseHTTPRequestHandler):
    server: PageServer
    timeout = SOCKET_TIMEOUT_SECONDS
    server_version, sys_version = "lca", ""
    address: Address

    def log_message(self, format: str, *args: Any) -> None:
        return

    # ----- the checks every request passes --------------------------------
    def do_GET(self) -> None:
        self._serve("GET")

    def do_POST(self) -> None:
        self._serve("POST")

    def _serve(self, method: str) -> None:
        try:
            self._checked(method)
        except RequestError as error:
            self._json({"error": str(error)}, error.status)
        except ConsentError as error:
            self._json({"error": str(error)}, 409)
        except KeyError:
            self._json({"error": "there is no such recording"}, 404)
        except (TimeoutError, ConnectionError):
            self.close_connection = True  # nobody is listening any more
        except (CaptureError, SpoolError, ValueError) as error:
            self._json({"error": str(error)}, 409)
        except OSError as error:
            logger.warning("a request failed: %s: %s", type(error).__name__, error.strerror)
            self._json({"error": f"the computer reported a problem: {error.strerror}"}, 500)

    def _checked(self, method: str) -> None:
        if FUNNEL_HEADER in self.headers:
            raise RequestError("this page is not for the public internet", 403)
        address = self.server.addresses.get((self._only("Host") or "").lower())
        if address is None:
            raise RequestError("unknown address", 421)
        self.address = address
        if method != "GET" and (self._only("Origin") or "").lower() != address.origin:
            raise RequestError("this request did not come from the page", 403)
        path = urlsplit(self.path).path
        matches = [(r, m) for r in (*ROUTES, *CONTROL_ROUTES)
                   if r.method == method and (m := r.pattern.fullmatch(path))]
        public = any(route.public for route, _ in matches)
        if not public and not self.server.gate.is_session(self._cookie()):
            if method == "GET" and path == "/":
                self._redirect("/sign-in")
                return
            raise RequestError("sign in first", 401)
        if not matches:
            raise RequestError("there is no such page", 404)
        route, match = matches[0]
        if route.local and not self.address.local:
            # Nobody may switch on this computer's microphone from somewhere else.
            raise RequestError("recording and live help are controlled on the computer itself", 403)
        controls = getattr(self.server, "controls", None)
        if (controls and method == "POST" and path not in (
                "/api/app/updates", "/api/app/quit", "/api/sign-in", "/api/sign-out",
                "/api/recorder/answer",
                "/api/app/settings/notice")):  # the page asks by itself; nobody waits for it
            with controls.work(path):
                route.handler(self, *match.groups())
        else:
            route.handler(self, *match.groups())

    def _only(self, name: str) -> str | None:
        """A header that must appear at most once."""
        values = self.headers.get_all(name, [])
        return values[0].strip() if len(values) == 1 else None

    def _cookie_name(self) -> str:
        return SECURE_COOKIE if self.address.secure else LOCAL_COOKIE

    def _cookie(self) -> str | None:
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(self._cookie_name())
        except CookieError:
            return None
        return morsel.value if morsel else None

    def _session_id(self) -> str:
        # Keep a binding to the validated session without retaining its cookie.
        cookie = self._cookie()
        return hashlib.sha256(cookie.encode()).hexdigest() if cookie else ""

    # ----- routes: signing in and the files of the page ---------------------
    def get_sign_in(self) -> None:
        self._static("sign-in.html")

    def get_page(self) -> None:
        self._static("page.html")

    def get_static(self, name: str) -> None:
        self._static(name)

    def post_sign_in(self) -> None:
        body, gate = self._body(), self.server.gate
        try:
            session = (gate.sign_in_with_code(_text(body, "code")) if "code" in body
                       else gate.sign_in(_text(body, "key")))
        except SignInLocked:
            raise RequestError("too many wrong keys; wait a minute", 429) from None
        if session is None:
            raise RequestError("that is not the page key", 403)
        self._json({}, cookie=self._cookie_header(session, SESSION_SECONDS))

    def post_sign_out(self) -> None:
        self._json({}, cookie=self._cookie_header("", 0))

    def _cookie_header(self, value: str, max_age: int) -> str:
        secure = "; Secure" if self.address.secure else ""
        return (f"{self._cookie_name()}={value}; Path=/; Max-Age={max_age}; "
                f"HttpOnly; SameSite=Strict{secure}")

    # ----- routes: recordings ------------------------------------------------
    def get_jobs(self) -> None:
        self._json(self.server.service.jobs())

    def get_job(self, job_id: str) -> None:
        self._json(self.server.service.job(job_id))

    def get_audio(self, job_id: str) -> None:
        path = self.server.service.audio(job_id)
        with path.open("rb") as audio:
            size = path.stat().st_size
            start, end = self._range(size)
            partial = (start, end) != (0, size - 1)
            self.send_response(206 if partial else 200)
            self._headers(AUDIO_TYPES.get(path.suffix, "application/octet-stream"), end - start + 1)
            self.send_header("Accept-Ranges", "bytes")
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            audio.seek(start)
            shutil.copyfileobj(_Limited(audio, end - start + 1), self.wfile)

    def _range(self, size: int) -> tuple[int, int]:
        """The requested part of a file; the whole file if the header is unusual."""
        match = RANGE.fullmatch(self._only("Range") or "")
        if size == 0 or match is None:
            return 0, size - 1
        first, last = match.groups()
        if not first:  # the last N bytes
            count = int(last or 0)
            return (max(0, size - count), size - 1) if count else (0, size - 1)
        start, end = int(first), min(int(last) if last else size - 1, size - 1)
        return (start, end) if start <= end else (0, size - 1)

    def post_import(self) -> None:
        length = self._length()
        modified = self._only("X-Modified") or ""
        self._json(self.server.service.import_upload(
            self.rfile, length, name=self._text_header("X-File-Name"),
            state=self._text_header("X-Consent"), remark=self._text_header("X-Remark"),
            shown=self._only("X-Destinations") or "",
            summary=self._only("X-Summary") == "yes",
            summary_remove_names=self._only("X-Remove-Names") != "no",
            modified_ms=float(modified) if modified.isdecimal() else None))

    def post_consent(self, job_id: str) -> None:
        body = self._body()
        if _flag(body, "destinations_only"):
            self.server.service.confirm_destinations(job_id, _text(body, "state"), _text(body, "remark"),
                                                     _text(body, "destinations"))
            self._json({})
            return
        self.server.service.confirm(job_id, _text(body, "state"), _text(body, "remark"),
                                    _flag(body, "summary"), shown=_text(body, "destinations"),
                                    summary_remove_names=body.get("summary_remove_names") is not False)
        self._json({})

    def post_speaker(self, job_id: str) -> None:
        body = self._body()
        if set(body) != {"revision", "speaker", "name"}:
            raise RequestError("the request is malformed")
        self.server.service.rename_speaker(job_id, _text(body, "revision"), _number(body, "speaker"),
                                           _text(body, "name"))
        self._json({})

    def post_summary(self, job_id: str) -> None:
        body = self._body()
        allowed = _flag(body, "allowed")
        self._json(self.server.service.set_summary(
            job_id, allowed, shown=_text(body, "destinations") if allowed else "",
            summary_remove_names=body.get("summary_remove_names") is not False))

    def post_withdraw(self, job_id: str) -> None:
        self._json(self.server.service.withdraw(job_id, _text(self._body(), "remark")))

    def post_delete(self, job_id: str) -> None:
        self._body()
        self._json(self.server.service.delete(job_id))

    def post_retry(self, job_id: str) -> None:
        self.server.service.retry(job_id, _text(self._body(), "stage"))
        self._json({})

    # ----- routes: recording ---------------------------------------------------
    def get_recorder_stream(self) -> None:
        """Status lines for as long as the page is open.

        This open connection is also how the recorder knows that somebody can see
        the recording. Timers in the page would not do: browsers slow them down
        while the page is behind another window.
        """
        service = self.server.service
        self.send_response(200)
        self._headers("application/x-ndjson", None)
        self.end_headers()
        viewing = service.recorder.visible() if service.recorder else nullcontext()
        with viewing, self.server.streams.one() as may_stay:
            while may_stay():
                status = service.recorder_status()
                self.wfile.write(json.dumps(status).encode("utf-8") + b"\n")
                idle = status["state"] in {"idle", "unavailable"}
                if self._page_closed(IDLE_STATUS_SECONDS if idle else STATUS_SECONDS):
                    return

    def _page_closed(self, wait: float) -> bool:
        """Wait, or return True as soon as the other side has gone."""
        readable, _, _ = select.select([self.connection], [], [], wait)
        return bool(readable) and not self.connection.recv(1024)

    def post_answer(self) -> None:
        self._body()
        if self.server.service.recorder is not None:
            self.server.service.recorder.answered()
        self._json({})

    def get_devices(self) -> None:
        service = self.server.service
        self._json({**service.devices(), "preferences": service.calls.last if service.calls else {}})

    def post_preference(self) -> None:
        body = self._body()
        calls = self.server.service.calls
        if calls:
            try:
                calls.remember(_text(body, "side"), _text(body, "id"))
            except (OSError, ValueError):
                raise RequestError("The device choice could not be saved.", 409) from None
        self._json({})

    def post_start(self) -> None:
        body = self._body()
        chosen = {side: _text(body, side) for side in ("microphone", "computer") if body.get(side)}
        self._json({"job_id": self.server.service.start_recording(
            _text(body, "state"), _text(body, "remark"), _flag(body, "summary"), chosen,
            _text(body, "live_help") or "off", _text(body, "live_help_note"), _text(body, "sequence"),
            shown=_text(body, "destinations"), **_live_names(body, start=True))})

    def post_live_help_choice(self) -> None:
        body = self._body()
        self._json(self.server.service.set_live_help(_text(body, "job_id"),
                                                     _text(body, "choice"), _text(body, "note"),
                                                     consent_revision=_text(body, "consent_revision"),
                                                     **_live_names(body)))

    def post_change_device(self) -> None:
        body = self._body()
        self.server.service.change_device(_text(body, "job_id"), _text(body, "side"),
                                          _text(body, "device_id"))
        self._json({})

    def post_pause(self) -> None:
        self.server.service.pause_recording(_text(self._body(), "job_id"))
        self._json({})

    def post_resume(self) -> None:
        body = self._body()
        self.server.service.resume_recording(_text(body, "job_id"), _text(body, "pause_id"))
        self._json({})

    def post_notice(self) -> None:
        body = self._body()
        if set(body) != {"job_id", "token", "choice"}:
            raise RequestError("The request is malformed.")
        self.server.service.answer_notice(_text(body, "job_id"), _text(body, "token"),
                                          _text(body, "choice"))
        self._json({})

    def post_stop(self) -> None:
        self.server.service.stop_recording(_text(self._body(), "job_id"))
        self._json({})

    # ----- routes: live help, the package for a call ---------------------------
    def get_live_help(self) -> None:
        self._live_help_on()
        self._json(live_help(self.server.service, "state"))

    def post_live_help_sources(self) -> None:
        self._live_help_on()
        self._json(live_help(self.server.service, "sources", _text(self._body(), "client")))

    def post_context(self) -> None:
        self._live_help_on()
        service = self.server.service
        self._json(live_help(service, "context", service.config, self._session_id(), self._body()))

    def post_live_help_pack(self) -> None:
        self._live_help_on()
        body = self._body()
        self._json(live_help(self.server.service, "pack", _text(body, "client"),
                             _texts(body, "sources"), _number(body, "generation")))

    def post_live_help_choose(self) -> None:
        self._live_help_on()
        body = self._body()
        self._json(live_help(self.server.service, "choose", _number(body, "generation"),
                             _texts(body, "excluded")))

    def post_live_help_start(self) -> None:
        self._live_help_on()
        body = self._body()
        if "excluded" not in body:  # the final choice must be said, never assumed
            raise RequestError("the request is malformed")
        self._json(live_help(self.server.service, "start", _number(body, "generation"),
                             _texts(body, "excluded"), self._session_id()))

    def post_live_help_search(self) -> None:
        self._live_help_on()
        body = self._body()
        self._json(live_help(self.server.service, "search", _number(body, "generation"),
                             _text(body, "words"), _flag(body, "everything")))

    def post_live_help_ask(self) -> None:
        self._live_help_on()
        body = self._body()
        revision = _text(body, "revision")
        if not revision:
            raise RequestError("Live help changed. Reload the page and check the answer.", 409)
        generation = body.get("generation")
        if generation is not None and type(generation) is not int:
            raise RequestError("the request is malformed")
        self._json(self.server.service.live_help_ask(
            _text(body, "job_id"), generation, _ticked(body), _text(body, "question"),
            _text(body, "span"), _text(body, "follow"), revision))

    def post_live_help_web_words(self) -> None:
        self._live_help_on()
        self._json(self.server.service.live_help_web_words(_text(self._body(), "job_id")))

    def post_live_help_web(self) -> None:
        self._live_help_on()
        body = self._body()
        self._json(self.server.service.live_help_web(_text(body, "job_id"), _text(body, "words"),
                                                     _text(body, "confirm"), _text(body, "revision")))

    def post_live_help_everything(self) -> None:
        self._live_help_on()
        self._json(live_help(self.server.service, "everything",
                             _number(self._body(), "generation")))

    def post_live_help_end(self) -> None:
        self._live_help_on()
        self._json(live_help(self.server.service, "end", _number(self._body(), "generation")))

    def _live_help_on(self) -> None:
        """Before the body is read, so a page without live help always says so."""
        if self.server.service.live_help is None:
            raise RequestError(LIVE_HELP_OFF, 404)

    # ----- reading and answering ---------------------------------------------
    def _text_header(self, name: str) -> str:
        return unquote(self._only(name) or "")

    def _length(self) -> int:
        value = self._only("Content-Length") or ""
        if not value.isdecimal() or self.headers.get("Transfer-Encoding"):
            raise RequestError("the size of the request is missing", 411)
        return int(value)

    def _body(self) -> dict[str, Any]:
        length = self._length()
        if length > MAX_JSON_BYTES:
            raise RequestError("the request is too large", 413)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise RequestError("the request is malformed")
        return body

    def _static(self, name: str) -> None:
        self._send(STATIC[name], STATIC_TYPES["." + name.rsplit(".", 1)[-1]])

    def _json(self, value: dict[str, Any], status: int = 200, cookie: str | None = None) -> None:
        self._send(json.dumps(value).encode("utf-8"), "application/json", status, cookie)

    def _redirect(self, target: str) -> None:
        self.send_response(303)
        self._headers("text/plain", 0)
        self.send_header("Location", target)
        self.end_headers()

    def _send(self, body: bytes, content_type: str, status: int = 200,
              cookie: str | None = None) -> None:
        try:
            self.send_response(status)
            self._headers(content_type, len(body))
            if cookie is not None:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)
            if status >= 400:
                self._discard_rest()
        except (TimeoutError, ConnectionError):
            self.close_connection = True

    def _headers(self, content_type: str, length: int | None) -> None:
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        for name, value in HEADERS.items():
            self.send_header(name, value)

    def _discard_rest(self) -> None:
        """Let the browser read the refusal before the connection closes.

        Closing with unread data resets the connection, and the browser then
        shows a network error instead of our message. Bounded in size and time.
        """
        self.wfile.flush()
        self.connection.settimeout(1.0)
        deadline = time.monotonic() + DISCARD_SECONDS
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while time.monotonic() < deadline and self.connection.recv(64 * 1024):
                pass
        except OSError:
            return


class _Limited:
    """Reads at most ``remaining`` bytes of a file."""

    def __init__(self, stream: Any, remaining: int) -> None:
        self.stream, self.remaining = stream, remaining

    def read(self, size: int) -> bytes:
        data = self.stream.read(min(size, self.remaining))
        self.remaining -= len(data)
        return data


def _text(body: dict[str, Any], name: str) -> str:
    value = body.get(name, "")
    if not isinstance(value, str):
        raise RequestError("the request is malformed")
    return value


def _number(body: dict[str, Any], name: str) -> int:
    value = body.get(name)
    if type(value) is not int:
        raise RequestError("the request is malformed")
    return value


def _ticked(body: dict[str, Any]) -> list[tuple[str, int]]:
    """Passages ticked in "Search everything": [[document, passage number], ...]."""
    value = body.get("ticked", [])
    if not isinstance(value, list) or not all(
            isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and type(v[1]) is int
            for v in value):
        raise RequestError("the request is malformed")
    return [(d, n) for d, n in value]


def _texts(body: dict[str, Any], name: str) -> list[str]:
    value = body.get(name, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RequestError("the request is malformed")
    return value


def _live_names(body: dict[str, Any], *, start: bool = False) -> dict[str, bool]:
    """Old pages and unknown answers leave the strict defaults in place."""
    keys = ["live_help_remove_names", "web_remove_names"]
    if start:
        keys.append("summary_remove_names")
    return {key: False for key in keys if body.get(key) is False}


def _flag(body: dict[str, Any], name: str) -> bool:
    """Only a real ``true`` counts; a missing answer is a no."""
    value = body.get(name, False)
    if not isinstance(value, bool):
        raise RequestError("the request is malformed")
    return value


def _load_static() -> dict[str, bytes]:
    folder = resources.files("local_call_assistant.web") / "static"
    return {entry.name: entry.read_bytes() for entry in folder.iterdir()
            if "." + entry.name.rsplit(".", 1)[-1] in STATIC_TYPES}


STATIC = _load_static()
PUBLIC_FILES = ("sign-in.js", "page.css", "icon.svg")  # nothing private in them
JOB = r"/api/jobs/([0-9a-f]{32})"


def _route(method: str, pattern: str, handler: Callable[..., None], public: bool = False,
           local: bool = False) -> Route:
    return Route(method, re.compile(pattern), handler, public, local)


# Closing the program and its settings (web/controls.py). Checked like every other route.
CONTROL_ROUTES = tuple(_route(method, pattern, handler, local=local)
                       for method, pattern, handler, local in ROUTE_SPECS)


ROUTES = (
    _route("GET", "/sign-in", Handler.get_sign_in, public=True),
    *(_route("GET", f"/static/({re.escape(name)})", Handler.get_static, public=True)
      for name in PUBLIC_FILES),
    _route("POST", "/api/sign-in", Handler.post_sign_in, public=True),
    _route("POST", "/api/sign-out", Handler.post_sign_out),
    _route("GET", "/", Handler.get_page),
    _route("GET", r"/static/(page\.js|live-help\.css)", Handler.get_static),
    _route("GET", "/api/jobs", Handler.get_jobs),
    _route("GET", JOB, Handler.get_job),
    _route("GET", f"{JOB}/audio", Handler.get_audio),
    _route("POST", "/api/import", Handler.post_import),
    _route("POST", f"{JOB}/consent", Handler.post_consent),
    _route("POST", f"{JOB}/speaker", Handler.post_speaker),
    _route("POST", f"{JOB}/summary", Handler.post_summary),
    _route("POST", f"{JOB}/withdraw", Handler.post_withdraw),
    _route("POST", f"{JOB}/delete", Handler.post_delete),
    _route("POST", f"{JOB}/retry", Handler.post_retry),
    _route("GET", "/api/recorder", Handler.get_recorder_stream, local=True),
    _route("POST", "/api/recorder/answer", Handler.post_answer, local=True),
    _route("GET", "/api/recorder/devices", Handler.get_devices, local=True),
    _route("POST", "/api/recorder/preference", Handler.post_preference, local=True),
    _route("POST", "/api/recorder/start", Handler.post_start, local=True),
    _route("POST", "/api/recorder/change", Handler.post_change_device, local=True),
    _route("POST", "/api/recorder/pause", Handler.post_pause, local=True),
    _route("POST", "/api/recorder/resume", Handler.post_resume, local=True),
    _route("POST", "/api/recorder/notice", Handler.post_notice, local=True),
    _route("POST", "/api/recorder/stop", Handler.post_stop, local=True),
    _route("POST", "/api/recorder/live-help", Handler.post_live_help_choice, local=True),
    # The package holds the user's own pages and a client's: only on the computer itself.
    _route("GET", "/api/live-help", Handler.get_live_help, local=True),
    _route("POST", "/api/live-help/sources", Handler.post_live_help_sources, local=True),
    _route("POST", "/api/live-help/context", Handler.post_context, local=True),
    _route("POST", "/api/live-help/pack", Handler.post_live_help_pack, local=True),
    _route("POST", "/api/live-help/choose", Handler.post_live_help_choose, local=True),
    _route("POST", "/api/live-help/start", Handler.post_live_help_start, local=True),
    _route("POST", "/api/live-help/search", Handler.post_live_help_search, local=True),
    _route("POST", "/api/live-help/end", Handler.post_live_help_end, local=True),
    _route("POST", "/api/live-help/everything", Handler.post_live_help_everything, local=True),
    _route("POST", "/api/live-help/ask", Handler.post_live_help_ask, local=True),
    _route("POST", "/api/live-help/web-words", Handler.post_live_help_web_words, local=True),
    _route("POST", "/api/live-help/web", Handler.post_live_help_web, local=True),
)
