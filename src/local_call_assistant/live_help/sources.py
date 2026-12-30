"""Private Settings editor. The only representation sent to the page is the editable list."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any

from local_call_assistant.config import Config
from local_call_assistant.live_help import checks, content, list_file, reader, rule
from local_call_assistant.live_help.list_file import Problem, Row
from local_call_assistant.settings import MAX_PATH_CHARS

MAX_ROWS = 50
MAX_NAMES = 20
MAX_EXCLUSIONS = 50
MALFORMED = "Check the number and length of the entries."
PROJECT = "Use the short Plane project key, like SSG. Never enter an API key here."
NETWORK = "Choose a folder on this computer. Network paths and devices cannot be used."
LINK = "This path uses a link or another name for a folder. Choose the real folder."
WIDE = "Choose a smaller folder. A drive, your home folder or a whole cloud folder is too wide."
RECORDINGS = "Choose a folder separate from the recordings."
INBOX = "This is inside the inbox for notes. It stays hidden."
UNREACHABLE = "Cannot find or reach this folder. Check the full path and access."
EMPTY = rule.parse_rule({})


def _rows(value: Any, limit: int) -> list:
    if type(value) is not list or len(value) > limit:
        raise Problem(MALFORMED)
    return value


def _text(value: Any, limit: int) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or not value.isprintable()):
        raise Problem(MALFORMED)
    if content.has_credential(value) or re.search(r"(?i)\b(?:plane_api_|pl_api_|pln_)", value):
        raise Problem("This looks like a password or key. Keep it outside the list.")
    return value


def _validate(data: Row) -> None:
    for row in _rows(data.get("clients", []), MAX_ROWS):
        if (type(row) is not dict or set(row) - {"id", "names", "send", "remove_names"}
                or type(row.get("remove_names", True)) is not bool
                or type(row.get("send", False)) is not bool):
            raise Problem(MALFORMED)
        _text(row.get("id"), 63)
        for name in _rows(row.get("names", []), MAX_NAMES):
            _text(name, 120)
    for row in _rows(data.get("sources", []), MAX_ROWS):
        if type(row) is not dict:
            raise Problem(MALFORMED)
        _text(row.get("id"), 63)
        if "client" in row:
            _text(row["client"], 63)
        keys = set(row) - {"id", "client", "kind"}
        if row.get("kind") == "folder" and keys in ({"path"}, {"path", "never"}):
            _text(row["path"], MAX_PATH_CHARS)
            for entry in _rows(row.get("never", []), MAX_EXCLUSIONS):
                _text(entry, 500)
        elif row.get("kind") == "file" and keys == {"path"}:
            _text(row["path"], MAX_PATH_CHARS)
        elif row.get("kind") == "tracker" and keys == {"project"}:
            project = row["project"]
            if not isinstance(project, str) or not rule.PROJECT_PATTERN.fullmatch(project):
                raise Problem(PROJECT)
            if re.fullmatch(r"(?i)password|apikey|secret|token|bearer", project):
                raise Problem(PROJECT)
            _text(project, 10)
        else:
            raise Problem(MALFORMED)


def _wide(path: Path) -> bool:
    if path == path.parent or Path.home().is_relative_to(path):
        return True
    return (list_file.cloud_root(path) or path.parent.name.casefold() == "proton drive"
            or (path.name.casefold() == "my files"
                and path.parent.parent.name.casefold() == "proton drive"))


def _disk(path: Path, file: bool = False) -> None:
    try:
        if os.name == "nt":
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
                raise Problem(NETWORK)
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if reader.is_link(info):
                raise Problem(LINK)
            if file and part == path:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise Problem("Choose a regular file with only one name.")
            elif not stat.S_ISDIR(info.st_mode):
                raise Problem("Choose a folder, not a file.")
        reader._same_as_written(str(path))
    except reader.Unsafe:
        raise Problem(LINK) from None
    except OSError:
        raise Problem(UNREACHABLE) from None


def local_path(config: Config, value: Any, kind: str, *, inspect: bool = True) -> None:
    if not isinstance(value, str) or len(value) > MAX_PATH_CHARS:
        raise Problem(MALFORMED)
    if value.startswith(("//", "\\\\", "/\\", "\\/")):
        raise Problem(NETWORK)
    if not rule.is_plain_absolute(value):
        raise Problem("Give the full path to a local folder.")
    path = Path(value)
    if checks.network_mount(path):
        raise Problem(NETWORK)
    if _wide(path):
        raise Problem(WIDE)
    root = config.runtime_root.absolute()
    if path.is_relative_to(root) or root.is_relative_to(path):
        raise Problem(RECORDINGS)
    target = list_file.location(config)
    if target.is_relative_to(path) or target.with_name(target.name + ".bak").is_relative_to(path):
        raise Problem("Choose a folder that does not contain the clients and sources file.")
    if config.obsidian.inbox and path.is_relative_to(config.obsidian.inbox.absolute()):
        raise Problem(INBOX)
    parts = rule.native_parts(value)[1:] if rule.WINDOWS else rule.native_parts(value)
    if any(len(part) > 255 or part.count(".") > 20 for part in parts):
        raise Problem("A folder name is too long or has too many dots.")
    try:
        rule.parse_rule({"sources": [{"kind": kind, "id": "test", "path": value}]})
    except rule.RuleError:
        if any(rule.held_by_name(p) == rule.Held.UNSAFE_PATH for p in parts):
            raise Problem("A folder name is ambiguous or unsafe. Use plain names without ..") from None
        raise Problem("A folder in this path is on the never-list. Choose another folder.") from None
    held = content.held_in_name(EMPTY, rule.call_scope(EMPTY, rule.MINE, set()), parts)
    if held:
        if held is rule.Held.CREDENTIALS:
            raise Problem("A folder name looks like a password or key.")
        raise Problem("A folder name failed the privacy check for " + held.value + ".")
    _text(value, MAX_PATH_CHARS)
    if inspect:
        _disk(path, kind == "file")


def summary(parsed: rule.Rule) -> list[Row]:
    """All eligible sources picked. Count overlapping roots only where every check allows."""
    result = []
    for client in [*(c.id for c in parsed.clients), rule.MINE]:
        scope = rule.call_scope(parsed, client, set())
        chosen = {s.id for s in parsed.sources
                  if rule.source_verdict(s, scope, rule.Mode.EVERYTHING).allowed}
        scope = rule.call_scope(parsed, client, chosen)
        read, send, hidden = [], [], []
        for source in parsed.sources:
            allowed = source.id in scope.package
            within = [source]
            if source.kind is rule.Kind.TRACKER:
                allowed = allowed and source.project.casefold() not in parsed.never_trackers
            elif allowed:
                allowed = reader._every_step_allowed(parsed, scope, rule.Mode.ASK, source.path).allowed
                within = [s for s, _ in rule.containing_sources(parsed, source.path)]
            (read if allowed else hidden).append(source.id)
            if allowed and all(rule.may_send(parsed, s) for s in within):
                send.append(source.id)
        result.append(dict(client=client, read=read, send=send, hidden=hidden))
    return result


def prepare(config: Config, body: Row) -> Row | list_file.Change:
    action = body.get("action")
    if action in ("folder", "file") and set(body) == {"action", "path"}:
        local_path(config, body["path"], action)
        return {}
    opening = body == {"action": "load"}
    if not opening and (action not in ("preview", "save")
                        or set(body) != {"action", "digest", "clients", "sources"}):
        raise Problem(MALFORMED)
    path = list_file.location(config)
    original = list_file.read(path)
    inbox = config.obsidian.inbox
    digest = list_file.digest(path, original, inbox)
    if not opening and (not isinstance(body["digest"], str)
                        or not re.fullmatch("[a-f0-9]{64}", body["digest"])):
        raise Problem(MALFORMED)
    if not opening and body["digest"] != digest:
        raise Problem(list_file.CHANGED)
    try:
        text = (original or b"").decode("utf-8")
    except UnicodeError:
        raise Problem("The file is not UTF-8 text. Open the file.") from None
    before = list_file.parse(text)
    _validate(before)
    if opening:
        return dict(digest=digest, clients=before.get("clients", []),
                    sources=before.get("sources", []), picker=os.name == "nt",
                    exists=original is not None)
    wanted = {**before, "clients": body["clients"], "sources": body["sources"]}
    _validate(wanted)
    for index, row in enumerate(wanted["sources"], 1):
        if row["kind"] in ("folder", "file"):
            try:
                local_path(config, row["path"], row["kind"])
            except Problem as error:
                raise Problem(f"Source {index}. {error}") from None
    data, parsed = list_file.checked(text, before, wanted, inbox.absolute() if inbox else None)
    if action == "preview":
        return {"summary": summary(parsed),
                "names": {c.id: c.names[0] for c in parsed.clients},
                "places": {s.id: s.path or s.project for s in parsed.sources}}
    return list_file.Change(path, original, data)
