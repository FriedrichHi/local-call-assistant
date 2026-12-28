"""Lossless edits to the arrays of tables in the local live-help file."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import tomllib
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterator

from local_call_assistant import settings
from local_call_assistant.config import Config, LIVE_HELP_RULE_FILE, config_path
from local_call_assistant.live_help import checks, reader, rule
from local_call_assistant.storage import atomic

MAX_BYTES = 64 * 1024
CHANGED = "The file was changed elsewhere. Open this again."
BY_HAND = "This page cannot safely change the way this file is written. Open the file."
LOCAL = "Keep the list in a local folder without links or cloud storage."
HEADER = re.compile(r"""[ \t]*\[\[\s*["']?(clients|sources)["']?\s*\]\][ \t]*(#.*)?""")
Row = dict[str, Any]


class Problem(ValueError):
    """Only fixed, public messages may cross the page boundary."""


CLOUD = re.compile(r"(?:onedrive(?: - .+)?|proton drive|dropbox(?: \(.+\))?|google drive|icloud drive)", re.I)


def cloud_root(path: Path) -> bool:
    return bool(CLOUD.fullmatch(path.name)) or any(
        Path(root) == path for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
        if (root := os.getenv(key)))


def location(config: Config) -> Path:
    path = config.live_help.rule_file or config.runtime_root / LIVE_HELP_RULE_FILE
    if str(path).startswith(("//", "\\")) or ".." in path.parts:
        raise Problem(LOCAL)
    path = path.absolute()
    if (path == config_path(config.runtime_root).absolute()
            or not path.name or ":" in path.name or not checks._local(path.parent)):
        raise Problem(LOCAL)
    for part in reversed(path.parents):
        if cloud_root(part) or reader.is_link(part.lstat()):
            raise Problem(LOCAL)
    reader._same_as_written(str(path.parent))
    return path


def entry(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or reader.is_link(info) or not checks._local(path)):
        raise Problem(LOCAL)
    reader._same_as_written(str(path))
    return info


def read(path: Path) -> bytes | None:
    info = entry(path)
    if info is None:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise Problem(LOCAL)
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Problem("The list is too large for this page. Open the file.")
    return data


def digest(path: Path, data: bytes | None, inbox: Path | None) -> str:
    # Bind an absent file and its location too. A changed config must not redirect a save.
    return hashlib.sha256(os.fsencode(path) + b"\0" + os.fsencode(inbox or "") + b"\0"
                          + (b"-" if data is None else b"+" + data)).hexdigest()


def parse(text: str) -> Row:
    try:
        data = tomllib.loads(text)
        rule.parse_rule(data)
    except tomllib.TOMLDecodeError:
        raise Problem("The file has a syntax error. Check the TOML.") from None
    except rule.RuleError as error:
        raise Problem("The file " + checks._mistake(error)) from None
    return data


def _lines(text: str) -> list[str]:
    # Only TOML line breaks. splitlines() also splits inside quoted Unicode strings.
    return re.findall(r"[^\n]*\n|[^\n]+$", text)


def _entry(lines: list[str], old: Row, new: Row | None, nl: str) -> str:
    """Keep the original header, spacing and untouched fields, including multiline arrays."""
    result = []
    remaining = dict(new or {})
    for line in lines:
        raw = line.rstrip("\r\n")
        if not raw.strip() or raw.lstrip().startswith("#"):
            result.append(line)
            continue
        header = HEADER.fullmatch(raw)
        if header:
            if new is not None:
                result.append(line)
            elif header[2]:
                result.append(header[2] + nl)
            continue
        # A continuation is kept verbatim. Never attempt to remove or replace it.
        key = next((k for k in old if settings._is_key(raw, k)), None)
        if key is not None and key in remaining and old[key] == remaining[key]:
            del remaining[key]
            result.append(line)
            continue
        if key is None:
            if new is None:
                raise Problem(BY_HAND)
            result.append(line)
            continue
        comment = settings._comment_of(raw, key)
        if comment is None:
            raise Problem(BY_HAND)
        if key in remaining:
            prefix = raw[:raw.index("=") + 1]
            result.append(prefix + " " + json.dumps(remaining.pop(key), ensure_ascii=False)
                          + ("  " + comment if comment else "") + nl)
        elif comment:
            result.append(comment + nl)
    return _append("".join(result), remaining, nl)


def _append(text: str, values: Row, nl: str) -> str:
    if values and text and not text.endswith("\n"):
        text += nl
    return text + "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}{nl}"
                          for key, value in values.items())


def render(text: str, before: Row, wanted: Row) -> str:
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = _lines(text)
    starts = [(i, m[1]) for i, line in enumerate(lines)
              if (m := HEADER.fullmatch(line.rstrip("\r\n")))]
    result = "".join(lines[:starts[0][0]]) if starts else text
    seen = {"clients": 0, "sources": 0}
    left = {key: {row["id"]: row for row in wanted[key]} for key in seen}
    for index, (start, key) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(lines)
        if seen[key] >= len(before.get(key, [])):
            raise Problem(BY_HAND)
        row = before[key][seen[key]]
        seen[key] += 1
        result += _entry(lines[start:end], row, left[key].pop(row["id"], None), nl)
    for key in seen:
        if seen[key] != len(before.get(key, [])):
            raise Problem(BY_HAND)
        for row in left[key].values():
            if result and not result.endswith("\n"):
                result += nl
            result += (nl if result else "") + f"[[{key}]]" + nl + _append("", row, nl)
    return result


def checked(text: str, before: Row, wanted: Row, inbox: Path | None) -> tuple[bytes, rule.Rule]:
    """Compare both meanings and raw fields (e.g. original spelling of 'never')."""
    try:
        expected = rule.parse_rule(wanted)
    except rule.RuleError as error:
        raise Problem("The list " + checks._mistake(error)) from None
    after = render(text, before, wanted)
    try:
        actual = tomllib.loads(after)
        parsed = rule.parse_rule(actual)  # load_rule's parser, on the exact candidate
    except (ValueError, RecursionError):
        raise Problem(BY_HAND) from None
    for key in ("clients", "sources"):
        actual.setdefault(key, [])
    data = after.encode("utf-8")
    if parsed != expected or actual != wanted or len(data) > MAX_BYTES:
        raise Problem(BY_HAND)
    return data, replace(parsed, inbox=inbox)


@contextmanager
def _stage(path: Path, data: bytes) -> Iterator[Path]:
    temp = path.with_name("." + secrets.token_hex(16) + ".tmp")
    if os.name == "nt":
        from local_call_assistant.desktop.private_file import create
        fd = create(temp)
    else:
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        yield temp
    finally:
        temp.unlink(missing_ok=True)


@dataclass(frozen=True, repr=False)
class Change:
    path: Path
    before: bytes | None
    data: bytes

    def publish(self) -> None:
        path, before, data = self.path, self.before, self.data
        with ExitStack() as stack:
            staged = stack.enter_context(_stage(path, data))
            if before is None:
                try:
                    atomic._publish_without_overwrite(staged, path)
                except FileExistsError:
                    raise Problem(CHANGED) from None
            else:
                backup = stack.enter_context(_stage(path, before))
                if read(path) != before:
                    raise Problem(CHANGED)
                os.replace(backup, path.with_name(path.name + ".bak"))
                if read(path) != before:
                    raise Problem(CHANGED)
                os.replace(staged, path)
            atomic.fsync_directory(path.parent)
