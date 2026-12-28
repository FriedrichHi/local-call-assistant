"""Choose whole stretches of the permitted draft before filtering an Ask card."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from local_call_assistant.live_help.search import Index, Passage, search_terms

SAMPLES = 5
MAX_MATCHES = 8
SEARCH_LIMIT = 50  # some of the first hits may already be in the newest stretch
# Contact details can cross a line break. Keep both lines together even if only
# one side looks like a number, a letter being dictated or part of an address.
_EDGE = re.compile(
    r"\d+|[^\W\d_]|plus|zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple"
    r"|null|eins?|zwei|zwo|drei|vier|fünf|fuenf|sechs|sieben|acht|neun|doppel\w*"
    r"|um|uma|dois|duas|três|quatro|cinco|seis|meia|sete|oito|nove"
    r"|@|at|ät|ätt|aet|et|arroba|klammeraffe|punkt|dot|ponto|minus|bindestrich"
    r"|unterstrich|underscore|hyphen|dash|hífen", re.IGNORECASE)
_TOKEN = re.compile(r"[^\W_]+|@")
# Leave these out only for call search. For example, "say" alone should not
# make a sentence outrank the subject of "What did they say about ...?".
_FILLER = frozenset("say said sagt sagten gesagt wann".split())


class TooLong(ValueError):
    """No safe cut leaves room for the latest speech."""


@dataclass(frozen=True)
class Speech:
    line: Any
    text: str


@dataclass(frozen=True)
class Selection:
    stretches: list[list[Speech]]
    mode: str = "full"
    omitted_start: bool = False
    total: float = 0

    @property
    def coverage(self) -> str:
        if self.mode == "full":
            return "Used all the call text in this range."
        used = _duration(line for stretch in self.stretches for line in stretch)
        # Avoid rounding a partial selection up to the whole range.
        minutes = used >= 60 and round(used / 60) < round(self.total / 60)
        scale, unit = (60, "minutes") if minutes else (1, "seconds")
        which = {"match": "the newest part and what fits your question",
                 "sample": "the newest part and samples from across the range",
                 "latest": "the newest part"}[self.mode]
        return f"Used {round(used / scale)} of {round(self.total / scale)} {unit}: {which}."


def _duration(spoken: Iterable[Speech]) -> float:
    """Count overlapping speakers once and leave out silence between lines."""
    end = seconds = 0.0
    for item in spoken:
        line = item.line
        seconds += max(0, line.end - max(end, line.start))
        end = max(end, line.end)
    return seconds


def _starts_detail(tokens: list[str]) -> bool:
    if not tokens:
        return False
    # English sentences frequently start with "I" or "A". A dictated letter
    # there has another letter or an address connector beside it.
    if tokens[0].lower() in ("i", "a") and len(tokens) > 1:
        return bool(_EDGE.fullmatch(tokens[1]))
    if len(tokens) > 1 and tokens[1].lower() in ("dot", "punkt", "ponto", "@"):
        return True
    return bool(_EDGE.fullmatch(tokens[0]))


def _groups(spoken: list[Speech]) -> list[list[Speech]]:
    groups: list[list[Speech]] = []
    join = False
    for item in spoken:
        tokens = _TOKEN.findall(item.text)
        if not groups or not (join or _starts_detail(tokens)):
            groups.append([])
        groups[-1].append(item)
        join = bool(tokens and _EDGE.fullmatch(tokens[-1]))
    return groups


def _matches(groups: list[list[Speech]], question: str) -> list[int]:
    terms = " ".join(t for t in search_terms(question) if t not in _FILLER)
    if not terms:
        return []
    index = Index(Passage("call", i, "", item.text)
                  for i, group in enumerate(groups) for item in group)
    try:
        return list(dict.fromkeys(hit.number for hit in index.search(terms, limit=SEARCH_LIMIT)))
    finally:
        index.close()


def _samples(groups: list[list[Speech]], tail: int) -> list[int]:
    times = [group[0].line.start for group in groups]
    step = (times[tail] - times[0]) / SAMPLES
    return [min(tail - 1, bisect_left(times, times[0] + n * step)) for n in range(SAMPLES)]


def _stretches(groups: list[list[Speech]], selected: set[int]) -> list[list[Speech]]:
    result: list[list[Speech]] = []
    for i in sorted(selected):
        if i - 1 not in selected:
            result.append([])
        result[-1].extend(groups[i])
    return result


def choose(lines: Iterable[Any], question: str, budget: int, separator: str, *,
           clipped: bool = False) -> Selection:
    """Input is already in time order and clipped to both the range and the latest yes."""
    spoken = [Speech(line, " ".join(line.text.split())) for line in lines if line.text.strip()]
    fragment = clipped and bool(spoken) and _starts_detail(_TOKEN.findall(spoken[0].text))
    if not fragment and sum(len(item.text) + 1 for item in spoken) <= budget + 1:
        return Selection([spoken])

    groups = _groups(spoken)
    if fragment:
        # The missing neighbour may predate the latest yes. Never fetch it.
        groups.pop(0)
        if not groups:
            raise TooLong("Wait for another sentence and try again.")
    selected, mode = _select(groups, budget, separator, question)
    return Selection(_stretches(groups, selected), mode, fragment or 0 not in selected,
                     _duration(spoken))


def _select(groups: list[list[Speech]], budget: int, separator: str,
            question: str) -> tuple[set[int], str]:
    sizes = [sum(len(item.text) + 1 for item in group) for group in groups]
    remaining = budget + 1  # sizes charge one newline even after the last line
    selected: set[int] = set()

    def take(i: int) -> bool:
        nonlocal remaining
        if not 0 <= i < len(groups) or i in selected:
            return False
        # A separate stretch needs a field separator. Joining two saves one.
        neighbours = (i - 1 in selected) + (i + 1 in selected)
        cost = sizes[i] + ((1 - neighbours) * (len(separator) - 1) if selected else 0)
        if cost > remaining:
            return False
        selected.add(i)
        remaining -= cost
        return True

    tail = len(groups)
    reserve = budget * 2 // 3 if question and sum(sizes) > remaining else 0
    if not take(tail - 1):
        raise TooLong("The latest lines are too long. Wait for another sentence and try again.")
    tail -= 1
    while tail and remaining - sizes[tail - 1] >= reserve:
        tail -= 1
        take(tail)
    mode = "latest"
    if question and tail:
        hits = _matches(groups, question)
        anchors = [i for i in hits if i < tail] if hits else _samples(groups, tail)
        if _add_context(anchors, take):
            mode = "match" if hits else "sample"
        # Use any room left after the earlier stretches for more recent text.
        while take(tail - 1):
            tail -= 1
    return selected, mode


def _add_context(anchors: list[int], take: Callable[[int], bool]) -> bool:
    """Start with the best hits and their neighbours, then widen them in turns."""
    edges = []
    count = 0
    for i in anchors:
        if take(i):
            count += 1
            for step in (-1, 1):
                if take(i + step):
                    edges.append((i + step, step))
            if count == MAX_MATCHES:
                break
    while edges:
        edges = [(i + step, step) for i, step in edges if take(i + step)]
    return bool(count)
