"""The package as the page uses it: pick, pack, review, start, search, end.

One package at a time, in memory only. Packing runs on its own thread, because tickets
can take minutes; the page asks how far it is. Each package has a generation number, and
every action names the generation it means, so a page that still shows an older package can
never choose, start, search or end the new one. Ending a package also stops its packing:
no file is read and no request is made after that.

The rule's settings are read again for every package, so a change counts from the next one.
Reading sources can contact Plane or cloud storage. Search results are shown on the user's own screen.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from local_call_assistant.live_help import package as packing
from local_call_assistant.live_help.package import (Package, PackingEnded, Tickets,
                                                    TrackerUnavailable)
from local_call_assistant.live_help.rule import (MINE, CallScope, Kind, Mode, Rule, RuleError,
                                                 call_scope, load_rule)
from local_call_assistant.live_help import cards
from local_call_assistant.live_help.rule import may_send
from local_call_assistant.live_help.search import Hit, Index, SearchUnavailable, shorten

MAX_WORDS_CHARS = 2_000
MAX_SOURCES = 50
MAX_TICKED = 5
CHANGED = "the package has changed meanwhile; the page now shows the current one"
ENDED_BY_USER = "The package was ended. Nothing of it is kept."
ENDED_BY_TIME = "The package ended by itself after 12 hours. Nothing of it is kept."

# Run something after so many seconds; returns a way to cancel it.
Later = Callable[[float, Callable[[], None]], Callable[[], None]]


class DeskError(ValueError):
    """A request the desk cannot carry out. The text is safe to show."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class _Packing:
    generation: int
    client: str
    count: int = 0
    stop: threading.Event = field(default_factory=threading.Event)


@dataclass
class _Everything:
    """"Search everything" for the current package: every source of the user's own and of
    this call's client, read through the same rule, no ticks. Shown on screen only."""

    generation: int
    count: int = 0
    stop: threading.Event = field(default_factory=threading.Event)
    package: Package | None = None
    index: Index | None = None
    problem: str = ""


class Desk:
    def __init__(self, rule_file: Path, tickets: Tickets | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 run: Callable[[Callable[[], None]], None] | None = None,
                 later: Later | None = None, *, inbox: Path | None = None) -> None:
        self.inbox = inbox
        self.rule_file, self.tickets, self.clock = rule_file, tickets, clock
        self._run = run or _thread
        self._later = later or _timer
        self._lock = threading.RLock()
        self.on_pack: Callable[[bool | None], None] | None = None
        self.on_drop: Callable[[], None] = _nothing
        self._generation = 0
        self._packing: _Packing | None = None
        self._package: Package | None = None
        self._index: Index | None = None
        self._everything: _Everything | None = None
        self._rule_used: Rule | None = None  # the rule the package was made with
        self._cancel_timer: Callable[[], None] = _nothing
        self._built_at = 0.0
        self._ended = ""  # why the last package ended, shown until the next one

    # ----- reading ---------------------------------------------------------------
    def package_open(self) -> bool:
        with self._lock:
            self._expire()
            return self._packing is not None or self._package is not None

    def remove_names(self, default: bool) -> bool:
        override = self.name_override()
        return default if override is None else override

    def name_override(self) -> bool | None:
        """Return the open package's choice, or None to follow Settings.

        A list edited outside Settings can tighten the package's original choice.
        """
        with self._lock:
            self._expire()
            client = (self._packing.client if self._packing else
                      self._package.scope.client if self._package else MINE)
            if client == MINE:
                return None
            try:
                original = self._rule_used.client(client) if self._rule_used else None
                if original is None or original.remove_names is True:
                    return True
                current = load_rule(self.rule_file).client(client)
            except RuleError:
                return True
            if current is None or current.remove_names is True:
                return True
            # Ignoring a strict default requires an explicit no in both versions.
            if original.remove_names is False and current.remove_names is False:
                return False
            return None

    def list_changed(self) -> None:
        # A stale picker must not pack a source whose path or owner changed under it.
        with self._lock:
            self._generation += 1

    def state(self) -> dict[str, Any]:
        """For the page. While a package exists, other clients are not even listed."""
        with self._lock:
            self._expire()
            if self._packing is not None:
                return {"stage": "packing", "generation": self._packing.generation,
                        "client": self._packing.client, "count": self._packing.count}
            if self._package is not None:
                return {"stage": "searching" if self._index else "review",
                        "generation": self._generation, **self._package.review(),
                        "everything": self._everything_state()}
            ended, generation = self._ended, self._generation
        try:
            rule = self._rule()
        except DeskError as error:
            return {"stage": "settings", "problem": str(error), "ended": ended}
        return {"stage": "pick", "generation": generation,
                "clients": [MINE, *(c.id for c in rule.clients)], "ended": ended}

    def sources(self, client: str) -> dict[str, Any]:
        """The sources a package for this client may hold: the user's own and the client's.

        Only while no package exists, so no other client's sources show during a call.
        """
        with self._lock:
            if self._package is not None or self._packing is not None:
                raise DeskError("end the package first")
        rule = self._rule()
        if client != MINE and rule.client(client) is None:
            raise DeskError("this client is not in the live-help settings", 404)
        picked = [s for s in rule.sources if s.client in {MINE, client}]
        names = packing.source_names(rule, CallScope(client, frozenset()), [s.id for s in picked])
        shown = [{"id": s.id, "name": names[s.id], "kind": s.kind.value, "mine": s.client == MINE}
                 for s in picked]
        return {"client": client, "sources": shown,
                "unlabelled": sum(s.client is None for s in rule.sources)}

    # ----- changing --------------------------------------------------------------
    def pack(self, client: str, source_ids: list[str], generation: int) -> dict[str, Any]:
        """generation: the one the page saw when it was picked, so a stale tab cannot replace
        a package that was made meanwhile."""
        if not source_ids or len(source_ids) > MAX_SOURCES:
            raise DeskError("pick at least one source", 400)
        rule = self._rule()
        try:
            scope = call_scope(rule, client, set(source_ids))
        except RuleError as error:
            raise DeskError(str(error), 400) from None
        with self._lock:
            if generation != self._generation:
                raise DeskError(CHANGED)
            if self.on_pack:
                entry = rule.client(client)
                self.on_pack(entry.remove_names if entry else None)
            self._drop("")
            self._ended = ""
            self._generation += 1
            job = _Packing(self._generation, client)
            self._packing, self._rule_used = job, rule
        self._run(lambda: self._pack(rule, scope, job))
        return self.state()

    def _pack(self, rule: Rule, scope: CallScope, job: _Packing) -> None:
        def progress(count: int) -> None:
            job.count = count

        problem = ""
        try:
            result: Package | None = packing.build(rule, scope, self.tickets, progress,
                                                   job.stop.is_set)
        except PackingEnded:
            return
        except Exception as error:  # noqa: BLE001 - the page must hear of it, not hang
            result, problem = None, f"the package could not be made ({type(error).__name__})"
        with self._lock:
            if self._packing is not job:
                return  # ended or replaced while it was packed
            self._packing = None
            if result is None:
                self._ended = problem
                return
            self._package, self._built_at = result, self.clock()
            generation = job.generation
            # Ends it even when no page asks again. The timer holds only the number, never the
            # package, and is cancelled when the package ends earlier.
            self._cancel_timer = self._later(packing.MAX_AGE_SECONDS,
                                             lambda: self._end_if(generation, ENDED_BY_TIME))

    def choose(self, generation: int, excluded: list[str]) -> dict[str, Any]:
        with self._lock:
            self._current(generation)
            if self._package is None or self._index is not None:
                raise DeskError("there is no package to review")
            self._package.choose(excluded)
        return self.state()

    def start(self, generation: int, excluded: list[str]) -> dict[str, Any]:
        """The final choice comes with Start, so a late untick cannot be overtaken by it."""
        with self._lock:
            self._current(generation)
            if self._package is None:
                raise DeskError("there is no package to start")
            if self._index is None:
                self._package.choose(excluded)
                if not self._package.chosen():
                    raise DeskError("every page is unticked; tick at least one")
                try:
                    self._index = self._package.start()
                except SearchUnavailable as error:
                    raise DeskError(str(error), 500) from None
        return self.state()

    def search(self, generation: int, words: str, everything: bool = False) -> dict[str, Any]:
        if not isinstance(words, str) or len(words) > MAX_WORDS_CHARS:
            raise DeskError("the search words are too long", 400)
        with self._lock:
            self._current(generation)
            if self._package is None or self._index is None:
                raise DeskError("start the package first")
            if everything:
                job = self._everything
                if job is None or job.package is None or job.index is None:
                    raise DeskError("read everything first")
                found = packing.search(job.package, job.index, words)
            else:
                found = packing.search(self._package, self._index, words)
        return {"generation": generation, "words": words, "everything": everything,
                "found": [f.shown() for f in found]}

    def everything(self, generation: int) -> dict[str, Any]:
        """Read every source of the user's own and of this call's client, for searching.

        The same rule as for the package; only the picking is left out. Nothing is sent.
        """
        with self._lock:
            self._current(generation)
            if self._package is None or self._index is None or self._rule_used is None:
                raise DeskError("start the package first")
            rule = self._rule_used  # the same rule as the call's package, never a newer one
            job, start = self._everything, None
            if job is None:  # once per package; a second press only shows how far it is
                client = self._package.scope.client
                try:
                    scope = call_scope(rule, client, {s.id for s in rule.sources
                                                      if s.client in {MINE, client}})
                except RuleError as error:
                    raise DeskError(str(error), 400) from None
                job = self._everything = _Everything(generation)
                start = (rule, scope, job)
        if start is not None:  # started outside the lock, which the reading needs too
            self._run(lambda: self._read_everything(*start))
        return self.state()

    def _read_everything(self, rule: Rule, scope: CallScope, job: _Everything) -> None:
        def progress(count: int) -> None:
            job.count = count

        made, index, problem = None, None, ""
        try:
            made = packing.build(rule, scope, self.tickets, progress, job.stop.is_set,
                                 Mode.EVERYTHING)
            index = made.start(job.stop.is_set)  # not built at all for a package ended
        except PackingEnded:
            return
        except Exception as error:  # noqa: BLE001 - the page must hear of it, not hang
            problem = f"everything could not be read ({type(error).__name__})"
        with self._lock:
            if self._everything is not job:
                if index is not None:
                    index.close()
                return  # the package ended or changed meanwhile
            job.package, job.index, job.problem = made, index, problem

    def _everything_state(self) -> dict[str, Any] | None:
        job = self._everything
        if job is None:
            return None
        if job.problem:
            return {"stage": "failed", "problem": job.problem}
        if job.package is None:
            return {"stage": "reading", "count": job.count}
        review = job.package.review()
        return {"stage": "ready", "documents": len(job.package.documents),
                "passages": sum(len(d.passages) for d in job.package.documents),
                "held_whole": review["held_whole"], "held_reasons": review["held_reasons"],
                "problems": review["problems"]}

    def end(self, generation: int) -> dict[str, Any]:
        with self._lock:
            if generation != self._generation:
                raise DeskError(CHANGED)
            self._drop(ENDED_BY_USER)
        return self.state()

    def current(self, generation: int) -> bool:
        with self._lock:
            self._expire()
            return self._index is not None and generation == self._generation

    def passages_for_ask(self, generation: int | None, words: str,
                         ticked: list[tuple[str, int]]) -> tuple[list[Any], int]:
        """What an Ask card may send: the package's best five for these words, or the passages
        ticked in "Search everything". Passages of a client whose settings say no are held back;
        the second value counts them."""
        with self._lock:
            if generation is None or self._package is None or self._index is None:
                return [], 0  # no package: the card is written from the call alone
            self._current(generation)
            rule = self._rule_used
            if ticked:
                job = self._everything
                if job is None or job.package is None:
                    raise DeskError("read everything first")
                found = [f for f in (_ticked(job.package, d, n) for d, n in ticked[:MAX_TICKED])
                         if f is not None]
            else:
                found = packing.search(self._package, self._index, words, cards.MAX_PASSAGES)
        allowed = [f for f in found if rule is not None and _sendable(rule, f.document)]
        return allowed[:cards.MAX_PASSAGES], len(found) - len(allowed)

    def private_words(self) -> cards.PrivateWords:
        """Every word of the package's and the index's titles, places and sources, and every
        client's name: none of them may go into a web search unasked."""
        private = cards.PrivateWords()
        with self._lock:
            rule = self._rule_used
            made = [p for p in (self._package, self._everything.package
                                if self._everything else None) if p is not None]
            for package in made:
                for d in package.documents:
                    private.add(d.title, d.where, d.source_id)
        if rule is None:
            rule = self._rule()  # unreadable settings stop the web search: no client list, no search
        for client in rule.clients:
            private.add(client.id, *client.names)
        for source in rule.sources:
            private.add(source.id, source.project)
        return private

    def dispose(self, reason: str) -> None:
        """End whatever package there is. Reads nothing, so it cannot fail on the settings."""
        with self._lock:
            self._drop(reason)

    # ----- inside ------------------------------------------------------------------
    def _rule(self) -> Rule:
        try:
            return load_rule(self.rule_file, self.inbox)
        except RuleError:
            # Unknown TOML keys can themselves contain private text.
            raise DeskError("The live-help settings cannot be used. "
                            "Open Clients and sources in Settings.") from None

    def _current(self, generation: int) -> None:
        """Called with the lock held: the action must mean the package that exists now."""
        self._expire()
        if (self._package is None and self._packing is None) or generation != self._generation:
            raise DeskError(CHANGED)

    def _expire(self) -> None:
        if self._package is not None and self.clock() - self._built_at > packing.MAX_AGE_SECONDS:
            self._drop(ENDED_BY_TIME)

    def _end_if(self, generation: int, reason: str) -> None:
        with self._lock:
            if self._package is not None and self._generation == generation:
                self._drop(reason)

    def _drop(self, reason: str) -> None:
        """Forget the package and its index, and stop its packing. Called with the lock held."""
        if self._index is not None:
            self._index.close()
        if self._packing is not None:
            self._packing.stop.set()
        if self._everything is not None:
            self._everything.stop.set()
            if self._everything.index is not None:
                self._everything.index.close()
        self._cancel_timer()
        self._cancel_timer = _nothing
        had = self._package is not None or self._packing is not None
        self._package = self._index = self._packing = self._everything = None
        self._rule_used = None
        self._ended = reason if had else self._ended
        if had:
            self._generation += 1
            self.on_drop()


def _sendable(rule: Rule, document: Any) -> bool:
    """Every source the page lies in must allow sending: the strictest one decides."""
    within = document.sources or (document.source_id,)
    sources = [rule.source(source_id) for source_id in within]
    return all(source is not None and may_send(rule, source) for source in sources)


def _ticked(package: Package, document_id: str, number: int) -> Any:
    document = package.document(document_id)
    if document is None or type(number) is not int or not 1 <= number <= len(document.passages):
        return None
    hit = Hit(document.id, number, shorten(document.passages[number - 1]))
    return packing.Found(document, hit, package.name(document.source_id))


def _thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="live-help-packing", daemon=True).start()


def _timer(seconds: float, work: Callable[[], None]) -> Callable[[], None]:
    timer = threading.Timer(seconds, work)
    timer.daemon = True
    timer.start()
    return timer.cancel


def _nothing() -> None:
    pass


def plane_tickets(origin: str, workspace: str, key_env: str, comments: bool,
                  projects: dict[str, str]) -> Tickets:
    """Tickets from Plane, with the key read from the environment at each package."""
    from local_call_assistant.live_help.plane import Plane, PlaneSettings, TrackerError, https_get

    def tickets(rule: Rule, scope: CallScope, source: Any,
                cancelled: Callable[[], bool]) -> Iterator[Any]:
        if source.kind is not Kind.TRACKER:
            raise TrackerUnavailable("not a tracker source")
        try:
            settings = PlaneSettings(origin, workspace, os.environ.get(key_env, ""))
            plane = Plane(workspace, https_get(settings, cancelled=cancelled), projects,
                          comments, cancelled)
            yield from plane.items(rule, scope, source)
        except TrackerError as error:
            if cancelled():
                raise PackingEnded() from None
            raise TrackerUnavailable(str(error)) from None

    return tickets
