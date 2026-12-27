"""Tickets from Plane, read only, for a call's package.

The rule is asked first, before any request: a project on the never-list (always the
private to-dos, ME) or of another client is never fetched at all. Every ticket that comes
back still goes through the reader's checks like a file.

The key is sent only to the Plane address in the settings, as the X-API-Key header, and
nowhere else: redirects are refused, so it cannot be carried to another host. It is never
written into an error, a log or the package.

Each project is named in config.toml by its key and its id, so the workspace's list of
projects is never read: it holds the names of the private to-dos and of other clients'
projects. Every ticket must name that project as its own, or the source stops.

Plane's API, as read from its code on 25 December 2026 (not yet tried against a real
workspace): GET /api/v1/workspaces/<slug>/projects/<id>/ gives a project with its identifier;
.../projects/<id>/work-items/?expand=labels lists tickets with id, project, sequence_id, name,
description_html, updated_at and labels; .../work-items/<id>/comments/ lists comment_html.
Lists come in pages: next_cursor, next_page_results and results.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from local_call_assistant.live_help.content import visible
from local_call_assistant.live_help.reader import TrackerItem
from local_call_assistant.live_help.rule import (CallScope, Kind, Mode, Rule, Source, fold,
                                                 source_verdict)

PAGE_SIZE = 100
MAX_PAGES = 50
MAX_ITEMS = 2_000
MAX_COMMENT_PAGES = 5
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
TIMEOUT_SECONDS = 30.0
MAX_WAIT_SECONDS = 60.0  # when Plane says "too many requests", wait at most this long, once
WAIT_STEP_SECONDS = 0.5
WORKSPACE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
UUID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ORIGIN_PATTERN = re.compile(r"https://[a-z0-9.-]+(:[0-9]{1,5})?")

Get = Callable[[str], Any]  # a path with its query, below the origin; returns the JSON
Cancelled = Callable[[], bool]


def _never() -> bool:
    return False


class TrackerError(Exception):
    """Plane could not be read. The text is safe to show: no key, no ticket text."""


@dataclass(frozen=True)
class PlaneSettings:
    origin: str  # for example "https://api.plane.so"
    workspace: str  # the workspace slug, for example "my-workspace"
    key: str

    def __post_init__(self) -> None:
        if not ORIGIN_PATTERN.fullmatch(self.origin):
            raise TrackerError("the Plane address must look like https://api.plane.so")
        if not WORKSPACE_PATTERN.fullmatch(self.workspace):
            raise TrackerError("the Plane workspace must be its slug, such as my-workspace")
        if not self.key or any(c.isspace() for c in self.key):
            raise TrackerError("the Plane key is missing")

    def __repr__(self) -> str:  # never the key, also not in a traceback
        return f"PlaneSettings(origin={self.origin!r}, workspace={self.workspace!r})"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        raise TrackerError("Plane answered with a redirect; it is not followed")


def https_get(settings: PlaneSettings, sleep: Callable[[float], None] = time.sleep,
              cancelled: Callable[[], bool] = lambda: False) -> Get:
    """The real requests: HTTPS to the configured origin only, the key as a header.

    cancelled() is asked before every attempt and during a wait for a retry.
    """
    opener = urllib.request.build_opener(_NoRedirect)

    def get(path: str) -> Any:
        if not path.startswith("/api/v1/"):
            raise TrackerError("a Plane address outside the API was asked for")
        request = urllib.request.Request(settings.origin + path, method="GET",
                                         headers={"X-API-Key": settings.key,
                                                  "Accept": "application/json"})
        for attempt in (1, 2):
            if cancelled():
                raise TrackerError("the package was ended")
            try:
                with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                    body = response.read(MAX_RESPONSE_BYTES + 1)
                break
            except urllib.error.HTTPError as error:
                error.close()
                if error.code == 429 and attempt == 1:
                    _wait(_wait_seconds(error.headers.get("Retry-After")), sleep, cancelled)
                    continue
                raise TrackerError(f"Plane answered {error.code}") from None
            except (urllib.error.URLError, OSError) as error:
                raise TrackerError(f"Plane could not be reached ({type(error).__name__})") from None
        if len(body) > MAX_RESPONSE_BYTES:
            raise TrackerError("a Plane answer was too large")
        try:
            return json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise TrackerError("a Plane answer was not JSON") from None

    return get


def _wait(seconds: float, sleep: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
    """Wait in short steps, so that ending the package does not wait for Plane."""
    while seconds > 0 and not cancelled():
        step = min(seconds, WAIT_STEP_SECONDS)
        sleep(step)
        seconds -= step


def _wait_seconds(header: str | None) -> float:
    try:
        seconds = float(header) if header else MAX_WAIT_SECONDS
    except ValueError:
        seconds = MAX_WAIT_SECONDS
    return min(max(seconds, 1.0), MAX_WAIT_SECONDS)


class Plane:
    def __init__(self, workspace: str, get: Get, projects: dict[str, str],
                 comments: bool = True, cancelled: Cancelled = _never) -> None:
        """projects: each project key, such as "NOR", with its Plane id (a UUID)."""
        if not WORKSPACE_PATTERN.fullmatch(workspace):
            raise TrackerError("the Plane workspace must be its slug, such as my-workspace")
        self.workspace, self.get, self.comments = workspace, get, comments
        self.projects = {fold(key): value for key, value in projects.items()}
        self.cancelled = cancelled

    def items(self, rule: Rule, scope: CallScope, source: Source,
              progress: Callable[[int], None] = lambda count: None) -> Iterator[TrackerItem]:
        """The tickets of one tracker source, after the rule has allowed the source."""
        _allowed_before_fetching(rule, scope, source)
        project_id = self.projects.get(fold(source.project))
        if not isinstance(project_id, str) or not UUID_PATTERN.fullmatch(project_id):
            raise TrackerError(f"the Plane id of project {source.project} is not in config.toml")
        identifier = self._project(project_id, source.project)
        base = f"/api/v1/workspaces/{self.workspace}/projects/{project_id}/work-items/"
        count = 0
        for ticket in self._pages(f"{base}?expand=labels", MAX_PAGES):
            count += 1
            if count > MAX_ITEMS:
                raise TrackerError(f"the project has more than {MAX_ITEMS:,} tickets")
            yield self._item(source, identifier, project_id, base, ticket)
            progress(count)

    def _project(self, project_id: str, key: str) -> str:
        """The project as Plane names it, which must be the key in the settings."""
        project = self._get(f"/api/v1/workspaces/{self.workspace}/projects/{project_id}/")
        identifier = project.get("identifier") if isinstance(project, dict) else None
        if (not isinstance(identifier, str) or fold(identifier) != fold(key)
                or project.get("id") != project_id):
            raise TrackerError(f"the Plane id given for {key} belongs to another project")
        return identifier

    def _item(self, source: Source, identifier: str, project_id: str, base: str,
              ticket: Any) -> TrackerItem:
        if not isinstance(ticket, dict):
            raise TrackerError("Plane gave a ticket of an unknown form")
        number, ticket_id = ticket.get("sequence_id"), ticket.get("id")
        if (isinstance(number, bool) or not isinstance(number, int) or number < 1
                or not isinstance(ticket_id, str) or not UUID_PATTERN.fullmatch(ticket_id)):
            raise TrackerError("Plane gave a ticket of an unknown form")
        if ticket.get("project") != project_id:  # checked before anything more is asked
            raise TrackerError("Plane gave a ticket that does not name this project")
        labels = _labels(ticket.get("labels"))
        title = ticket.get("name")
        if not isinstance(title, str) or not title.strip():
            raise TrackerError("Plane gave a ticket without a title in text")
        stored = [_stored(ticket.get("description_html"))]
        if self.comments:
            for comment in self._pages(f"{base}{ticket_id}/comments/", MAX_COMMENT_PAGES):
                if not isinstance(comment, dict):
                    raise TrackerError("Plane gave a comment of an unknown form")
                stored.append(_stored(comment.get("comment_html")))
        text = "\n\n".join(t for t in (_html_text(h) for h in stored) if t)
        return TrackerItem(source.id, identifier, f"{identifier}-{number}",
                           title, text, labels,
                           changed=_date(ticket.get("updated_at")),
                           raw="\n\n".join(h for h in stored if h.strip()))

    def _get(self, path: str) -> Any:
        if self.cancelled():  # the package was ended: not one request more
            raise TrackerError("the package was ended")
        return self.get(path)

    def _pages(self, path: str, max_pages: int) -> Iterator[Any]:
        cursor = ""
        joiner = "&" if "?" in path else "?"
        for _ in range(max_pages):
            query = f"per_page={PAGE_SIZE}" + (f"&cursor={urllib.parse.quote(cursor)}"
                                               if cursor else "")
            page = self._get(f"{path}{joiner}{query}")
            if isinstance(page, list):  # an unpaged list
                yield from page
                return
            if not isinstance(page, dict) or not isinstance(page.get("results"), list):
                raise TrackerError("a Plane list came in an unknown form")
            yield from page["results"]
            cursor = page.get("next_cursor") or ""
            if page.get("next_page_results") is not True or not isinstance(cursor, str):
                return
        raise TrackerError("a Plane list had more pages than are read")


def _allowed_before_fetching(rule: Rule, scope: CallScope, source: Source) -> None:
    """The same rule as for the tickets themselves, asked before anything is requested."""
    if source.kind is not Kind.TRACKER or rule.source(source.id) != source:
        raise TrackerError("not a tracker source of the settings")
    if fold(source.project) in rule.never_trackers:
        raise TrackerError("this project is on the never-list")
    if not source_verdict(source, scope, Mode.ASK).allowed:
        raise TrackerError("this project is not in the package for this call")


def _labels(value: Any) -> tuple[str, ...]:
    """Every label by name. Labels that cannot be read stop the source: one may be no-calls."""
    if not isinstance(value, list):
        raise TrackerError("Plane gave the labels of a ticket in an unknown form")
    if not all(isinstance(label, dict) and isinstance(label.get("name"), str)
               and label["name"].strip() for label in value):
        raise TrackerError("Plane gave the labels of a ticket in an unknown form")
    return tuple(label["name"] for label in value)


def _stored(value: Any) -> str:
    """A description or comment as Plane stored it; nothing else is accepted."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TrackerError("Plane gave a text of an unknown form")
    return value


def _html_text(value: str) -> str:
    """Plane stores text as HTML: blocks become passages, so the checks see each one."""
    if not value.strip():
        return ""
    text = visible(value, "blocks")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"\n", "\n\n", text)).strip()


def _date(value: Any) -> str:
    """The day of an ISO time such as 2026-12-18T10:22:31.123Z, or "" when it is not one."""
    if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}(?:T|$)", value):
        return value[:10]
    return ""
