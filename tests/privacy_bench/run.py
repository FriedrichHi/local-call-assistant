"""Run from the checkout with python -m tests.privacy_bench.run [--unseen | --fresh]."""

import argparse
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
import os

from local_call_assistant.privacy.deidentify import LABEL, NameFinder, deidentify
from local_call_assistant.privacy.names import LocalNameFinder

from . import open_calls
from .corpus import Call, LANGUAGES, Span, WORD

TOP = 20


def retained(before: list[str], after: list[str]) -> set[int]:
    """Longest common subsequence. Greedy matching can misplace a repeated number."""
    lengths = [[0] * (len(after) + 1) for _ in range(len(before) + 1)]
    for i in reversed(range(len(before))):
        for j in reversed(range(len(after))):
            if before[i] == after[j]:
                lengths[i][j] = 1 + lengths[i + 1][j + 1]
            else:
                lengths[i][j] = max(lengths[i + 1][j], lengths[i][j + 1])

    indices = set()
    i = j = 0
    while i < len(before) and j < len(after):
        if before[i] == after[j]:
            indices.add(i)
            i += 1
            j += 1
        elif lengths[i + 1][j] >= lengths[i][j + 1]:
            i += 1
        else:
            j += 1
    return indices


def score(call: Call, cleaned: str) -> Iterator[tuple[Span, int, int]]:
    """Align surviving words to occurrences, ignoring placeholder contents."""
    original = list(WORD.finditer(call.text))
    before = [word.group().casefold() for word in original]
    after = WORD.findall(LABEL.sub(" ", cleaned).casefold())
    survived = retained(before, after)
    cursor = 0
    for span in call.spans:
        start = cursor
        while cursor < len(original) and original[cursor].start() < span.end:
            cursor += 1
        if start == cursor or original[start].start() < span.start or original[cursor - 1].end() > span.end:
            raise ValueError("invalid span boundaries")
        yield span, sum(i in survived for i in range(start, cursor)), cursor - start
    if cursor != len(original):
        raise ValueError("unlabelled text")


@dataclass(frozen=True)
class Leak:
    call: Call
    cleaned: str
    span: Span
    left: int
    size: int

    def priority(self) -> tuple[bool, bool, float, int]:
        contact = self.span.kind in {"email", "phone", "address", "link"}
        return self.left == self.size, contact, self.left / self.size, self.left


@dataclass
class Report:
    calls: Counter[str] = field(default_factory=Counter)
    totals: Counter[tuple[str, bool, str]] = field(default_factory=Counter)
    errors: Counter[tuple[str, bool, str]] = field(default_factory=Counter)
    leaks: list[Leak] = field(default_factory=list)


def measure(calls: Iterable[Call], finder: NameFinder, *, examples: bool = False) -> Report:
    report = Report()
    for call in calls:
        report.calls[call.language] += 1
        cleaned, _ = deidentify(call.text, finder)
        for span, left, size in score(call, cleaned):
            key = call.language, span.remove, span.kind
            report.totals[key] += 1
            error = left > 0 if span.remove else left < size
            if error:
                report.errors[key] += 1
                if examples and span.remove:
                    report.leaks.append(Leak(call, cleaned, span, left, size))
    return report


def rate(errors: int, total: int) -> str:
    return f"{errors}/{total} ({errors / total:.1%})" if total else "—"


def table(report: Report, remove: bool) -> Iterator[str]:
    kinds = sorted({kind for _, target, kind in report.totals if target == remove})
    yield "| Type | German | English | Portuguese | Mixed | All |"
    yield "|---|---:|---:|---:|---:|---:|"
    rows = {kind: [kind] for kind in kinds}
    if not remove:
        rows["Named controls"] = [kind for kind in kinds if kind != "ordinary"]
    rows["Total"] = kinds
    for label, included in rows.items():
        cells = []
        for lang in (*LANGUAGES, "all"):
            keys = [(language, remove, kind) for language in LANGUAGES for kind in included
                    if lang in (language, "all")]
            cells.append(rate(sum(report.errors[k] for k in keys), sum(report.totals[k] for k in keys)))
        yield f"| {label} | " + " | ".join(cells) + " |"


def ranked(leaks: list[Leak]) -> list[Leak]:
    # Show the worst occurrence for each script before repeating close variants.
    seen = set()
    representatives, repeats = [], []
    for leak in sorted(leaks, key=Leak.priority, reverse=True):
        script = leak.call.key.rsplit("-", 1)[0]
        if script in seen:
            repeats.append(leak)
        else:
            representatives.append(leak)
            seen.add(script)
    return (representatives + repeats)[:TOP]


def worst(leaks: list[Leak]) -> Iterator[str]:
    yield "| Open ID | Detail | Words left | Input | Filter output |"
    yield "|---|---|---:|---|---|"
    for leak in ranked(leaks):
        call, span = leak.call, leak.span
        marked = call.text[:span.start] + "**" + call.text[span.start:span.end] + "**" + call.text[span.end:]
        row = f"| {call.key} | {span.kind} | {leak.left}/{leak.size} | {marked} | {leak.cleaned} |"
        yield row.replace("\n", " ↵ ")


def evaluate(finder: NameFinder, unseen: bool, *, fresh: bool = False) -> Report:
    if not (unseen or fresh):
        return measure(open_calls.calls(), finder, examples=True)
    # No per-call diagnostics, even if a future filter logs input or throws.
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            if fresh:
                from ._fresh import calls
            else:
                from ._unseen import calls

            return measure(calls(), finder)
    except Exception:
        title = "Fresh" if fresh else "Unseen"
        raise SystemExit(f"{title} evaluation failed. No rates reported.") from None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--unseen", action="store_true", help="evaluate the unseen holdout, totals only")
    group.add_argument("--fresh", action="store_true", help="evaluate the fresh holdout, totals only")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    report = evaluate(LocalNameFinder(), args.unseen, fresh=args.fresh)
    title = "Fresh" if args.fresh else "Unseen" if args.unseen else "Open"
    print(f"## {title} ({report.calls.total()} conversations)")
    for remove, heading in ((True, "Leaks"), (False, "Wrongly removed")):
        print(f"\n### {heading}\n")
        print(*table(report, remove), sep="\n")
    if not (args.unseen or args.fresh):
        print(f"\n### Worst open leaks ({min(TOP, len(report.leaks))})\n")
        print(*worst(report.leaks), sep="\n")


if __name__ == "__main__":
    main()
