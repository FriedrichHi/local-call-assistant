"""Short-lived local selections. Only the server carries paths between actions."""

from __future__ import annotations

import os
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from local_call_assistant.config import Config
from local_call_assistant.desktop import folder_picker
from local_call_assistant.live_help import list_file, reader, rule, sources
from local_call_assistant.live_help.list_file import Problem

EXPIRED = "The choice expired. Choose again."
LIFETIME = 600
PUBLIC_REASONS = {sources.WIDE, sources.NETWORK, sources.LINK, sources.RECORDINGS,
                  sources.INBOX, sources.UNREACHABLE}


def browse(kind: str) -> list[str]:
    if os.name != "nt" or kind not in ("file", "folder"):
        raise Problem("Type the full path on this computer.")
    if not folder_picker.WINDOW.acquire(blocking=False):
        raise Problem("A window is already open.")
    try:
        if kind == "file":
            return folder_picker.files()
        path = folder_picker.choose()
        return [path] if path else []
    except subprocess.TimeoutExpired:
        raise Problem("The window timed out. Try again.") from None
    except Exception:
        raise Problem("The window could not open.") from None
    finally:
        folder_picker.WINDOW.release()


@dataclass(frozen=True, repr=False)
class Choice:
    session: str
    generation: int
    client: str
    kind: str
    paths: tuple[str, ...]


class Picks:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[float, Choice]] = {}

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()

    def issue(self, choice: Choice) -> str:
        with self._lock:
            now = time.monotonic()
            self._pending = {k: v for k, v in self._pending.items() if v[0] > now}
            if len(self._pending) >= 2 * sources.MAX_ROWS:
                raise Problem("Too many choices. Close the list and try again later.")
            token = secrets.token_urlsafe(24)
            self._pending[token] = now + LIFETIME, choice
            return token

    def take(self, token: str, session: str, generation: int, client: str) -> Choice:
        with self._lock:
            item = self._pending.pop(token, None) if isinstance(token, str) else None
        if not item or item[0] <= time.monotonic():
            raise Problem(EXPIRED)
        pick = item[1]
        if (pick.session, pick.generation, pick.client) != (session, generation, client):
            raise Problem(EXPIRED)
        return pick


def extend(config: Config, original: rule.Rule, pick: Choice, cancelled: Callable[[], bool],
           stored: rule.Rule | None) -> tuple[rule.Rule, list[rule.Source], list[reader.HeldBack], list[str]]:
    """Check policy before touching a selected path. Rejections carry no names."""
    added, held = [], []
    problems: list[str] = []
    ids = {s.id for s in original.sources}
    if stored:
        ids.update(s.id for s in stored.sources)
    number = 1
    for path in sorted(set(pick.paths)):
        if cancelled():
            break
        while f"source-{number}" in ids:
            number += 1
        source = rule.Source(f"source-{number}", rule.Kind(pick.kind), pick.client, path)
        number += 1
        try:
            sources.local_path(config, path, pick.kind, inspect=False)
            # Only an explicit match can lift a removal, and only in this preview.
            remaining = tuple(s for s in original.sources if not (
                s.removed_for == pick.client and s.kind is source.kind
                and rule.relative_parts(s, path) == []))
            candidate = replace(original, sources=(*remaining, source))
            scope = rule.CallScope(pick.client, frozenset())
            verdict = reader._every_step_allowed(candidate, scope, rule.Mode.EVERYTHING, path)
            if not verdict.allowed:
                held.append(reader.HeldBack("choice", verdict.held or rule.Held.ERROR))
                continue
            sources._disk(Path(path), source.kind is rule.Kind.FILE)
        except Problem as error:
            reason = _reason(config, path)
            advice = sources.INBOX if reason is rule.Held.INBOX else str(error)
            if advice in PUBLIC_REASONS and advice not in problems:
                problems.append(advice)
            held.append(reader.HeldBack("choice", reason))
            continue
        original = replace(original, sources=remaining)
        added.append(source)
    return replace(original, sources=(*original.sources, *added)), added, held, problems


def _reason(config: Config, path: str) -> rule.Held:
    if config.obsidian.inbox and Path(path).is_relative_to(config.obsidian.inbox.absolute()):
        return rule.Held.INBOX
    parts = rule.native_parts(path)[1:] if rule.WINDOWS else rule.native_parts(path)
    return next((h for p in parts if len(p) <= 255 and p.count(".") <= 20
                 and (h := rule.held_by_name(p))), rule.Held.UNSAFE_PATH)


def list_digest(config: Config) -> str:
    path = list_file.location(config)
    return list_file.digest(path, list_file.read(path), config.obsidian.inbox)


def keep(config: Config, stored: rule.Rule, added: list[rule.Source],
         digest: str) -> list_file.Change:
    """Append just these rows, never serialize the in-memory rule with temporary paths."""
    path = list_file.location(config)
    original = list_file.read(path)
    if list_file.digest(path, original, config.obsidian.inbox) != digest:
        raise Problem(list_file.CHANGED)
    text = (original or b"").decode("utf-8")
    before = list_file.parse(text)
    if replace(rule.parse_rule(before), inbox=stored.inbox) != stored:
        raise Problem(list_file.CHANGED)
    rows: list[dict[str, Any]] = [
        dict(id=s.id, client=s.client, kind=s.kind.value, path=s.path) for s in added]
    wanted = dict(before, clients=before.get("clients", []),
                  sources=[*before.get("sources", []), *rows])
    sources._validate(wanted)
    data, _ = list_file.checked(text, before, wanted, stored.inbox)
    return list_file.Change(path, original, data)
