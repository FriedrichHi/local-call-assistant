"""The package for one call: what Ask may search, collected and reviewed before the call.

The user picks the client and the sources. Everything is read through the reader, so the
rule decides what comes in: the never-list, other clients and every check on the text.
The review page then lists each page and ticket with its size and date, and how much was
held back and why. Unticked pages stay out. Only after Start is anything searchable.

The package lives in memory only. It is never written to disk, so ending it (Stop, a new
package, closing the page server, or MAX_AGE_SECONDS) leaves nothing behind to delete.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from local_call_assistant.live_help import reader
from local_call_assistant.live_help.reader import (HeldBack, Reading, TrackerItem, label,
                                                   read_item, walk_source)
from local_call_assistant.live_help.content import held_in_name
from local_call_assistant.live_help.rule import (MINE, CallScope, Held, Kind, Mode, Rule, Source,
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
    path: str = field(default="", repr=False)  # local identity, never serialized
    missing_pages: int = 0
    missing_results: int = 0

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

    limit: str = ""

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
            "documents": [{"id": d.id, "source": self.name(d.source_id), "ticket": not d.path, "where": d.where,
                           "title": d.title, "changed": d.changed, "size": d.size,
                           "passages": len(d.passages), "held_passages": d.held_passages,
                           "missing_pages": d.missing_pages,
                           "missing_results": d.missing_results,
                           "chosen": d.id not in self.excluded} for d in self.documents],
            "limit": self.limit,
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
          cancelled: Cancelled = _never, mode: Mode = Mode.ASK, *,
          existing: Package | None = None, manual: set[str] | None = None,
          recordings: Path | None = None) -> Package:
    """Read every picked source through the rule. Errors in one source do not stop the rest.

    PackingEnded when the package is ended meanwhile; it is checked between pages.
    """
    if recordings:
        # A previously configured parent may also hold useful sibling folders.
        # An unlabelled root denies only the recording tree, before it is listed.
        blocked = Source("!recordings", Kind.FOLDER, None, path=str(recordings))
        rule = replace(rule, sources=(*rule.sources, blocked))
    documents: list[Document] = []
    held: list[HeldBack] = []
    held_passages: list[HeldBack] = []
    problems: list[str] = []
    previous = existing.documents if existing else ()
    seen = {os.path.normcase(d.path) for d in previous if d.path}
    passages = sum(len(d.passages) for d in previous)
    checked = 0
    limit = ""
    oversized = oversized_document = False

    def full() -> bool:
        return (len(documents) + len(previous) >= MAX_DOCUMENTS
                or passages >= MAX_PASSAGES)

    def stop() -> bool:
        return cancelled() or full()

    for source_id in sorted(scope.package):
        if cancelled():
            raise PackingEnded()
        if full():
            break
        source = rule.source(source_id)
        if source is None:  # call_scope refuses this already; checked again, failing closed
            held.append(HeldBack(label("outside", source_id), Held.OUTSIDE_SOURCES))
            continue
        try:
            # A hand-picked folder may itself be inside a saved source. Authorize
            # those ancestors only for this walk, never walk them separately.
            reading_scope = scope
            picked = manual is not None and source.id in manual
            if source.kind is Kind.FILE or picked:
                parents = {s.id for s, _ in containing_sources(rule, source.path)
                           if s.client in {MINE, scope.client}}
                reading_scope = CallScope(scope.client, scope.package | parents)
            readings = _readings(rule, reading_scope, source, tickets, stop, mode, picked)
            for reading, changed, title in readings:
                if cancelled():
                    raise PackingEnded()
                if reading.entry_limit:
                    limit = f"Only the first {reader.MAX_ENTRIES_PER_SOURCE:,} entries were checked."
                    continue
                oversized |= reading.byte_limit
                oversized_document |= reading.document_limit
                checked += 1
                progress(checked)
                if reading.held_whole or not reading.passages:
                    held.append(reading.held_back[0] if reading.held_back
                                else HeldBack(label(source.id, reading.where), Held.NOT_TEXT))
                    continue
                where = _where(source, reading.where)
                local = source.kind is not Kind.TRACKER
                key = os.path.normcase(reading.where) if local else "ticket:" + reading.where
                if where is None or key in seen:
                    continue  # a file inside two picked sources is packed once
                seen.add(key)
                if passages + len(reading.passages) > MAX_PASSAGES:
                    passages = MAX_PASSAGES
                    break
                passages += len(reading.passages)
                held_passages.extend(reading.held_back)
                within = (tuple(s.id for s, _ in containing_sources(rule, reading.where))
                          if local else (source.id,))
                documents.append(Document(f"d{len(documents) + 1}", source.id, where,
                                          title or _title(reading, where), changed,
                                          reading.passages, len(reading.held_back),
                                          within or (source.id,), reading.where if local else "",
                                          reading.missing_pages, reading.missing_results))
        except TrackerUnavailable as error:
            problems.append(f"{source_id}: {error}")
        except PackingEnded:
            raise
        except Exception as error:  # noqa: BLE001 - one broken source must not end the package
            problems.append(f"{source_id}: could not be read ({type(error).__name__})")
        if cancelled():
            raise PackingEnded()
    if passages >= MAX_PASSAGES:
        limit = f"The package can hold up to {MAX_PASSAGES:,} passages."
    elif full():
        limit = f"Only the first {MAX_DOCUMENTS:,} usable files were taken in."
    if limit:
        limit = ("This folder is too large. " + limit
                 + " Choose a smaller folder to be sure the right ones are in.")
    if oversized:
        limit += (" " if limit else "") + "Text files larger than 2 MB were skipped."
    if oversized_document:
        limit += (" " if limit else "") + "Documents larger than 25 MB were skipped."
    names = source_names(rule, scope, scope.package)
    problems = [f"{names.get(p.split(':', 1)[0], 'a source')}:{p.split(':', 1)[1]}" for p in problems]
    return Package(scope, tuple(documents), tuple(held), tuple(held_passages), tuple(problems),
                   names, limit=limit)


def _readings(rule: Rule, scope: CallScope, source: Source, tickets: Tickets | None,
              cancelled: Cancelled, mode: Mode, picked: bool) -> Iterator[tuple[Reading, str, str]]:
    """Each reading with its day of change and, for a ticket, its title."""
    if source.kind is not Kind.TRACKER:
        for reading in walk_source(rule, scope, mode, source.id, cancelled, picked=picked):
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
        if cancelled():
            return
        if item.source_id != source.id:  # a ticket must come from the source it was asked for
            raise TrackerUnavailable("the tracker gave a ticket of another source")
        # The title passed the same checks as the ticket, or the ticket is held whole.
        title = " ".join(item.title.split())[:TITLE_CHARS]
        yield read_item(rule, scope, mode, item), item.changed, f"{item.key} {title}".strip()


def _where(source: Source, shown: str) -> str | None:
    if source.kind is Kind.TRACKER:
        return shown
    if source.kind is Kind.FILE:
        return os.path.basename(shown)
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
