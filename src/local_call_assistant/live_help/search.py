"""Keyword search over a call's package: SQLite full-text search, in memory only.

Nothing is written to disk, so there is nothing to delete after the call but the object.
The words come from the user's search box or the last minute and a half of the call. They
are only ever searched for: each word is quoted, so no word can act as a search operator.

German and English questions find each other's pages only through meaning search, which is
pull request 3 and waits for its decision. Keyword search finds the same words, ticket
numbers and names, and light word endings ("Fotos" finds "Foto").
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass

from local_call_assistant.live_help.rule import fold

MAX_TERMS = 24
MAX_WORDS_SHOWN = 200
DEFAULT_LIMIT = 5
MIN_TERM_CHARS = 2
TITLE_WEIGHT, BODY_WEIGHT = 3.0, 1.0
_WORD = re.compile(r"[^\W_]+")
# A ticket number as the rule allows project keys: a letter, then letters or digits ("N1-5").
_TICKET = re.compile(r"(?<![^\W_])([^\W\d_][^\W_]{0,9})-(\d{1,9})(?![^\W_])")
_ENDINGS = ("en", "er", "es", "e", "n", "s")
MIN_STEM_CHARS = 4
STOPWORDS = frozenset("""
a an and are as at be but by can could did do does for from had has have he her his how i if
in into is it its me my no not of on or our she so than that the their them then there these
they this to us was we were what when where which who why will with would you your yes ok okay
also just like well right yeah about
aber als also am an auch auf aus bei bin bis bist da damit dann das dass dem den der des die
dies diese dieser doch du ein eine einem einen einer es für gibt hab habe haben hat hier ich
ihr im in ist ja jetzt kann können mal man mit nach nicht noch nur ob oder schon sein sich sie
sind so über um und uns von vor war was weil wenn wie wir wird wo zu zum zur genau gut okay
""".split())


class SearchUnavailable(RuntimeError):
    """This Python's SQLite has no full-text search."""


@dataclass(frozen=True)
class Passage:
    document: str  # the package's document id
    number: int  # the passage's place in the document, from 1
    title: str
    text: str


@dataclass(frozen=True)
class Hit:
    document: str
    number: int
    text: str  # cut to MAX_WORDS_SHOWN words


class Index:
    def __init__(self, passages: Iterable[Passage]) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            self._db.execute("CREATE VIRTUAL TABLE passages USING fts5(title, body, "
                             "document UNINDEXED, number UNINDEXED, "
                             "tokenize = 'unicode61 remove_diacritics 2')")
        except sqlite3.OperationalError:
            self._db.close()
            raise SearchUnavailable("this Python's SQLite has no full-text search (FTS5)") from None
        try:
            self._db.executemany("INSERT INTO passages VALUES (?, ?, ?, ?)",
                                 ((p.title, p.text, p.document, p.number) for p in passages))
            self.size = self._db.execute("SELECT count(*) FROM passages").fetchone()[0]
        except BaseException:
            self._db.close()  # nothing half-built is kept
            raise

    def search(self, words: str, limit: int = DEFAULT_LIMIT) -> list[Hit]:
        query = match_query(words)
        if not query:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT document, number, body FROM passages WHERE passages MATCH ? "
                f"ORDER BY bm25(passages, {TITLE_WEIGHT}, {BODY_WEIGHT}) LIMIT ?",
                (query, max(1, min(limit, 50)))).fetchall()
        return [Hit(document, int(number), shorten(body)) for document, number, body in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()


def search_terms(words: str) -> list[str]:
    """The words worth searching for: no filler words, each once, at most MAX_TERMS.

    A ticket number such as "NOR-3" stays one term.
    """
    folded = fold(words)
    terms = [f"{a}-{b}" for a, b in _TICKET.findall(folded)]
    rest = _TICKET.sub(" ", folded)
    terms += [w for w in _WORD.findall(rest)
              if w not in STOPWORDS and (len(w) >= MIN_TERM_CHARS or w.isdigit())]
    return list(dict.fromkeys(terms))[:MAX_TERMS]


def match_query(words: str) -> str:
    """An FTS5 query that only ever searches: every term quoted, joined by OR."""
    parts = []
    for term in search_terms(words):
        if "-" in term:  # a ticket number: its two parts next to each other
            parts.append('"' + term.replace("-", " ").replace('"', '""') + '"')
        else:
            parts.append(f'"{_stem(term)}"*' if len(term) > MIN_STEM_CHARS
                         else '"' + term.replace('"', '""') + '"')
    return " OR ".join(parts)


def _stem(term: str) -> str:
    for ending in _ENDINGS:
        if term.endswith(ending) and len(term) - len(ending) >= MIN_STEM_CHARS:
            return term[: -len(ending)]
    return term


def shorten(text: str, words: int = MAX_WORDS_SHOWN) -> str:
    parts = text.split()
    return text if len(parts) <= words else " ".join(parts[:words]) + " …"
