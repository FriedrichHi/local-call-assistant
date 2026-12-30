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
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from local_call_assistant.config import Config
from local_call_assistant.settings import MAX_PATH_CHARS
from local_call_assistant.live_help import choices, list_file, package as packing
from local_call_assistant.live_help.package import (Package, PackingEnded, Tickets,
                                                    TrackerUnavailable)
from local_call_assistant.live_help.rule import (MINE, CallScope, Kind, Mode, Rule, RuleError,
                                                 Source, call_scope, containing_sources, load_rule)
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
    session: str = field(default="", repr=False)
    id: str = field(default_factory=lambda: secrets.token_hex(12))
    preview: Package | None = None
    rule: Rule | None = None
    added: list[Source] = field(default_factory=list)
    change: list_file.Change | None = None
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
                 later: Later | None = None, *, inbox: Path | None = None,
                 recordings: Path | None = None) -> None:
        self.recordings = recordings.absolute() if recordings else None
        self.inbox = inbox
        self.rule_file, self.tickets, self.clock = rule_file, tickets, clock
        self._run = run or _thread
        self._later = later or _timer
        self._lock = threading.RLock()
        self.on_pack: Callable[[bool | None], None] | None = None
        self.on_drop: Callable[[], None] = _nothing
        self._generation = 0
        self.picks = choices.Picks()
        self._addition: _Packing | None = None
        self._initial: _Packing | None = None
        self._manual: dict[str, bool] = {}
        self._stored: Rule | None = None
        self._packing: _Packing | None = None
        self._package: Package | None = None
        self._index: Index | None = None
        self._everything: _Everything | None = None
        # A harmless addition replaces the search index but keeps follow-up history.
        self._ticked_paths: set[str] = set()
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
            self.picks.clear()
            self._generation += 1

    def _choice_state(self) -> dict[str, Any]:
        job = self._addition
        rule = self._rule_used
        if not rule or not self._package:
            return {}
        details = self._manual.copy()
        if self._initial:
            details.update({s.id: bool(self._initial.change) for s in self._initial.added})
        addition = None
        if job:
            addition = dict(id=job.id, count=job.count)
            if job.preview:
                addition.update(job.preview.review(), keep=bool(job.change))
        entry = rule.client(self._package.scope.client)
        send = entry.send if entry else self._package.scope.client == MINE
        if addition:
            addition["send"] = send
        return dict(addition=addition, manual=details, picker=os.name == "nt", send=send)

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
                        "everything": self._everything_state(), **self._choice_state()}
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
        shown = []
        for source in picked:
            within = ([s for s, _ in containing_sources(rule, source.path)]
                      if source.path else [source])
            send = all(s.client in {client, MINE} and may_send(rule, s) for s in within)
            shown.append(dict(id=source.id, name=names[source.id], kind=source.kind.value,
                              mine=source.client == MINE, send=send))
        entry = rule.client(client)
        return {"client": client, "sources": shown, "picker": os.name == "nt",
                "send": entry.send if entry else client == MINE,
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
            self._begin(rule, client)
            job = _Packing(self._generation, client)
            self._packing = job
        self._run(lambda: self._pack(rule, scope, job))
        return self.state()

    def _pack(self, rule: Rule, scope: CallScope, job: _Packing) -> None:
        def progress(count: int) -> None:
            job.count = count

        problem = ""
        try:
            result: Package | None = packing.build(rule, scope, self.tickets, progress,
                                                   job.stop.is_set, recordings=self.recordings)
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
            self._ready(result)

    def context(self, config: Config, session: str, body: dict[str, Any]) -> dict[str, Any]:
        """Only this route accepts picks. A path is never part of a read or use request."""
        try:
            return self._context(config, session, body)
        except DeskError:
            raise
        except list_file.Problem as error:
            raise DeskError(str(error)) from None
        except Exception:
            raise DeskError("Could not use that choice.") from None

    def _context(self, config: Config, session: str, body: dict[str, Any]) -> dict[str, Any]:
        action, client, generation = body["action"], body["client"], body["generation"]
        if not session or type(generation) is not int or not isinstance(client, str):
            raise DeskError(CHANGED)
        with self._lock:
            self._check_choice(client, generation)
            base, original = self._package, self._rule_used
        original = original or self._rule()
        call_scope(original, client, set())
        common = {"action", "generation", "client"}
        if action == "pick":
            kind = body["kind"]
            if kind not in ("file", "folder"):
                raise DeskError(CHANGED)
            if set(body) == common | {"kind"}:
                paths = choices.browse(kind)
            elif os.name != "nt" and set(body) == common | {"kind", "paths"}:
                paths = body["paths"]
            else:
                raise DeskError(CHANGED)
            if (type(paths) is not list or len(paths) > MAX_SOURCES
                    or any(not isinstance(p, str) or not p or len(p) > MAX_PATH_CHARS for p in paths)
                    or (kind == "folder" and len(paths) > 1)):
                raise DeskError("Choose one folder or up to 50 files.")
            with self._lock:
                self._check_choice(client, generation)
                if not paths:
                    return {}
                choice = choices.Choice(session, generation, client, kind, tuple(paths))
                return {"token": self.picks.issue(choice)}
        if action == "read" and set(body) == common | {"token", "keep", "sources"}:
            pick = self.picks.take(body["token"], session, generation, client)
            ids = body["sources"]
            if (type(body["keep"]) is not bool or type(ids) is not list or (base and ids)
                    or len(ids) > MAX_SOURCES or not all(isinstance(s, str) for s in ids)):
                raise DeskError(CHANGED)
            scope = call_scope(original, client, set(ids))
            with self._lock:
                self._check_choice(client, generation)
                if self._addition:
                    raise DeskError("Use or cancel the current choice first.")
                if base is None:
                    self._begin(original, client)
                job = _Packing(self._generation, client, session=session)
                if base is None:
                    self._packing = job
                else:
                    self._addition = job
                stored = self._stored
            self._run(lambda: self._read_choice(config, original, scope, job, pick,
                                                base, stored, body["keep"]))
            return self.state()
        if action == "remove" and set(body) == common | {"id"}:
            return self._remove(generation, body["id"])
        with self._lock:
            job = self._addition
            if (not job or job.session != session or job.id != body.get("id")
                    or job.generation != generation):
                raise DeskError(CHANGED)
            if action == "cancel" and set(body) == common | {"id"}:
                job.stop.set()
                self._addition = None
                return self.state()
        if action == "use" and set(body) == common | {"id", "excluded"}:
            return self._use(job, body["excluded"])
        raise DeskError(CHANGED)

    def _check_choice(self, client: str, generation: int) -> None:
        self._expire()
        if (generation != self._generation or self._packing or
                (self._package and (self._package.scope.client != client or not self._index))):
            raise DeskError(CHANGED)

    def _read_choice(self, config: Config, original: Rule, scope: CallScope, job: _Packing,
                     pick: choices.Choice, base: Package | None, stored: Rule | None,
                     keep: bool) -> None:
        try:
            if job.stop.is_set():
                return
            digest = choices.list_digest(config) if keep else ""
            if stored != self._rule():
                raise list_file.Problem(list_file.CHANGED)
            rule, added, held, problems = choices.extend(config, original, pick, job.stop.is_set, stored)
            ids = {s.id for s in added}
            scope = call_scope(rule, pick.client, ids | scope.package)
            made = packing.build(rule, scope, self.tickets, lambda n: setattr(job, "count", n),
                                 job.stop.is_set, existing=base, manual=ids,
                                 recordings=config.runtime_root.absolute())
            made.held = (*held, *made.held)
            if not added:
                made.problems = (*made.problems, *problems)
            if job.stop.is_set():
                return
            used = {key for d in made.documents for key in d.sources}
            job.added = [s for s in added if s.id in used]
            if keep and job.added and stored:
                job.change = choices.keep(config, stored, job.added, digest)
            # Keep unsuccessful picks out of Everything, even when other files
            # were accepted. Retrying one still requires a new explicit choice.
            unused = ids - used
            job.rule = replace(rule, sources=tuple(
                replace(s, client=None, removed_for=s.client) if s.id in unused else s
                for s in rule.sources))
        except PackingEnded:
            return
        except Exception as error:
            problem = (str(error) if isinstance(error, list_file.Problem)
                       else "Could not read the selection. Choose again.")
            made = Package(scope, (), (), problems=(problem,))
            job.added = []
        with self._lock:
            if job.stop.is_set():
                return
            job.preview = made
            if self._packing is job:
                self._packing = None
                self._initial = job
                self._rule_used = job.rule or original
                self._ready(made)

    def _publish(self, job: _Packing) -> None:
        if job.change and self._stored:
            try:
                job.change.publish()
            except Exception:
                raise DeskError("Could not save the list. Check it and choose again.") from None
            self._stored = replace(self._stored, sources=(*self._stored.sources, *job.added))
        self._manual.update({s.id: bool(job.change) for s in job.added})

    def _use(self, job: _Packing, excluded: list[str]) -> dict[str, Any]:
        with self._lock:
            self._current(job.generation)
            base, preview, rule = self._package, job.preview, job.rule
            if (self._addition is not job or not preview or not base or not rule
                    or type(excluded) is not list or not all(isinstance(i, str) for i in excluded)):
                raise DeskError(CHANGED)
        extra = replace(preview, excluded=frozenset(excluded))
        if not extra.chosen():
            raise DeskError("Tick at least one page.")
        # IDs must stay unique even after an earlier addition has been removed.
        new = tuple(replace(d, id=f"a{job.generation}-{d.id}") for d in extra.chosen())
        old = tuple(replace(d, sources=tuple(s.id for s, _ in containing_sources(rule, d.path)))
                    if d.path else d for d in base.documents)
        made = replace(base, documents=old + new, names=base.names | extra.names,
                       scope=CallScope(job.client, base.scope.package | extra.scope.package))
        self._swap(job.generation, made, rule, job)
        return self.state()

    def _remove(self, generation: int, source_id: str) -> dict[str, Any]:
        with self._lock:
            self._current(generation)
            base, rule = self._package, self._rule_used
            if not base or not rule or source_id not in self._manual:
                raise DeskError(CHANGED)
        # A hidden root also blocks re-reading through an overlapping source in Everything.
        rule = replace(rule, sources=tuple(
            replace(s, client=None, removed_for=s.client) if s.id == source_id else s
            for s in rule.sources))
        made = replace(base, documents=tuple(d for d in base.documents if source_id not in d.sources),
                       scope=CallScope(base.scope.client, base.scope.package - {source_id}))
        self._swap(generation, made, rule, removed=source_id)
        return self.state()

    def _restricts_sending(self, rule: Rule) -> bool:
        """Check both the package and earlier Search everything results under the card lock."""
        previous = self._rule_used
        if not previous:
            return False
        restricted = tuple(s for s in rule.sources if s not in previous.sources and not may_send(rule, s))
        if not restricted:
            return False
        changed = replace(rule, sources=restricted)
        everything = self._everything.package if self._everything else None
        return (any(containing_sources(changed, path) for path in self._ticked_paths)
                or any(d.path and containing_sources(changed, d.path) and _sendable(previous, d)
                       for package in (self._package, everything) if package for d in package.chosen()))

    def _swap(self, generation: int, made: Package, rule: Rule,
              job: _Packing | None = None, removed: str = "") -> None:
        index = made.start(job.stop.is_set if job else lambda: False)
        try:
            with self._lock:
                self._current(generation)
                restricted = False
                if job:
                    if self._addition is not job:
                        raise DeskError(CHANGED)
                    restricted = self._restricts_sending(rule)
                    self._publish(job)
                if removed:
                    self._manual.pop(removed)
                self._clear_indexes()
                self._generation += 1
                self._package, self._index, self._rule_used = made, index, rule
                if removed or restricted:
                    self._ticked_paths.clear()
                    self.on_drop()
                self._schedule_end()
        except BaseException:
            index.close()
            raise

    def still_in_package(self, found: list[Any]) -> bool:
        with self._lock:
            everything = self._everything.package if self._everything else None
            for hit in found:
                d = hit.document
                if not any(p and d.source_id in p.scope.package and d.id not in p.excluded
                           and p.document(d.id) is d for p in (self._package, everything)):
                    return False
                if not self._rule_used or not _sendable(self._rule_used, d):
                    return False
                if everything and d.path and everything.document(d.id) is d:
                    self._ticked_paths.add(d.path)
            return True

    def _begin(self, rule: Rule, client: str) -> None:
        if self.on_pack:
            entry = rule.client(client)
            self.on_pack(entry.remove_names if entry else None)
        self._drop("")
        self._ended = ""
        self._generation += 1
        self._rule_used = self._stored = rule

    def _ready(self, made: Package) -> None:
        self._package, self._built_at = made, self.clock()
        self._schedule_end()

    def _schedule_end(self) -> None:
        self._cancel_timer()
        generation = self._generation
        remaining = max(0, packing.MAX_AGE_SECONDS - (self.clock() - self._built_at))
        self._cancel_timer = self._later(remaining, lambda: self._end_if(generation, ENDED_BY_TIME))

    def choose(self, generation: int, excluded: list[str]) -> dict[str, Any]:
        with self._lock:
            self._current(generation)
            if self._package is None or self._index is not None:
                raise DeskError("there is no package to review")
            self._package.choose(excluded)
        return self.state()

    def start(self, generation: int, excluded: list[str], session: str = "") -> dict[str, Any]:
        """Build from the final ticks outside the lock, then publish just that snapshot."""
        with self._lock:
            self._current(generation)
            if self._package is None:
                raise DeskError("there is no package to start")
            if self._index is not None:
                return self.state()
            initial = self._initial
            if initial and initial.session != session:
                raise DeskError(CHANGED)
            made = replace(self._package)
            made.choose(excluded)
            if not made.chosen():
                raise DeskError("every page is unticked; tick at least one")
        try:
            index = made.start()
        except SearchUnavailable as error:
            raise DeskError(str(error), 500) from None
        try:
            with self._lock:
                self._current(generation)
                if self._index is not None:
                    raise DeskError(CHANGED)
                if initial:
                    self._publish(initial)
                    self._initial = None
                self._package, self._index = made, index
        except BaseException:
            index.close()
            raise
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
                start = (rule, scope, job, set(self._manual))
        if start is not None:  # started outside the lock, which the reading needs too
            self._run(lambda: self._read_everything(*start))
        return self.state()

    def _read_everything(self, rule: Rule, scope: CallScope, job: _Everything,
                         manual: set[str]) -> None:
        def progress(count: int) -> None:
            job.count = count

        made, index, problem = None, None, ""
        try:
            made = packing.build(rule, scope, self.tickets, progress, job.stop.is_set,
                                 Mode.EVERYTHING, manual=manual, recordings=self.recordings)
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
                "missing_results": sum(d.missing_results for d in job.package.documents),
                "missing_pages": sum(d.missing_pages for d in job.package.documents),
                "passages": sum(len(d.passages) for d in job.package.documents),
                "held_whole": review["held_whole"], "held_reasons": review["held_reasons"],
                "problems": review["problems"], "limit": review["limit"]}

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
            if self._package is None and self._packing is None:
                self._generation += 1  # a picker may still be open when recording ends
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

    def _clear_indexes(self) -> None:
        self.picks.clear()
        if self._addition:
            self._addition.stop.set()
            self._addition = None
        if self._index is not None:
            self._index.close()
        if self._packing is not None:
            self._packing.stop.set()
        if self._everything is not None:
            self._everything.stop.set()
            if self._everything.index is not None:
                self._everything.index.close()
        self._everything = None

    def _drop(self, reason: str) -> None:
        """Forget the package and its index, and stop its packing. Called with the lock held."""
        self._clear_indexes()
        self._manual.clear()
        self._ticked_paths.clear()
        self._initial = self._stored = None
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
