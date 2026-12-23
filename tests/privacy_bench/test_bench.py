"""Corpus and scoring checks run without the optional name model."""

from collections import Counter

import pytest

from . import _unseen, open_calls, run
from .corpus import LANGUAGES, REMOVE, Call, render


def test_corpus_invariants() -> None:
    seen = set()
    for source in (open_calls, _unseen):
        counts = Counter()
        controls = Counter()
        kinds = set()
        for call in source.calls():
            # No fixture data or identifying parameter in assertion failures.
            if call.text.casefold() in seen or "\n" not in call.text:
                pytest.fail("duplicate or single-segment fixture")
            seen.add(call.text.casefold())
            counts[call.language] += 1
            if not any(span.remove for span in call.spans):
                controls[call.language] += 1
            for span, left, size in run.score(call, call.text):
                kinds.add(span.kind)
                assert left == size > 0
        assert set(counts) == set(controls) == set(LANGUAGES)
        assert set(REMOVE.values()) <= kinds
        assert {"nickname", "company", "place", "compound"} <= kinds
    assert len(seen) >= 300


def sample() -> Call:
    return render("en", "sample", "{first} {surname} at {company}.\nCall {phone} or {phone}.",
                  dict(first="Ed", surname="Lake", company="Lake Ltd", phone="000 555 0100"), False)


def test_partial_leaks_repetition_and_shared_words() -> None:
    cleaned = "Ed at Lake Ltd.\nCall [Phone 1] or [Phone 1] 0100."
    scored = [(span.kind, left, size) for span, left, size in run.score(sample(), cleaned)
              if span.kind != "ordinary"]
    assert scored == [("first", 1, 1), ("surname", 0, 1), ("company", 2, 2),
                      ("phone", 0, 3), ("phone", 1, 3)]


def test_placeholder_indices_do_not_leak_and_partial_loss_counts() -> None:
    call = render("en", "sample", "Go to {company}.\nAsk for {surname}.",
                  dict(company="Ivy Works", surname="Person"), False)
    scored = {s.kind: left for s, left, _ in run.score(call, "Go to Works.\nAsk for [Person 1].")}
    assert scored["company"] == 1
    assert scored["surname"] == 0


def test_real_rules_and_totals_with_no_name_detections() -> None:
    report = run.measure([sample()], lambda lines: [[] for _ in lines], examples=True)
    assert report.totals["en", True, "phone"] == 2
    assert report.errors == {("en", True, "surname"): 1}
    assert len(report.leaks) == 1
    assert "| Total | — | 1/3 (33.3%)" in list(run.table(report, True))[-1]


def test_unseen_output_is_aggregate_only(monkeypatch, capsys) -> None:
    def noisy(lines: list[str]) -> list[list[tuple[int, int]]]:
        print("diagnostic", lines)
        return [[] for _ in lines]

    monkeypatch.setattr(_unseen, "calls", lambda: [sample()])
    monkeypatch.setattr(run, "LocalNameFinder", lambda: noisy)
    monkeypatch.setattr("sys.argv", ["run", "--unseen"])
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    run.main()
    out, err = capsys.readouterr()
    assert "1/3 (33.3%)" in out
    assert not err
    assert all(value not in out for value in ("diagnostic", "Lake", "sample", "0100", "Worst"))


def test_unseen_failure_does_not_expose_input(monkeypatch, capsys) -> None:
    def fail(lines: list[str]) -> list[list[tuple[int, int]]]:
        print(lines)
        raise ValueError(lines)

    monkeypatch.setattr(_unseen, "calls", lambda: [sample()])
    with pytest.raises(SystemExit, match="^Unseen evaluation failed. No rates reported.$"):
        run.evaluate(fail, True)
    assert capsys.readouterr() == ("", "")
