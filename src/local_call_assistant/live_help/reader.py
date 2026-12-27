"""Reading for live help: only through the rule, and nothing on the never-list is opened.

The order is always the same. The path is checked first, so a forbidden file or folder is
never opened or listed. Then the source root is checked on disk: its real path must be the
path as written, with no link anywhere above it. Below the root every folder is opened one
step at a time from the folder above it, never following a link (on Linux and macOS through
folder handles, so a folder swapped for a link between the check and the opening is still
refused). A file must be a plain file with one name only. Then its text is checked passage
by passage. What fails any step is held back with its reason.

What is held back is reported under an opaque label (the source and a short fingerprint of
the path or ticket), never under its name, because names of held things can say too much.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace

from local_call_assistant.live_help.content import (has_no_calls_tag, has_strong_credential,
                                                    held_in_name, held_in_text, private_reason,
                                                    readings)
from local_call_assistant.live_help.rule import (
    TEXT_SUFFIXES, CallScope, Held, Kind, Mode, Rule, Source, Verdict,
    WINDOWS, _LINE_BREAKS, containing_sources, fold, mentions_other_client, native_parts, path_verdict,
    source_verdict)

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ENTRIES_PER_SOURCE = 20_000
MAX_PASSAGE_CHARS = 20_000  # a paragraph; longer ones are held, which also bounds the checks
MAX_TITLE_CHARS = 500
MAX_LABELS = 50
_PASSAGE_BREAK = re.compile(r"\n[ \t]*\n")
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT, Windows
# Cloud placeholders (Proton Drive, OneDrive) are reparse points too, and the only kind that
# is let through: links and junctions could lead out of the source.
_CLOUD_TAG, _CLOUD_TAG_MASK = 0x9000001A, 0xFFFF0FFF
# Folder handles make every step safe from links swapped in mid-way. Windows has none.
HANDLES = (os.open in os.supports_dir_fd and os.scandir in os.supports_fd
           and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"))
_LINK_ERRORS = {errno.ELOOP, errno.ENOTDIR, errno.EMLINK}


class Unsafe(Exception):
    """Something on disk is not what the checks need it to be."""


@dataclass(frozen=True)
class HeldBack:
    where: str  # an opaque label, with the passage number; never a name or the text
    held: Held


@dataclass(frozen=True)
class Reading:
    """What may be used from one file or ticket, and what was held back."""

    where: str  # the path or ticket key when something was let through, else a label
    passages: tuple[str, ...] = ()
    held_back: tuple[HeldBack, ...] = ()
    changed: float | None = None  # a file's last change, as the opened file says; tickets: None

    @property
    def held_whole(self) -> bool:
        return not self.passages and bool(self.held_back)


@dataclass(frozen=True)
class TrackerItem:
    source_id: str
    project: str  # the project key the item says it belongs to
    key: str  # for example "SSG-412"
    title: str
    text: str
    labels: tuple[str, ...] = field(default=())
    changed: str = ""  # the day it last changed, such as "2026-12-18", as the tracker says
    # The ticket as the tracker stored it (HTML), when the text above was made from it. It is
    # checked too, because a conversion can join or drop what the checks look for.
    raw: str = ""


def label(source_id: str, name: str) -> str:
    digest = hashlib.sha256(os.path.normcase(name).encode("utf-8", "replace")).hexdigest()
    return f"{source_id}#{digest[:10]}"


def _item_label(rule: Rule, item: TrackerItem) -> str:
    known = isinstance(item.source_id, str) and rule.source(item.source_id) is not None
    return label(item.source_id if known else "outside", str(item.key))


def _path_label(rule: Rule, path: str) -> str:
    matches = containing_sources(rule, path) if isinstance(path, str) else []
    return label(matches[0][0].id if matches else "outside", str(path))


def allowed_path(rule: Rule, scope: CallScope, mode: Mode, path: str) -> Verdict:
    """The rule's path verdict, then the text checks on every name in the path."""
    verdict = path_verdict(rule, scope, mode, path)
    if not verdict.allowed:
        return verdict
    try:
        names = native_parts(path)[1:] if WINDOWS else native_parts(path)  # no drive letter
        held = held_in_name(rule, scope, names)  # the root's names count too: they show
        if held is not None:
            return Verdict(held)
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return Verdict(Held.ERROR)
    return verdict


def _held(where: str, held: Held) -> Reading:
    return Reading(where, held_back=(HeldBack(where, held),))


# ----- the disk ---------------------------------------------------------------------

@dataclass
class _Folder:
    """An opened folder: a handle where the system has them, else its checked path."""

    path: str
    fd: int | None = None

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def is_link(info: os.stat_result) -> bool:
    """A link, a junction, or a reparse point that is not a cloud placeholder."""
    if stat.S_ISLNK(info.st_mode):
        return True
    if not getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
        return False
    return getattr(info, "st_reparse_tag", 0) & _CLOUD_TAG_MASK != _CLOUD_TAG


def _same_as_written(path: str) -> None:
    """No link, junction, short name or other alias anywhere in the path."""
    real = os.path.realpath(path, strict=True)
    if os.path.normcase(real) != os.path.normcase(os.path.abspath(path)):
        raise Unsafe(path)


# On Linux the link checks below overlap: a link fails both the lstat check and the
# real-path check. Both stay, because on Windows each catches what the other may not
# (junctions in lstat, short names and other aliases in the real path).
def _check_folder(path: str) -> None:
    info = os.lstat(path)
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise Unsafe(path)


def _open_root(source: Source) -> _Folder:
    _same_as_written(source.path)
    _check_folder(source.path)
    if not HANDLES:
        return _Folder(source.path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    return _Folder(source.path, os.open(source.path, flags))


def _open_child(parent: _Folder, name: str) -> _Folder:
    path = os.path.join(parent.path, name)
    if parent.fd is None:
        _check_folder(path)
        _same_as_written(path)
        return _Folder(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    return _Folder(path, os.open(name, flags, dir_fd=parent.fd))


def _list(folder: _Folder) -> list[tuple[str, bool]]:
    """The names in a folder, and whether each is a folder (links never count as one)."""
    with os.scandir(folder.fd if folder.fd is not None else folder.path) as listing:
        return sorted((e.name, e.is_dir(follow_symlinks=False)) for e in listing)


def _read_child(parent: _Folder, name: str) -> tuple[bytes | None, float]:
    """A plain file with exactly one name, or Unsafe; and when it last changed.

    The bytes are None when the file is too large.
    """
    if parent.fd is not None:
        before = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise Unsafe(name)  # looked at, never opened
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(name, flags, dir_fd=parent.fd)
    else:
        path = os.path.join(parent.path, name)
        before = os.lstat(path)
        if is_link(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise Unsafe(path)
        _same_as_written(path)
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)
                             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise Unsafe(name)  # a hard link is the same file under another, allowed name
        if before is not None and (not opened.st_ino or (opened.st_dev, opened.st_ino)
                                   != (before.st_dev, before.st_ino)):
            raise Unsafe(name)
        data = stream.read(MAX_FILE_BYTES + 1)
    return (None if len(data) > MAX_FILE_BYTES else data), opened.st_mtime


# ----- files ------------------------------------------------------------------------

def read_file(rule: Rule, scope: CallScope, mode: Mode, path: str) -> Reading:
    """The usable passages of one file, opened from its outermost source root down."""
    where = _path_label(rule, path)
    verdict = _every_step_allowed(rule, scope, mode, path)
    if not verdict.allowed:
        return _held(where, verdict.held or Held.ERROR)
    folders: list[_Folder] = []
    try:
        source, rel = containing_sources(rule, path)[0]
        if not rel:
            return _held(where, Held.UNSAFE_PATH)  # a root is a folder, not a file
        folders.append(_open_root(source))
        for name in rel[:-1]:
            folders.append(_open_child(folders[-1], name))
        return _read_in(rule, scope, folders[-1], rel[-1], path)
    except (Unsafe, OSError) as error:
        return _held(where, _disk_reason(error))
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return _held(where, Held.ERROR)
    finally:
        for folder in reversed(folders):
            folder.close()


def _every_step_allowed(rule: Rule, scope: CallScope, mode: Mode, path: str) -> Verdict:
    """The same check a walk makes, for the root and every folder on the way to the file.

    So a direct read can never reach what a walk would not list.
    """
    try:
        matches = containing_sources(rule, path)
        if not matches:
            return Verdict(Held.OUTSIDE_SOURCES)
        verdict = allowed_path(rule, scope, mode, path)  # the path exactly as asked for, first
        if not verdict.allowed:
            return verdict
        source, rel = matches[0]  # the outermost root
        step = source.path
        for name in ["", *rel]:
            # Joined by hand: os.path.join would drop parts on Windows ("C:plan.md").
            if name:
                step = step + name if step.endswith(("/", "\\")) else f"{step}{os.sep}{name}"
            verdict = allowed_path(rule, scope, mode, step)
            if not verdict.allowed:
                return verdict
        return verdict
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return Verdict(Held.ERROR)


def _disk_reason(error: Exception) -> Held:
    if isinstance(error, Unsafe) or getattr(error, "errno", None) in _LINK_ERRORS:
        return Held.UNSAFE_PATH
    return Held.UNREADABLE


def _read_in(rule: Rule, scope: CallScope, folder: _Folder, name: str, path: str) -> Reading:
    """One file in an opened folder, after its path was allowed."""
    where = _path_label(rule, path)
    if os.path.splitext(fold(name))[1] not in TEXT_SUFFIXES:
        return _held(where, Held.NOT_TEXT)
    try:
        data, changed = _read_child(folder, name)
        if data is None:
            return _held(where, Held.TOO_LARGE)
        text = data.decode("utf-8-sig")
    except (Unsafe, OSError) as error:
        return _held(where, _disk_reason(error))
    except UnicodeDecodeError:
        return _held(where, Held.UNREADABLE)
    if re.search(r"(?im)^[ \t]*type:[ \t]*call-note[ \t]*\r?$", text):
        return _held(where, Held.INBOX)
    reading = _check_passages(rule, scope, path, where, text)
    return replace(reading, changed=changed) if reading.passages else reading


def _check_passages(rule: Rule, scope: CallScope, shown: str, where: str,
                    text: str) -> Reading:
    """Passage by passage, after the checks that hold all of it.

    The whole text is held for a NUL character, a no-calls tag, a passage too long to check,
    a sure sign of a secret anywhere (its value can be in any passage near it), or another
    client anywhere (in any way the text can read, so no other reason can mask it).
    """
    try:
        if "\x00" in text:  # not plain text, or text in another encoding read wrongly
            return _held(where, Held.UNREADABLE)
        passages = _passages(text)
        if any(len(p) > MAX_PASSAGE_CHARS for p in passages):  # unchecked text guards nothing
            return _held(where, Held.TOO_LARGE)
        if any(has_no_calls_tag(part) for part in (text, *passages)):
            return _held(where, Held.NO_CALLS_TAG)
        if has_strong_credential(text) or any(has_strong_credential(p) for p in passages):
            return _held(where, Held.CREDENTIALS)
        if any(mentions_other_client(rule, scope, t) for t in readings(text)):
            return _held(where, Held.OTHER_CLIENT)
        # Health, money or another client anywhere holds the whole text, like a sure sign of a
        # secret: a word can label a value in the next passage, and a number can be split. Each
        # is asked on its own, so no weaker reason in the same passage can hide it.
        for part in (*passages, "\n".join(passages)):
            private = private_reason(rule, scope, part)
            if private is not None:
                return _held(where, private)
        reasons = [held_in_text(rule, scope, p) for p in passages]
        kept = tuple(p for p, reason in zip(passages, reasons) if reason is None)
        held = tuple(HeldBack(f"{where}, passage {number}", reason)
                     for number, reason in enumerate(reasons, start=1) if reason is not None)
        return Reading(shown if kept else where, kept, held)
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return _held(where, Held.ERROR)


def _passages(text: str) -> list[str]:
    """Blank-line separated passages, after every kind of line break is made one kind."""
    lines = _LINE_BREAKS.sub("\n", text)
    return [p.strip() for p in _PASSAGE_BREAK.split(lines) if p.strip()]


# ----- whole folders ----------------------------------------------------------------

def walk_source(rule: Rule, scope: CallScope, mode: Mode, source_id: str,
                cancelled: Callable[[], bool] = lambda: False) -> Iterator[Reading]:
    """Every file of a folder source that the rule lets through, and why others were not.

    A folder that is held back is not even listed, so nothing inside it is read. When
    cancelled() turns true, the walk stops before the next listing or file.
    """
    source = rule.source(source_id) if isinstance(source_id, str) else None
    if source is None or source.kind is not Kind.FOLDER:
        yield _held(label("outside", str(source_id)), Held.OUTSIDE_SOURCES)
        return
    where = label(source.id, source.path)
    verdict = source_verdict(source, scope, mode)
    if verdict.allowed:  # the root itself, inside any other source that holds it
        verdict = _every_step_allowed(rule, scope, mode, source.path)
    if not verdict.allowed:
        yield _held(where, verdict.held or Held.ERROR)
        return
    try:
        root = _open_root(source)
    except (Unsafe, OSError) as error:
        yield _held(where, _disk_reason(error))
        return
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        yield _held(where, Held.ERROR)
        return
    try:
        yield from _walk(rule, scope, mode, root, [0], cancelled)
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        yield _held(where, Held.ERROR)
    finally:
        root.close()


def _walk(rule: Rule, scope: CallScope, mode: Mode, folder: _Folder,
          counted: list[int], cancelled: Callable[[], bool]) -> Iterator[Reading]:
    if cancelled():
        return
    try:
        entries = _list(folder)
    except OSError:
        yield _held(_path_label(rule, folder.path), Held.UNREADABLE)
        return
    for name, is_folder in entries:
        if cancelled():
            return
        counted[0] += 1
        path = os.path.join(folder.path, name)
        if counted[0] > MAX_ENTRIES_PER_SOURCE:
            yield _held(_path_label(rule, folder.path), Held.TOO_LARGE)
            return
        verdict: Verdict = allowed_path(rule, scope, mode, path)
        if not verdict.allowed:
            yield _held(_path_label(rule, path), verdict.held or Held.ERROR)
        elif is_folder:
            yield from _walk_child(rule, scope, mode, folder, name, counted, cancelled)
        else:
            yield _read_in(rule, scope, folder, name, path)


def _walk_child(rule: Rule, scope: CallScope, mode: Mode, parent: _Folder, name: str,
                counted: list[int], cancelled: Callable[[], bool]) -> Iterator[Reading]:
    path = os.path.join(parent.path, name)
    try:
        child = _open_child(parent, name)
    except (Unsafe, OSError) as error:
        yield _held(_path_label(rule, path), _disk_reason(error))
        return
    try:
        yield from _walk(rule, scope, mode, child, counted, cancelled)
    finally:
        child.close()


# ----- tracker items ----------------------------------------------------------------

def read_item(rule: Rule, scope: CallScope, mode: Mode, item: TrackerItem) -> Reading:
    """A ticket. Its title counts as a passage that must pass, or the whole ticket goes."""
    where = _item_label(rule, item)
    try:
        held = _item_held(rule, scope, mode, item)
        if held is not None:
            return _held(where, held)
        # The title is the first passage, so a password next to it holds it too.
        title = " ".join(item.title.split())  # one passage, however it was written
        if item.raw:  # anything held in the stored form holds the whole ticket
            raw = _check_passages(rule, scope, item.key, where,
                                  f"{title}\n\n{item.raw}" if title else item.raw)
            if raw.held_back:
                return _held(where, raw.held_back[0].held)
        text = f"{title}\n\n{item.text}" if title else item.text
        return _check_passages(rule, scope, item.key, where, text)
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return _held(where, Held.ERROR)


def _item_held(rule: Rule, scope: CallScope, mode: Mode, item: TrackerItem) -> Held | None:
    if not _well_formed(item):
        return Held.UNREADABLE
    source = rule.source(item.source_id)
    if source is None or source.kind is not Kind.TRACKER:
        return Held.OUTSIDE_SOURCES
    key_project = item.key.split("-")[0]
    claimed = {fold(item.project), fold(source.project), fold(key_project)}
    if claimed & rule.never_trackers:
        return Held.PRIVATE_TODOS
    # _well_formed made the project and key plain ASCII, so these patterns mean what they say.
    if (len(claimed) != 1
            or not re.fullmatch(rf"{re.escape(item.project)}-[0-9]{{1,9}}", item.key, re.I)):
        return Held.OUTSIDE_SOURCES  # an item must agree with its source about who it is
    verdict = source_verdict(source, scope, mode)
    if not verdict.allowed:
        return verdict.held or Held.ERROR
    if any(has_no_calls_tag(text) for text in (*item.labels, item.title)):
        return Held.NO_CALLS_TAG
    for text in (item.title, *item.labels):  # titles and labels show on screen
        held = held_in_text(rule, scope, text)
        if held is not None:
            return held
    return None


def _well_formed(item: TrackerItem) -> bool:
    texts = (item.source_id, item.project, item.key, item.title, item.text, item.raw)
    if not (all(isinstance(t, str) for t in texts) and isinstance(item.labels, tuple)
            and all(isinstance(t, str) for t in item.labels)):
        return False
    short = len(item.title) <= MAX_TITLE_CHARS and len(item.labels) <= MAX_LABELS and all(
        len(t) <= MAX_TITLE_CHARS for t in item.labels)
    plain = all("\x00" not in t for t in (*texts, *item.labels))
    return short and plain and item.key.isascii() and item.project.isascii()
