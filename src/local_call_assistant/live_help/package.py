"""The package for one call: what Ask may search, collected and reviewed before the call.

The user picks the client and the sources. Everything is read through the reader, so the
rule decides what comes in: the never-list, other clients and every check on the text.
The review page then lists each page and ticket with its size and date, and how much was
held back and why. Unticked pages stay out. Only after Start is anything searchable.

The package lives in memory only. It is never written to disk, so ending it (Stop, a new
package, closing the page server, or MAX_AGE_SECONDS) leaves nothing behind to delete.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone

from local_call_assistant.live_help.reader import (HeldBack, Reading, TrackerItem, label,
                                                   read_item, walk_source)
from local_call_assistant.live_help.content import held_in_name
from local_call_assistant.live_help.rule import (CallScope, Held, Kind, Mode, Rule, Source,
                                                 Verdict, containing_sources, fold,
                                                 held_by_name, relative_parts, source_verdict)
from local_call_assistant.live_help.search import Hit, Index, Passage

MAX_DOCUMENTS = 5_000
MAX_PASSAGES = 100_000
MAX_AGE_SECONDS = 12 * 3600  # a package forgotten after a call ends by itself
TITLE_CHARS = 120

Cancelled = Callable[[], bool]
Tickets = Callable[[Rule, CallScope, Source, Cancelled], Iterable[TrackerItem]]


class TrackerUnavailable(Exception):
    """The tickets of a source could not be read. The text is safe to show."""


class PackingEnded(Exception):
    """The package was ended while it was being made: nothing more is read."""


def _never() -> bool:
    return False


@dataclass(frozen=True)
class Document:
    id: str  # "d1", "d2", ...: what the review page sends back
    source_id: str
    where: str  # a file's path below its source root, with "/"; a ticket's key
    title: str
    changed: str  # the day it last changed, "2026-12-18", or ""
    passages: tuple[str, ...]
    held_passages: int  # passages held back inside it
    # Every configured source the page lies in (a folder can sit inside another): what may be
    # sent is decided by all of them, never by the one it happened to be packed under.
    sources: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        return sum(len(p) for p in self.passages)


@dataclass
class Package:
    scope: CallScope
    documents: tuple[Document, ...]
    held: tuple[HeldBack, ...]  # whole pages, tickets and folders held, under opaque labels
    held_passages: tuple[HeldBack, ...] = ()  # single passages held inside packed pages
    problems: tuple[str, ...] = ()  # sources that could not be read at all
    names: dict[str, str] = field(default_factory=dict)  # source id -> the name shown
    built_at: float = field(default_factory=time.monotonic)
    excluded: frozenset[str] = frozenset()

    def choose(self, excluded: Iterable[str]) -> None:
        known = {d.id for d in self.documents}
        self.excluded = frozenset(e for e in excluded if e in known)

    def chosen(self) -> list[Document]:
        return [d for d in self.documents if d.id not in self.excluded]

    def document(self, document_id: str) -> Document | None:
        return next((d for d in self.documents if d.id == document_id), None)

    def review(self) -> dict[str, object]:
        """What the review page shows. Held things by reason and count, never by name."""
        return {
            "client": self.scope.client,
            "documents": [{"id": d.id, "source": self.name(d.source_id), "where": d.where,
                           "title": d.title, "changed": d.changed, "size": d.size,
                           "passages": len(d.passages), "held_passages": d.held_passages,
                           "chosen": d.id not in self.excluded} for d in self.documents],
            "held_whole": len(self.held),
            "held_passages": len(self.held_passages),
            "held_reasons": _reasons(self.held),
            "passage_reasons": _reasons(self.held_passages),
            "problems": list(self.problems),
        }

    def name(self, source_id: str) -> str:
        return self.names.get(source_id, "a source")

    def start(self, cancelled: Cancelled = _never) -> Index:
        """The search index over the chosen pages. Nothing else is searchable.

        PackingEnded when cancelled() turns true while it is built.
        """
        def passages() -> Iterator[Passage]:
            for d in self.chosen():
                if cancelled():
                    raise PackingEnded()
                for number, text in enumerate(d.passages, 1):
                    yield Passage(d.id, number, d.title, text)

        return Index(passages())


def _reasons(held: Iterable[HeldBack]) -> dict[str, int]:
    return dict(Counter(h.held.value for h in held).most_common())


def source_names(rule: Rule, scope: CallScope, source_ids: Iterable[str]) -> dict[str, str]:
    """The name each source is shown by: its id, unless the id itself names another client
    or something on the never-list (ids are free text in the settings). Then a neutral one."""
    names = {}
    for number, source_id in enumerate(sorted(source_ids), start=1):
        try:  # as a file name is checked: "blue-river-archive" reads as "blue river archive"
            hidden = (held_by_name(source_id) is not None
                      or held_in_name(rule, scope, [source_id]) is not None)
        except Exception:  # noqa: BLE001 - a check that breaks must say no, never yes
            hidden = True
        names[source_id] = f"source {number}" if hidden else source_id
    return names


def build(rule: Rule, scope: CallScope, tickets: Tickets | None = None,
          progress: Callable[[int], None] = lambda count: None,
          cancelled: Cancelled = _never, mode: Mode = Mode.ASK) -> Package:
    """Read every picked source through the rule. Errors in one source do not stop the rest.

    PackingEnded when the package is ended meanwhile; it is checked between pages.
    """
    documents: list[Document] = []
    held: list[HeldBack] = []
    held_passages: list[HeldBack] = []
    problems: list[str] = []
    seen: set[str] = set()
    passages = 0
    for source_id in sorted(scope.package):
        if cancelled():
            raise PackingEnded()
        source = rule.source(source_id)
        if source is None:  # call_scope refuses this already; checked again, failing closed
            held.append(HeldBack(label("outside", source_id), Held.OUTSIDE_SOURCES))
            continue
        try:
            readings = _readings(rule, scope, source, tickets, cancelled, mode)
            for reading, changed, title in readings:
                if cancelled():
                    raise PackingEnded()
                if reading.held_whole or not reading.passages:
                    held.extend(reading.held_back)
                    continue
                where = _where(source, reading.where)
                key = f"{source.kind.value}:{reading.where}"
                if where is None or key in seen:
                    continue  # a file inside two picked sources is packed once
                seen.add(key)
                if len(documents) >= MAX_DOCUMENTS or passages + len(reading.passages) > MAX_PASSAGES:
                    held.append(HeldBack(label(source.id, reading.where), Held.TOO_LARGE))
                    continue
                passages += len(reading.passages)
                held_passages.extend(reading.held_back)
                within = (tuple(s.id for s, _ in containing_sources(rule, reading.where))
                          if source.kind is Kind.FOLDER else (source.id,))
                documents.append(Document(f"d{len(documents) + 1}", source.id, where,
                                          title or _title(reading, where), changed,
                                          reading.passages, len(reading.held_back),
                                          within or (source.id,)))
                progress(len(documents))
        except TrackerUnavailable as error:
            problems.append(f"{source_id}: {error}")
        except PackingEnded:
            raise
        except Exception as error:  # noqa: BLE001 - one broken source must not end the package
            problems.append(f"{source_id}: could not be read ({type(error).__name__})")
        if cancelled():
            raise PackingEnded()
    names = source_names(rule, scope, scope.package)
    problems = [f"{names.get(p.split(':', 1)[0], 'a source')}:{p.split(':', 1)[1]}" for p in problems]
    return Package(scope, tuple(documents), tuple(held), tuple(held_passages), tuple(problems),
                   names)


def _readings(rule: Rule, scope: CallScope, source: Source, tickets: Tickets | None,
              cancelled: Cancelled, mode: Mode) -> Iterator[tuple[Reading, str, str]]:
    """Each reading with its day of change and, for a ticket, its title."""
    if source.kind is Kind.FOLDER:
        for reading in walk_source(rule, scope, mode, source.id, cancelled):
            yield reading, _day(reading.changed), ""
        return
    # Asked here too, before any tracker is: the private to-dos are never even requested.
    if fold(source.project) in rule.never_trackers:
        yield Reading(label(source.id, source.project),
                      held_back=(HeldBack(label(source.id, source.project), Held.PRIVATE_TODOS),)), "", ""
        return
    verdict = source_verdict(source, scope, mode)
    if verdict.allowed:  # the project key shows in every ticket number: it must pass too
        named = held_in_name(rule, scope, [source.project])
        verdict = verdict if named is None else Verdict(named)
    if not verdict.allowed:
        held = verdict.held or Held.ERROR
        yield Reading(label(source.id, source.project),
                      held_back=(HeldBack(label(source.id, source.project), held),)), "", ""
        return
    if tickets is None:
        raise TrackerUnavailable("tickets cannot be read: no tracker is set up")
    for item in tickets(rule, scope, source, cancelled):
        if item.source_id != source.id:  # a ticket must come from the source it was asked for
            raise TrackerUnavailable("the tracker gave a ticket of another source")
        # The title passed the same checks as the ticket, or the ticket is held whole.
        title = " ".join(item.title.split())[:TITLE_CHARS]
        yield read_item(rule, scope, mode, item), item.changed, f"{item.key} {title}".strip()


def _where(source: Source, shown: str) -> str | None:
    if source.kind is Kind.TRACKER:
        return shown
    parts = relative_parts(source, shown)
    return "/".join(parts) if parts else None


def _title(reading: Reading, where: str) -> str:
    """A page's first heading, if that passage was let through, else its file name."""
    first = reading.passages[0].splitlines()[0].strip()
    heading = first.lstrip("#").strip() if first.startswith("#") else ""
    return (heading or where.rsplit("/", 1)[-1])[:TITLE_CHARS]


def _day(changed: float | None) -> str:
    if changed is None:
        return ""
    return datetime.fromtimestamp(changed, timezone.utc).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class Found:
    """A search hit with the source and date from the package's own records."""

    document: Document
    hit: Hit
    source: str  # the name the source is shown by

    def shown(self) -> dict[str, object]:
        d = self.document
        return {"document": d.id, "source": self.source, "where": d.where, "title": d.title,
                "changed": d.changed, "passage": self.hit.number, "text": self.hit.text}


def search(package: Package, index: Index, words: str, limit: int = 5) -> list[Found]:
    found = []
    for hit in index.search(words, limit):
        document = package.document(hit.document)
        if document is not None and document.id not in package.excluded:
            found.append(Found(document, hit, package.name(document.source_id)))
    return found
