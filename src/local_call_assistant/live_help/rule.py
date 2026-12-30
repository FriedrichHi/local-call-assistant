"""What live help may read, decided before anything is opened.

The rule (decided 24 December 2026):

- Never read: passwords and keys, the journal, health, finances, the inbox, raw notes and
  the private to-dos. No button and no setting opens these, not even for one call.
- During a call for a client, everything about every other client is hidden. A source with
  no client label counts as another client's.
- Ask reads only the sources picked for the call. Search everything reads every source
  that is the user's own or this client's, and the never-list still holds.

It fails closed: whatever cannot be shown to be allowed is held back. An unknown source,
an unreadable settings file, an odd path or an error inside a check all mean "no".

The settings file lives on the laptop, never in this repository. Its format is in
docs/live-help-rule.md.
"""

from __future__ import annotations

import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any

MINE = "mine"  # the label of the user's own material
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
PROJECT_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]{0,9}")
MIN_CLIENT_NAME_LENGTH = 3  # names match at the start of words, so not too short
# The user's private to-dos are a tracker project of their own. It can never be read.
BUILT_IN_NEVER_TRACKERS = frozenset({"me"})


class RuleError(ValueError):
    """The settings cannot be trusted. Nothing may be read until they are fixed."""


class Held(Enum):
    """Why something was held back. The value is what the review page shows."""

    CREDENTIALS = "looked like a password or key"
    JOURNAL = "journal"
    HEALTH = "health"
    FINANCE = "finances"
    INBOX = "inbox"
    RAW_NOTES = "raw notes"
    PRIVATE_TODOS = "private to-dos"
    NEVER_LISTED = "on the never-list in the settings"
    NO_CALLS_TAG = "marked no-calls"
    OTHER_CLIENT = "another client's"
    UNLABELLED = "source has no client label"
    NOT_PICKED = "not in the package for this call"
    OUTSIDE_SOURCES = "not in any source"
    UNSAFE_PATH = "unsafe path"
    NOT_TEXT = "not a text file"
    TOO_LARGE = "too large"
    UNREADABLE = "could not be read"
    ERROR = "check failed"


class Mode(Enum):
    ASK = "ask"  # the package picked before the call
    EVERYTHING = "everything"  # the "Search everything" button


class Kind(Enum):
    FILE = "file"
    FOLDER = "folder"
    TRACKER = "tracker"


@dataclass(frozen=True)
class Client:
    id: str
    names: tuple[str, ...]  # every name the client goes by, matched in paths and text
    send: bool = False  # may its material go to Claude? Check the contract first.
    remove_names: bool | None = None


@dataclass(frozen=True)
class Source:
    id: str
    kind: Kind
    client: str | None  # MINE, a client id, or None when not labelled yet
    path: str = ""  # folder sources: the absolute root
    project: str = ""  # tracker sources: the project key, for example "SSG"
    never: tuple[tuple[str, ...], ...] = ()  # folders inside the root, as path parts
    removed_for: str | None = None  # in-memory block, distinct from an unlabelled saved row


@dataclass(frozen=True)
class Rule:
    clients: tuple[Client, ...]
    sources: tuple[Source, ...]
    never_trackers: frozenset[str]
    inbox: Path | None = None

    def client(self, client_id: str) -> Client | None:
        return next((c for c in self.clients if c.id == client_id), None)

    def source(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)


@dataclass(frozen=True)
class CallScope:
    """Who the call is with, and which sources were picked for its package."""

    client: str  # MINE for a call that is not for a client
    package: frozenset[str]


@dataclass(frozen=True)
class Verdict:
    held: Held | None  # None means allowed

    @property
    def allowed(self) -> bool:
        return self.held is None


ALLOWED = Verdict(None)


# ----- the settings file ----------------------------------------------------------

def load_rule(path: Path, inbox: Path | None = None) -> Rule:
    """Read the settings. Anything missing, unknown or malformed raises RuleError."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # ValueError: not text, not TOML, or no possible path
        raise RuleError(f"cannot read the live-help settings: {type(error).__name__}") from None
    return replace(parse_rule(data), inbox=inbox.resolve() if inbox else None)


def parse_rule(data: dict[str, Any]) -> Rule:
    _only_keys(data, {"clients", "sources", "never_trackers"}, "settings")
    clients = tuple(_parse_client(c) for c in _list(data, "clients"))
    _unique([c.id for c in clients], "client id")
    if MINE in {c.id for c in clients}:
        raise RuleError(f"'{MINE}' is reserved and cannot be a client id")
    known = {c.id for c in clients} | {MINE}
    sources = tuple(_parse_source(s, known) for s in _list(data, "sources"))
    _unique([s.id for s in sources], "source id")
    projects = [s.project.casefold() for s in sources if s.kind is Kind.TRACKER]
    _unique(projects, "tracker project")
    extra = [_project(t).casefold() for t in _list(data, "never_trackers")]
    return Rule(clients, sources, BUILT_IN_NEVER_TRACKERS | frozenset(extra))


def _parse_client(item: Any) -> Client:
    entry = _table(item, "client")
    _only_keys(entry, {"id", "names", "send", "remove_names"}, "client")
    names = tuple(_text(n, "client name") for n in _list(entry, "names"))
    if not names or any(sum(ch.isalpha() for ch in client_name_key(n)) < MIN_CLIENT_NAME_LENGTH
                        for n in names):
        raise RuleError("every client needs names of at least three letters")
    send = entry.get("send", False)
    if not isinstance(send, bool):
        raise RuleError("client 'send' must be true or false")
    if type(entry.get("remove_names", True)) is not bool:
        raise RuleError("client 'remove_names' must be true or false")
    return Client(_id(entry), names, send, entry.get("remove_names"))


def _parse_source(item: Any, known_clients: set[str]) -> Source:
    entry = _table(item, "source")
    _only_keys(entry, {"id", "kind", "client", "path", "project", "never"}, "source")
    try:
        kind = Kind(entry.get("kind"))
    except ValueError:
        raise RuleError("source 'kind' must be 'folder', 'file' or 'tracker'") from None
    client = entry.get("client")
    if client is not None and (not isinstance(client, str) or client not in known_clients):
        raise RuleError("a source names a client that is not in the settings")
    if kind is Kind.FILE:
        if "project" in entry or "never" in entry:
            raise RuleError("a file source takes only a path")
        path = _root(entry.get("path"))
        if path.endswith(("/", "\\")):
            raise RuleError("a file source needs a file name")
        return Source(_id(entry), kind, client, path=path)
    if kind is Kind.FOLDER:
        path = _root(entry.get("path"))
        if "project" in entry:
            raise RuleError("a folder source takes a 'path', not a project")
        never = tuple(_relative_parts(_text(n, "never entry")) for n in _list(entry, "never"))
        return Source(_id(entry), kind, client, path=path, never=never)
    project = _project(entry.get("project"))
    if "path" in entry or "never" in entry:
        raise RuleError("a tracker source takes a 'project', not a path")
    return Source(_id(entry), kind, client, project=project)


def _root(value: Any) -> str:
    """A source root: a plain local path, and itself outside the never-list."""
    path = _text(value, "folder path")
    if not is_plain_absolute(path):
        raise RuleError("a folder source needs a plain, local, absolute path")
    parts = native_parts(path)
    names = parts[1:] if WINDOWS else parts  # the drive letter is not a name
    # This also refuses "..", and a backslash in a Linux path.
    if any(held_by_name(p) is not None for p in names):
        raise RuleError("a folder source lies in a folder on the never-list, or is odd")
    return path


def _project(value: Any) -> str:
    project = _text(value, "tracker project")
    if not PROJECT_PATTERN.fullmatch(project):
        raise RuleError("tracker projects are keys like 'SSG': letters and digits only")
    return project


def _id(entry: dict[str, Any]) -> str:
    value = entry.get("id")
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise RuleError("ids are lower-case letters, digits and dashes")
    return value


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise RuleError(f"{what} must be a non-empty text")
    return value


def _list(entry: dict[str, Any], key: str) -> list[Any]:
    value = entry.get(key, [])
    if not isinstance(value, list):
        raise RuleError(f"'{key}' must be a list")
    return value


def _table(item: Any, what: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise RuleError(f"each {what} must be a table")
    return item


def _only_keys(entry: dict[str, Any], allowed: set[str], what: str) -> None:
    unknown = set(entry) - allowed
    if unknown:
        raise RuleError(f"unknown {what} keys: {', '.join(sorted(unknown))}")


def _unique(values: list[str], what: str) -> None:
    if len(values) != len(set(values)):
        raise RuleError(f"each {what} may appear only once")


def _relative_parts(text: str) -> tuple[str, ...]:
    parts = tuple(part_key(p) for p in split_parts(text))
    if not parts or any(p in {"", ".", ".."} for p in parts) or re.match(r"[\\/]|[A-Za-z]:", text):
        raise RuleError("never entries are folders inside the source, like 'notes/old'")
    return parts


# ----- names and paths ------------------------------------------------------------

WINDOWS = os.name == "nt"
_INVISIBLE = re.compile(r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f"
                        r"\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]")


_LINE_BREAKS = re.compile(r"\r\n|[\r\x0b\x0c\x85\u2028\u2029]")
# Start only once per run, including long padding inside an exported field.
_TRAILING_SPACE = re.compile(r"(?<![ \t\u00a0])[ \t\u00a0]+(?=\n|\Z)")


def clean(text: str) -> str:
    """One form for look-alike characters, line breaks, and no invisible characters."""
    text = _LINE_BREAKS.sub("\n", unicodedata.normalize("NFKC", text))
    text = _TRAILING_SPACE.sub("", text)  # "Password      " still ends on "Password"
    if text.isascii():  # none of the invisible characters are ASCII
        return text
    text = "".join(ch for ch in text if ch < "\x80" or unicodedata.category(ch) != "Cf")
    return _INVISIBLE.sub("", text)


def fold(text: str) -> str:
    """Compare loosely: as clean(), and without case."""
    return clean(text).casefold()


def split_parts(path: str) -> list[str]:
    """Both separators, for the folder names written in the settings."""
    return [p for p in re.split(r"[\\/]+", path) if p]


def native_parts(path: str, windows: bool = WINDOWS) -> list[str]:
    """A path's parts as this system reads it: on Linux a backslash is part of a name."""
    return [p for p in re.split(r"[\\/]+" if windows else r"/+", path) if p]


def is_plain_absolute(path: str, windows: bool = WINDOWS) -> bool:
    """A local absolute path: no network share, no device path, no drive-relative path."""
    if "\x00" in path or re.match(r"[\\/]{2}", path):
        return False
    if windows:
        return bool(re.match(r"[A-Za-z]:[\\/]", path))
    return path.startswith("/")


# A leading "10-", "00_" or "3 " is how wikis sort folders; Windows ignores trailing dots.
# Dates before or after a name: "2026-12-24-journal", "journal-2026-12-24", "2026 raw notes".
# Numbers before or after a name, as sort numbers and dates are written: "10-journal",
# "1. journal", "2026-12-24-journal", "Journal 24.12.2026", "20261224-journal".
_DATE_PREFIX = re.compile(r"^[0-9][0-9._ -]*[._ -]+(?=[^0-9._ -])")
# Sort numbers and dates in front, ending at the last separator after a number, so that what
# follows keeps its own punctuation: "10-.ssh", "10_.ssh", "10 - .ssh", "2026_12_24_id_rsa",
# "10-_netrc", "1. id_rsa".
# Two readings, since "_" can separate a number ("10_id_rsa") or start a name ("10 _netrc").
_NUMBER_PREFIX = re.compile(r"^(?:[0-9]+(?:\s*[-_]+\s*|\s+|\.(?=[0-9])|\.\s+))+")
_NUMBER_PREFIX_KEEP_UNDERSCORE = re.compile(r"^(?:[0-9]+(?:\s*-+\s*|\s+|\.(?=[0-9])|\.\s+))+")
_NUMBER_SUFFIX = re.compile(r"(?:\s*[-_ ]+[0-9][0-9._ -]*)$")  # "-2026", "_24-12-2026"
_DATE_SUFFIX = re.compile(r"(?<=[^0-9._ -])[._ -]+[0-9][0-9._ -]*$")
_WINDOWS_DEVICES = re.compile(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])")


def part_key(part: str) -> str:
    """A name as Windows and the never-list compare it: folded, no trailing dots or spaces."""
    return fold(part).rstrip(". ")


def name_key(part: str) -> str:
    key = part_key(part).strip()
    key = _DATE_PREFIX.sub("", key).strip()
    key = _DATE_SUFFIX.sub("", key).strip()
    return re.sub(r"[-_ ]+", " ", key).strip()  # "daily_notes", "daily-notes", "daily notes"


_NEVER_NAMES: dict[Held, frozenset[str]] = {
    Held.JOURNAL: frozenset({"journal", "journals", "tagebuch", "diary", "diaries", "daily",
                             "dailies", "daily notes", "diário", "diario"}),
    Held.HEALTH: frozenset({"health", "gesundheit", "medical", "medizin", "saude", "saúde"}),
    Held.FINANCE: frozenset({"finance", "finances", "finanzen", "money", "geld", "bank",
                             "banking", "tax", "taxes", "steuer", "steuern", "finanças",
                             "financas"}),
    Held.INBOX: frozenset({"inbox", "eingang", "posteingang"}),
    Held.RAW_NOTES: frozenset({"raw", "raw notes"}),
    Held.PRIVATE_TODOS: frozenset({"todo", "todos", "to do", "to dos"}),
}
_CREDENTIAL_FOLDERS = frozenset({".ssh", ".git", ".gnupg", ".aws", ".azure", ".kube",
                                 ".docker", ".password-store", ".config", "secrets",
                                 "credentials", "keys"})
_CREDENTIAL_NAMES = frozenset({".env", ".netrc", "_netrc", "netrc", ".pgpass", ".git-credentials",
                               ".npmrc", ".pypirc", ".htpasswd", "auth.json",
                               "authorized_keys"})
_CREDENTIAL_PREFIXES = (".env.", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")
_CREDENTIAL_SUFFIXES = (".env", ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore",
                        ".kdbx", ".kdb", ".1pux", ".opvault", ".ppk", ".asc", ".gpg",
                        ".age")
_CREDENTIAL_WORDS = ("secret", "credential", "token", "password", "passwd", "passwort",
                     "kennwort", "apikey", "api_key", "api-key")
TEXT_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".rst", ".adoc", ".org", ".csv", ".tsv",
                           ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".yaml",
                           ".yml", ".toml", ".ini", ".cfg", ".html", ".css", ".scss",
                           ".php", ".go", ".rs", ".java", ".kt", ".rb", ".sh", ".ps1",
                           ".sql"})


def held_by_name(part: str) -> Held | None:
    """The never-list, applied to one folder or file name, in every spelling of it."""
    name = part_key(part)
    if _odd_name(part, name):
        return Held.UNSAFE_PATH
    keys = _name_variants(name)
    if any(_is_credential_name(key) for key in keys):
        return Held.CREDENTIALS
    for held, names in _NEVER_NAMES.items():
        if keys & names:
            return held
    return None


def _odd_name(part: str, name: str) -> bool:
    """Names that Windows or the never-list could read in two ways are refused."""
    if not name or name in {".", ".."} or any(ch in part for ch in ":\\\x00"):
        return True
    if part != part.rstrip(". "):  # Windows drops a trailing dot or space: two names, one folder
        return True
    if any("\ud800" <= ch <= "\udfff" for ch in part):  # bytes that are not text
        return True
    if _WINDOWS_DEVICES.fullmatch(name.split(".")[0].strip()):
        return True
    if WINDOWS and re.search(r"~\d", name):  # a short name such as JOURNA~1
        return True
    # A letter from another script can pass for a Latin one: "jоurnal" with a Cyrillic o.
    return any(unicodedata.category(ch).startswith("L") and "LATIN" not in
               unicodedata.name(ch, "") for ch in name)


def _name_variants(name: str) -> set[str]:
    """The name, without its sort number, and every way of cutting it at a dot.

    "1. journal.2026.md" gives "journal"; "server.key.bak.txt" gives "server.key".
    """
    variants: set[str] = set()
    pieces = name.split(".")
    for start in range(len(pieces)):  # "backup.auth.json" holds "auth.json"
        for end in range(start + 1, len(pieces) + 1):
            variants.add(".".join(pieces[start:end]))
    # "notes.health.md" names health too, and so does ".health". Credential names keep their
    # punctuation, so a sort number is also taken off alone: "10-.ssh", "10-id_rsa".
    numbered = {cut for v in variants
                for prefix in (_NUMBER_PREFIX, _NUMBER_PREFIX_KEEP_UNDERSCORE)
                for cut in (prefix.sub("", v.strip()),
                            _NUMBER_SUFFIX.sub("", prefix.sub("", v.strip())))}
    return ({v.strip() for v in variants if v.strip()} | numbered
            | {name_key(v) for v in variants})


def _is_credential_name(name: str) -> bool:
    return (name in _CREDENTIAL_NAMES or name in _CREDENTIAL_FOLDERS
            or name.startswith(_CREDENTIAL_PREFIXES) or name.endswith(_CREDENTIAL_SUFFIXES)
            or any(word in name for word in _CREDENTIAL_WORDS))


def client_name_key(name: str) -> str:
    """A client name as it is matched: folded, invisible characters gone, spaces single."""
    return " ".join(fold(name).split())


def mentions_other_client(rule: Rule, scope: CallScope, text: str) -> bool:
    """Any name of any client other than this call's, at the start of a word.

    Underscores count as a break, and endings are allowed: "Kellerhof_budget" and
    "Kellerhofs" both name Kellerhof.
    """
    folded = " ".join(fold(text).split())  # any run of spaces or line breaks is one space
    for client in rule.clients:
        if client.id == scope.client:
            continue
        for name in client.names:
            if re.search(rf"(?<![^\W_]){re.escape(client_name_key(name))}", folded):
                return True
    return False


# ----- sources and scope ----------------------------------------------------------

def call_scope(rule: Rule, client: str, package: set[str] | frozenset[str]) -> CallScope:
    """The scope of one call. A package source of another client is refused outright."""
    if client != MINE and rule.client(client) is None:
        raise RuleError("the call's client is not in the settings")
    for source_id in package:
        source = rule.source(source_id)
        if source is None or source.client not in {MINE, client}:
            raise RuleError("the package holds a source that is not this call's")
    return CallScope(client, frozenset(package))


def source_verdict(source: Source, scope: CallScope, mode: Mode) -> Verdict:
    if source.client is None:
        return Verdict(Held.UNLABELLED)
    if source.client not in {MINE, scope.client}:
        return Verdict(Held.OTHER_CLIENT)
    if mode is Mode.ASK and source.id not in scope.package:
        return Verdict(Held.NOT_PICKED)
    if mode not in (Mode.ASK, Mode.EVERYTHING):
        return Verdict(Held.ERROR)
    return ALLOWED


def may_send(rule: Rule, source: Source) -> bool:
    """May passages from this source go to Claude at all, once they are allowed?"""
    if source.client == MINE:
        return True
    client = rule.client(source.client) if source.client else None
    return client is not None and client.send


def relative_parts(source: Source, path: str) -> list[str] | None:
    """The parts of a path below or at the source root, or None when it is elsewhere.

    The comparison is the system's own: exact on Linux, without case on Windows.
    """
    if not is_plain_absolute(path):
        return None
    root, parts = native_parts(source.path), native_parts(path)
    if any(p in {".", ".."} for p in parts) or len(parts) < len(root):
        return None
    same = (lambda a, b: a.upper() == b.upper()) if WINDOWS else (lambda a, b: a == b)
    if not all(same(a, b) for a, b in zip(root, parts)):
        return None
    return parts[len(root):]


def containing_sources(rule: Rule, path: str) -> list[tuple[Source, list[str]]]:
    """Containing folders and exact file matches, outermost first."""
    found = [(s, relative_parts(s, path)) for s in rule.sources if s.kind is Kind.FOLDER]
    found.extend((s, []) for s in rule.sources
                 if s.kind is Kind.FILE and relative_parts(s, path) == [])
    return sorted(((s, rel) for s, rel in found if rel is not None), key=lambda m: -len(m[1]))


def path_verdict(rule: Rule, scope: CallScope, mode: Mode, path: str) -> Verdict:
    """Everything that can be decided from the path alone, before it is opened or listed.

    Every source the path lies in must allow it, so a source inside another can only
    narrow what the outer one allows.
    """
    try:
        if rule.inbox is not None and Path(path).is_relative_to(rule.inbox):
            return Verdict(Held.INBOX)
        matches = containing_sources(rule, path)
        if not matches:
            return Verdict(Held.OUTSIDE_SOURCES)
        for source, rel in matches:
            verdict = _parts_verdict(source, scope, mode, rel)
            if not verdict.allowed:
                return verdict
        if mentions_other_client(rule, scope, " ".join(native_parts(path))):
            return Verdict(Held.OTHER_CLIENT)
        return ALLOWED
    except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
        return Verdict(Held.ERROR)


def _parts_verdict(source: Source, scope: CallScope, mode: Mode, rel: list[str]) -> Verdict:
    verdict = source_verdict(source, scope, mode)
    if not verdict.allowed:
        return verdict
    for part in rel:
        held = held_by_name(part)
        if held is not None:
            return Verdict(held)
    keys = tuple(part_key(p) for p in rel)
    if any(keys[:len(never)] == never for never in source.never):
        return Verdict(Held.NEVER_LISTED)
    return ALLOWED
