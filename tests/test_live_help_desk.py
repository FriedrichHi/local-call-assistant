"""The package for a call: packing through the rule, the review, keyword search, Plane, the desk.

Everything is invented: the Nordlicht package of test_live_help_package.py and made-up Plane
answers. Nothing reaches a network.
"""

from __future__ import annotations

import io
import json
import os
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant.cli import main
from local_call_assistant.config import _from_dict
from local_call_assistant.live_help import package as packing
from local_call_assistant.live_help import plane as plane_module
from local_call_assistant.live_help.desk import Desk, DeskError
from local_call_assistant.live_help.package import TrackerUnavailable, build, search
from local_call_assistant.live_help.plane import (Plane, PlaneSettings, TrackerError, _NoRedirect,
                                                  https_get)
from local_call_assistant.live_help.reader import TrackerItem
from local_call_assistant.live_help.rule import Held, call_scope, parse_rule
from local_call_assistant.live_help.search import Index, Passage, match_query, search_terms
from local_call_assistant.web.service import Service
from test_live_help_package import PAGES, TICKETS

HELD_PAGES = ("hosting-setup", "invoice-notes", "other-client", "sick-call")
SETTINGS = """
[[clients]]
id = "nordlicht"
names = ["Nordlicht", "Nordlicht Reisen"]

[[clients]]
id = "kellerhof"
names = ["Kellerhof"]

[[sources]]
id = "pkg"
kind = "folder"
client = "nordlicht"
path = "{root}"

[[sources]]
id = "plane"
kind = "tracker"
client = "nordlicht"
project = "NOR"

[[sources]]
id = "kellerhof-notes"
kind = "folder"
client = "kellerhof"
path = "{other}"

[[sources]]
id = "own-notes"
kind = "folder"
client = "mine"
path = "{own}"

[[sources]]
id = "todos"
kind = "tracker"
client = "mine"
project = "ME"

[[sources]]
id = "loose"
kind = "folder"
path = "{loose}"
"""


def _tickets(rule, scope, source, cancelled=lambda: False):
    return [TrackerItem("plane", "NOR", key, title, text, changed="2026-12-18")
            for key, title, text in TICKETS]


@pytest.fixture
def setup(tmp_path: Path):
    root = tmp_path / "nordlicht"
    for relative, text in PAGES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for name in ("kellerhof", "own", "loose"):
        (tmp_path / name).mkdir()
    (tmp_path / "kellerhof" / "notes.md").write_text("# Kellerhof\n\nKarten wie bei uns.", encoding="utf-8")
    (tmp_path / "own" / "habits.md").write_text("# How I run calls\n\nAgenda first, then questions.", encoding="utf-8")
    settings = tmp_path / "live-help.toml"
    # As / paths, which TOML reads the same on every system ("C:\\U..." would be an escape).
    settings.write_text(SETTINGS.format(root=root.as_posix(),
                                        other=(tmp_path / "kellerhof").as_posix(),
                                        own=(tmp_path / "own").as_posix(),
                                        loose=(tmp_path / "loose").as_posix()), encoding="utf-8")
    from local_call_assistant.live_help.rule import load_rule
    return SimpleNamespace(root=root, settings=settings, rule=load_rule(settings), tmp=tmp_path)


def _package(setup, sources=("pkg", "plane"), tickets=_tickets):
    scope = call_scope(setup.rule, "nordlicht", set(sources))
    return build(setup.rule, scope, tickets)


# ----- packing ------------------------------------------------------------------------

def test_the_package_holds_what_the_rule_keeps_and_names_nothing_held(setup) -> None:
    made = _package(setup)
    review = made.review()
    assert len(made.documents) == 19
    assert sum(len(d.passages) for d in made.documents) == 60  # as in test_live_help_package
    assert review["held_reasons"] == {Held.CREDENTIALS.value: 1, Held.FINANCE.value: 1,
                                      Held.OTHER_CLIENT.value: 1, Held.HEALTH.value: 1}
    shown = json.dumps(review, ensure_ascii=False)
    for held in HELD_PAGES:  # not by name, not by path
        assert held not in shown
    for word in ("DE89", "krank", "Kellerhof", "SSH key"):  # nor by any of their words
        assert word not in shown
    assert {d["where"] for d in review["documents"]} >= {"project/offer.md", "NOR-3"}


def test_documents_carry_their_source_title_and_date(setup) -> None:
    os.utime(setup.root / "project/offer.md", (1_766_000_000, 1_766_000_000))  # 17 Dec 2025
    made = _package(setup)
    offer = next(d for d in made.documents if d.where == "project/offer.md")
    assert (offer.source_id, offer.title, offer.changed) == ("pkg", "Angebot Website-Relaunch",
                                                             "2025-12-17")
    ticket = next(d for d in made.documents if d.where == "NOR-3")
    assert (ticket.source_id, ticket.title, ticket.changed) == ("plane", "NOR-3 Fotos einbinden",
                                                                "2026-12-18")


def test_a_page_without_a_heading_is_named_by_its_file(setup) -> None:
    (setup.root / "project" / "plain.md").write_text("Nur ein Satz ohne Überschrift.", encoding="utf-8")
    made = _package(setup)
    assert next(d for d in made.documents if d.where == "project/plain.md").title == "plain.md"


def test_never_listed_folders_inside_a_source_stay_out_and_unnamed(setup) -> None:
    for folder in ("journal", "10-Gesundheit", "Finanzen", "_raw", ".ssh"):
        (setup.root / folder).mkdir()
        (setup.root / folder / "page.md").write_text("# Nordlicht\n\nFotos und Termine.", encoding="utf-8")
    made = _package(setup)
    assert {d.where.split("/")[0] for d in made.documents} == {"people", "project", "NOR-1",
                                                               "NOR-2", "NOR-3", "NOR-4",
                                                               "NOR-5", "NOR-6", "NOR-7", "NOR-8"}
    review = made.review()
    shown = json.dumps(review["documents"], ensure_ascii=False)
    for folder in ("journal", "Gesundheit", "Finanzen", "_raw", ".ssh"):
        assert folder not in shown
    # Shown only as reasons, each counted once: the folder is held, never opened or listed.
    for reason in (Held.JOURNAL, Held.RAW_NOTES):
        assert review["held_reasons"][reason.value] == 1
    # Each also holds one page of the package: hosting-setup, sick-call, invoice-notes.
    for reason in (Held.CREDENTIALS, Held.HEALTH, Held.FINANCE):
        assert review["held_reasons"][reason.value] == 2


def test_a_file_in_two_picked_sources_is_packed_once(setup) -> None:
    rule = parse_rule({"clients": [{"id": "nordlicht", "names": ["Nordlicht"]}],
                       "sources": [{"id": "all", "kind": "folder", "client": "nordlicht",
                                    "path": str(setup.root)},
                                   {"id": "project", "kind": "folder", "client": "nordlicht",
                                    "path": str(setup.root / "project")}]})
    made = build(rule, call_scope(rule, "nordlicht", {"all", "project"}))
    wheres = [d.where for d in made.documents]
    # Kellerhof is no client in these settings, so its page counts: 12 pages, each once.
    assert len(wheres) == len(set(wheres)) == 12
    assert {d.source_id for d in made.documents} == {"all"}  # the outer source comes first


def test_tickets_without_a_tracker_are_a_problem_and_the_rest_is_packed(setup) -> None:
    made = _package(setup, tickets=None)
    assert made.problems == ("plane: tickets cannot be read: no tracker is set up",)
    assert len(made.documents) == 11


def test_a_broken_tracker_is_reported_without_its_text(setup) -> None:
    def broken(rule, scope, source, cancelled):
        raise RuntimeError("secret ticket text")
    made = _package(setup, tickets=broken)
    assert made.problems == ("plane: could not be read (RuntimeError)",)


def test_a_ticket_from_another_source_ends_that_source(setup) -> None:
    def wrong(rule, scope, source, cancelled):
        return [TrackerItem("pkg", "NOR", "NOR-1", "Titel", "Text")]
    made = _package(setup, tickets=wrong)
    assert made.problems == ("plane: the tracker gave a ticket of another source",)
    assert all(d.source_id == "pkg" for d in made.documents)


def test_a_ticket_held_by_the_rule_stays_out(setup) -> None:
    def tickets(rule, scope, source, cancelled):
        return [TrackerItem("plane", "NOR", "NOR-9", "Kellerhof Vergleich", "Karten."),
                TrackerItem("plane", "NOR", "NOR-10", "Zugang", "password: hunter22"),
                TrackerItem("plane", "NOR", "NOR-11", "Fotos", "40 Stück.")]
    made = _package(setup, sources=("plane",), tickets=tickets)
    assert [d.where for d in made.documents] == ["NOR-11"]
    assert made.review()["held_whole"] == 2


def test_the_packer_checks_a_ticket_source_again_before_asking_the_tracker(setup) -> None:
    from local_call_assistant.live_help.rule import CallScope
    rule = parse_rule({"clients": [{"id": "nordlicht", "names": ["Nordlicht"]},
                                   {"id": "kellerhof", "names": ["Kellerhof"]}],
                       "sources": [{"id": "kh", "kind": "tracker", "client": "kellerhof",
                                    "project": "KH"},
                                   {"id": "nolabel", "kind": "tracker", "project": "NL"}]})
    asked = []
    # Made by hand, past call_scope, which would refuse both sources outright.
    made = build(rule, CallScope("nordlicht", frozenset({"kh", "nolabel"})),
                 lambda r, s, src, c: asked.append(src) or [])
    assert asked == [] and made.documents == ()
    assert made.review()["held_reasons"] == {Held.OTHER_CLIENT.value: 1, Held.UNLABELLED.value: 1}


def test_the_package_has_limits(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packing, "MAX_DOCUMENTS", 3)
    made = _package(setup)
    # The third file is held. The next usable page still fits.
    assert [d.where for d in made.documents] == [
        "people/lena.md", "project/decisions.md", "project/hosting.md"]
    assert made.review()["held_reasons"] == {Held.CREDENTIALS.value: 1}
    assert "Only the first 3 usable files were taken in." in made.review()["limit"]


# ----- choosing and searching ---------------------------------------------------------

def test_only_ticked_pages_are_searchable(setup) -> None:
    made = _package(setup)
    photos = {d.id for d in made.documents if any("Fotos" in p for p in d.passages)}
    assert len(photos) >= 3
    made.choose(photos | {"no-such-id"})
    assert made.excluded == photos
    index = made.start()
    assert all(f.document.id not in photos for f in search(made, index, "Fotos Lofoten Bilder"))
    assert index.size == sum(len(d.passages) for d in made.chosen())


def test_search_finds_meeting_notes_and_tickets_with_source_and_date(setup) -> None:
    made = _package(setup)
    found = search(made, made.start(), "Wann kommen die Fotos?")
    shown = [f.shown() for f in found]
    assert shown[0]["where"] == "project/meeting-2026-12-17.md"
    assert "NOR-3" in {s["where"] for s in shown}
    assert all({"source", "where", "title", "changed", "passage", "text"} <= set(s) for s in shown)


def test_a_ticket_number_is_searched_as_one_term(setup) -> None:
    made = _package(setup)
    found = search(made, made.start(), "Was ist mit NOR-5?")
    assert found and {f.document.where for f in found} == {"NOR-5"}
    assert search_terms("Was ist mit NOR-5?") == ["nor-5"]


def test_search_words_can_never_be_search_operators() -> None:
    index = Index([Passage("d1", 1, "Zeitplan", "Start am 22. März"),
                   Passage("d2", 1, "Offer", "NOT this OR that")])
    for words in ('title:Zeitplan', '"', '*', 'NOT', 'a OR b', 'NEAR(start märz)', '^start',
                  "start' OR 1=1 --", "{title} : start", "(((", "-start", "NOT-3", "or-12",
                  "AND-1 NEAR-2"):
        index.search(words)  # never an FTS5 syntax error
    assert match_query('title:Zeitplan" OR *') == '"titl"* OR "zeitpla"*'
    assert [h.document for h in index.search("not")] == []  # a filler word, not an operator
    assert [h.document for h in index.search("title:zeitplan")] == ["d1"]


def test_a_ticket_number_is_one_phrase_also_with_digits_in_its_key() -> None:
    index = Index([Passage("d1", 1, "Fotos", "NOR photos 5"), Passage("d2", 1, "NOR-5", "Karten"),
                   Passage("d3", 1, "Termine", "Version 5 und N1"), Passage("d4", 1, "N1-5", "x")])
    assert [h.document for h in index.search("NOR-5")] == ["d2"]  # not "nor" and "5" apart
    assert [h.document for h in index.search("N1-5")] == ["d4"]
    assert search_terms("N1-5 und covid-19") == ["n1-5", "covid-19"]


def test_word_endings_and_umlauts_still_match() -> None:
    index = Index([Passage("d1", 1, "Fotos", "Die Bilder kommen bis Ende Januar"),
                   Passage("d2", 1, "Prüfung", "Barrierefreiheit prüfen")])
    assert [h.document for h in index.search("Foto")] == []  # short words are exact
    assert [h.document for h in index.search("Fotografen")] == []
    assert [h.document for h in index.search("Bildern")] == ["d1"]
    assert [h.document for h in index.search("prufen")] == ["d2"]


def test_long_passages_are_cut_for_the_screen() -> None:
    index = Index([Passage("d1", 1, "Lang", " ".join(["Wort"] * 500))])
    assert index.search("Wort")[0].text.endswith("…")
    assert len(index.search("Wort")[0].text.split()) == 201


# ----- Plane --------------------------------------------------------------------------

PROJECT = "0b8f2f5e-5f3a-4b7b-9f43-2a3c4d5e6f70"
ITEM = "1c8f2f5e-5f3a-4b7b-9f43-2a3c4d5e6f71"


class FakePlane:
    def __init__(self, pages: dict[str, object]) -> None:
        self.pages, self.asked = pages, []

    def __call__(self, path: str) -> object:
        self.asked.append(path)
        base = path.split("?")[0]
        if base not in self.pages:
            raise AssertionError(f"unexpected request {path}")
        answer = self.pages[base]
        return answer(path) if callable(answer) else answer


ME_PROJECT = "9b8f2f5e-5f3a-4b7b-9f43-2a3c4d5e6f70"
PROJECT_PATH = f"/api/v1/workspaces/my-workspace/projects/{PROJECT}/"


def _plane(get, cancelled=lambda: False) -> Plane:
    return Plane("my-workspace", get, {"NOR": PROJECT, "ME": ME_PROJECT}, True, cancelled)


def _plane_answers(**ticket: object) -> dict[str, object]:
    base = f"/api/v1/workspaces/my-workspace/projects/{PROJECT}/work-items/"
    item = {"id": ITEM, "project": PROJECT, "sequence_id": 3, "name": "Fotos einbinden",
            "description_html": "<p>40 Fotos bis Ende Januar.</p><p>Größe höchstens 300 KB.</p>",
            "updated_at": "2026-12-18T10:22:31.123Z", "labels": [{"name": "content"}], **ticket}

    def items(path: str) -> object:
        if "cursor=" in path:
            return {"results": [dict(item, id=ITEM[:-1] + "2", sequence_id=4, name="Karten")],
                    "next_page_results": False}
        return {"results": [item], "next_cursor": "100:1:0", "next_page_results": True}

    return {PROJECT_PATH: {"id": PROJECT, "identifier": "NOR", "name": "Website"},
            base: items,
            f"{base}{ITEM}/comments/": {"results": [{"comment_html": "<p>Lena schickt sie.</p>"}],
                                         "next_page_results": False},
            f"{base}{ITEM[:-1]}2/comments/": {"results": [], "next_page_results": False}}


def test_plane_tickets_come_with_comments_labels_dates_and_pages(setup) -> None:
    fake = FakePlane(_plane_answers())
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    items = list(_plane(fake).items(setup.rule, scope, setup.rule.source("plane")))
    assert [(i.key, i.title, i.changed, i.labels) for i in items] == [
        ("NOR-3", "Fotos einbinden", "2026-12-18", ("content",)),
        ("NOR-4", "Karten", "2026-12-18", ("content",))]
    assert items[0].text == "40 Fotos bis Ende Januar.\n\nGröße höchstens 300 KB.\n\nLena schickt sie."
    assert any("cursor=100%3A1%3A0" in path for path in fake.asked)
    # Only this project and its tickets: never the workspace's list of all projects.
    assert all(path.startswith(PROJECT_PATH) for path in fake.asked)
    assert items[0].raw.startswith("<p>40 Fotos")
    made = build(setup.rule, scope, lambda r, s, src, c: _plane(fake).items(r, s, src))
    assert [len(d.passages) for d in made.documents] == [4, 3]  # NOR-4 has no comment


def test_the_private_todos_and_other_clients_are_never_requested(setup) -> None:
    fake = FakePlane(_plane_answers())
    mine = call_scope(setup.rule, "mine", {"todos"})
    with pytest.raises(TrackerError, match="never-list"):
        list(_plane(fake).items(setup.rule, mine, setup.rule.source("todos")))
    other = call_scope(setup.rule, "kellerhof", {"kellerhof-notes"})
    with pytest.raises(TrackerError, match="not in the package"):
        list(_plane(fake).items(setup.rule, other, setup.rule.source("plane")))
    forged = setup.rule.source("plane").__class__("plane", setup.rule.source("plane").kind,
                                                  "nordlicht", project="ME")
    with pytest.raises(TrackerError, match="not a tracker source of the settings"):
        list(_plane(fake).items(setup.rule, call_scope(setup.rule, "nordlicht",
                                                                 {"plane"}), forged))
    assert fake.asked == []


def test_a_ticket_body_with_a_key_is_held_by_the_reader(setup) -> None:
    fake = FakePlane(_plane_answers(description_html="<h2>Password</h2><p>hunter22</p>"))
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    made = build(setup.rule, scope, lambda r, s, src, c: _plane(fake).items(r, s, src))
    assert made.documents == ()  # both tickets carry the body
    assert made.review()["held_reasons"] == {Held.CREDENTIALS.value: 2}
    assert "hunter22" not in json.dumps(made.review())


def test_stored_html_is_checked_as_well_as_the_text_made_from_it(setup) -> None:
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    for html in ('<p>Karten.</p><p><img alt="wie bei Kellerhof" src="x.png"></p>',
                 "<p><span>Pass</span><span>word: hunter22</span></p>",
                 "<p>Fotos</p><!-- password: hunter22 -->"):
        fake = FakePlane(_plane_answers(description_html=html))
        made = build(setup.rule, scope, lambda r, s, src, c: _plane(fake).items(r, s, src))
        assert made.documents == (), html
        assert "hunter22" not in json.dumps(made.review())


def test_a_plane_project_needs_its_id_in_the_settings(setup) -> None:
    fake = FakePlane(_plane_answers())
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    with pytest.raises(TrackerError, match="not in config.toml"):
        list(Plane("my-workspace", fake, {}).items(setup.rule, scope, setup.rule.source("plane")))
    assert fake.asked == []


def test_an_ended_package_makes_no_request_more(setup) -> None:
    fake = FakePlane(_plane_answers())
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    ended = []
    tickets = _plane(fake, cancelled=lambda: bool(ended)).items(setup.rule, scope,
                                                                setup.rule.source("plane"))
    next(tickets)
    ended.append(True)
    asked = len(fake.asked)
    with pytest.raises(TrackerError, match="ended"):
        list(tickets)
    assert len(fake.asked) == asked


@pytest.mark.parametrize("change", [
    {"project": {"id": PROJECT, "identifier": "ME"}},
    {"project": {"id": ME_PROJECT, "identifier": "NOR"}},
    {"project": "not a project"},
    {"ticket": {"project": ME_PROJECT}},
    {"ticket": {"project": None}},
    {"ticket": {"id": "../x"}},
    {"ticket": {"sequence_id": True}},
    {"ticket": {"sequence_id": "3"}},
    {"ticket": {"labels": ["no-calls"]}},
    {"ticket": {"labels": None}},
    {"ticket": {"labels": [{"name": "content"}, {"id": "x"}]}},
    {"ticket": {"description_html": ["<p>x</p>"]}},
    {"ticket": {"name": {"text": "Kellerhof"}}},
    {"ticket": {"name": "  "}},
    {"ticket": {"labels": [{"name": " "}]}},
])
def test_odd_plane_answers_stop_the_source(setup, change: dict) -> None:
    answers = _plane_answers(**change.get("ticket", {}))
    if "project" in change:
        answers[PROJECT_PATH] = change["project"]
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    with pytest.raises(TrackerError):
        list(_plane(FakePlane(answers)).items(setup.rule, scope, setup.rule.source("plane")))


def test_plane_lists_have_a_page_limit(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = _plane_answers()
    base = f"/api/v1/workspaces/my-workspace/projects/{PROJECT}/work-items/"
    answers[base] = {"results": [], "next_cursor": "1:1:0", "next_page_results": True}
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    with pytest.raises(TrackerError, match="more pages"):
        list(_plane(FakePlane(answers)).items(setup.rule, scope, setup.rule.source("plane")))


KEY = "plane_api_0123456789abcdef"


class FakeOpener:
    def __init__(self, answers: list[object]) -> None:
        self.answers, self.requests = answers, []

    def open(self, request, timeout: float):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)


def _http_error(code: int, retry: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if retry is not None:
        headers["Retry-After"] = retry
    return urllib.error.HTTPError(f"https://api.plane.so/x?key={KEY}", code, "no", headers,
                                  io.BytesIO(KEY.encode()))


def test_the_key_goes_only_to_the_api_and_never_into_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    opener = FakeOpener([_http_error(429, "7"), b'{"results": []}', _http_error(401)])
    handlers_used = []
    monkeypatch.setattr(plane_module.urllib.request, "build_opener",
                        lambda *handlers: handlers_used.extend(handlers) or opener)
    waited = []
    get = https_get(PlaneSettings("https://api.plane.so", "my-workspace", KEY), sleep=waited.append)
    assert get("/api/v1/workspaces/my-workspace/projects/") == {"results": []}
    assert sum(waited) == 7.0 and max(waited) <= 0.5  # in short steps, so End need not wait
    assert handlers_used == [_NoRedirect]  # the only way redirects are turned off
    request = opener.requests[0]
    assert request.full_url == "https://api.plane.so/api/v1/workspaces/my-workspace/projects/"
    assert request.get_header("X-api-key") == KEY
    with pytest.raises(TrackerError) as error:
        get("/api/v1/workspaces/my-workspace/projects/")
    assert str(error.value) == "Plane answered 401" and KEY not in repr(error.value)
    with pytest.raises(TrackerError, match="outside the API"):
        get("//evil.example/api/v1/")
    assert KEY not in repr(PlaneSettings("https://api.plane.so", "my-workspace", KEY))


def test_ending_the_package_stops_a_retry_wait_and_the_retry(monkeypatch) -> None:
    opener = FakeOpener([_http_error(429, "30"), b'{"results": []}'])
    monkeypatch.setattr(plane_module.urllib.request, "build_opener", lambda *handlers: opener)
    ended, waited = [], []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        ended.append(True)  # the user ends the package during the wait

    get = https_get(PlaneSettings("https://api.plane.so", "my-workspace", KEY), sleep=sleep,
                    cancelled=lambda: bool(ended))
    with pytest.raises(TrackerError, match="ended"):
        get("/api/v1/workspaces/my-workspace/projects/")
    assert len(opener.requests) == 1 and waited == [0.5]


def test_the_folder_walk_stops_when_the_package_ends(setup) -> None:
    from local_call_assistant.live_help.reader import walk_source
    from local_call_assistant.live_help.rule import Mode
    rule = parse_rule({"clients": [{"id": "nordlicht", "names": ["Nordlicht"]}],
                       "sources": [{"id": "flat", "kind": "folder", "client": "nordlicht",
                                    "path": (setup.root / "project").as_posix()}]})
    scope = call_scope(rule, "nordlicht", {"flat"})  # many files in one folder
    ended = []
    readings = walk_source(rule, scope, Mode.ASK, "flat", lambda: bool(ended))
    next(readings)
    ended.append(True)
    assert list(readings) == []


def test_redirects_are_never_followed() -> None:
    with pytest.raises(TrackerError, match="redirect"):
        _NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example/")


@pytest.mark.parametrize("origin, workspace, key", [
    ("http://api.plane.so", "my-workspace", KEY), ("https://api.plane.so/x", "my-workspace", KEY),
    ("https://user@api.plane.so", "my-workspace", KEY), ("https://api.plane.so", "../x", KEY),
    ("https://api.plane.so", "my-workspace", ""), ("https://api.plane.so", "my-workspace", "a b")])
def test_plane_settings_are_checked(origin: str, workspace: str, key: str) -> None:
    with pytest.raises(TrackerError):
        PlaneSettings(origin, workspace, key)


# ----- the desk -----------------------------------------------------------------------

class Later:
    """Runs packing, and timers, when the test says so, as the threads would."""

    def __init__(self) -> None:
        self.jobs, self.timers, self.cancelled = [], [], []

    def __call__(self, work) -> None:
        self.jobs.append(work)

    def timer(self, seconds: float, work):
        self.timers.append((seconds, work))
        number = len(self.timers) - 1
        return lambda: self.cancelled.append(number)

    def run_all(self) -> None:
        while self.jobs:
            self.jobs.pop(0)()


def _desk(setup, clock=lambda: 0.0, tickets=_tickets) -> tuple[Desk, Later]:
    later = Later()
    return Desk(setup.settings, tickets, clock=clock, run=later, later=later.timer), later


def _pack(desk: Desk, client: str, sources: list[str]) -> dict:
    """As the page does it: with the generation it saw when the sources were picked."""
    return desk.pack(client, sources, desk.state().get("generation", 0))


def _packed(desk: Desk, later: Later, client="nordlicht", sources=("pkg",)) -> int:
    generation = _pack(desk, client, list(sources))["generation"]
    later.run_all()
    return generation


def test_from_pick_to_search_to_end(setup) -> None:
    desk, later = _desk(setup)
    state = desk.state()
    assert state["stage"] == "pick" and state["clients"] == ["mine", "nordlicht", "kellerhof"]
    sources = desk.sources("nordlicht")
    assert [s["id"] for s in sources["sources"]] == ["pkg", "plane", "own-notes", "todos"]
    assert sources["unlabelled"] == 1
    packing_state = _pack(desk, "nordlicht", ["pkg", "plane"])
    assert packing_state["stage"] == "packing"
    generation = packing_state["generation"]
    with pytest.raises(DeskError):
        desk.search(generation, "Fotos")
    later.run_all()
    review = desk.state()
    assert review["stage"] == "review" and "clients" not in review  # no other client is listed
    assert review["generation"] == generation
    with pytest.raises(DeskError, match="start the package"):
        desk.search(generation, "Fotos")
    offer = next(d["id"] for d in review["documents"] if d["where"] == "project/offer.md")
    assert desk.start(generation, [offer])["stage"] == "searching"
    with pytest.raises(DeskError):
        desk.choose(generation, [])  # the choice is fixed once the package is searchable
    found = desk.search(generation, "Festpreis Angebot Stunde")["found"]
    assert "project/offer.md" not in {f["where"] for f in found}
    ended = desk.end(generation)
    assert ended["stage"] == "pick" and ended["ended"].startswith("The package was ended")
    with pytest.raises(DeskError):
        desk.search(generation, "Fotos")


def test_the_choice_that_comes_with_start_is_the_one_used(setup) -> None:
    desk, later = _desk(setup)
    generation = _packed(desk, later)
    documents = desk.state()["documents"]
    offer = next(d["id"] for d in documents if d["where"] == "project/offer.md")
    desk.choose(generation, [])  # an earlier choice that arrives late changes nothing
    desk.start(generation, [offer])
    assert offer not in {d["id"] for d in desk.state()["documents"] if d["chosen"]}
    desk.start(generation, [d["id"] for d in documents])  # a second Start changes nothing
    assert desk.search(generation, "Festpreis")["found"] == []


def test_an_old_page_cannot_act_on_a_newer_package(setup) -> None:
    desk, later = _desk(setup)
    old = _packed(desk, later)
    new = _packed(desk, later, "mine", ("own-notes",))
    assert new != old
    for action in (lambda: desk.choose(old, []), lambda: desk.start(old, []),
                   lambda: desk.search(old, "Agenda"), lambda: desk.end(old)):
        with pytest.raises(DeskError, match="changed"):
            action()
    assert desk.state()["stage"] == "review" and desk.state()["client"] == "mine"


def test_no_sources_are_listed_while_a_package_is_open(setup) -> None:
    desk, later = _desk(setup)
    _pack(desk, "nordlicht", ["pkg"])
    with pytest.raises(DeskError, match="end the package first"):
        desk.sources("kellerhof")
    later.run_all()
    with pytest.raises(DeskError, match="end the package first"):
        desk.sources("kellerhof")


def test_a_source_whose_name_says_too_much_is_shown_neutrally(setup) -> None:
    setup.settings.write_text(setup.settings.read_text().replace('id = "own-notes"',
                                                                 'id = "kellerhof-old"'), encoding="utf-8")
    desk, later = _desk(setup)
    listed = desk.sources("nordlicht")["sources"]
    named = {s["id"]: s["name"] for s in listed}
    assert named["kellerhof-old"].startswith("source ") and named["todos"].startswith("source ")
    assert named["pkg"] == "pkg"
    generation = _packed(desk, later, sources=("pkg", "kellerhof-old"))
    desk.start(generation, [])
    shown = json.dumps([desk.state(), desk.search(generation, "Agenda questions")])
    assert "kellerhof" not in shown.lower()
    assert '"habits.md"' in shown or "habits.md" in shown


def test_search_everything_reads_every_own_and_client_source_and_nothing_else(setup) -> None:
    asked = []

    def tickets(rule, scope, source, cancelled):
        asked.append(source.id)
        return _tickets(rule, scope, source)

    desk, later = _desk(setup, tickets=tickets)
    generation = _packed(desk, later, sources=("pkg",))  # the package: one source only
    with pytest.raises(DeskError, match="start the package"):
        desk.everything(generation)
    desk.start(generation, [])
    with pytest.raises(DeskError, match="read everything first"):
        desk.search(generation, "Agenda", everything=True)
    assert desk.everything(generation)["everything"] == {"stage": "reading", "count": 0}
    desk.everything(generation)  # a second press starts nothing more
    assert len(later.jobs) == 1
    later.run_all()
    everything = desk.state()["everything"]
    assert everything["stage"] == "ready"
    assert everything["held_reasons"] == {Held.CREDENTIALS.value: 1, Held.FINANCE.value: 1,
                                          Held.OTHER_CLIENT.value: 1, Held.HEALTH.value: 1,
                                          Held.PRIVATE_TODOS.value: 1}
    assert asked == ["plane"]  # never the to-dos, never another client's tracker
    assert desk.search(generation, "Agenda questions")["found"] == []  # not in the package
    found = desk.search(generation, "Agenda questions", everything=True)
    assert found["everything"] and [f["where"] for f in found["found"]] == ["habits.md"]
    shown = json.dumps([desk.state(), found], ensure_ascii=False).lower()
    assert "kellerhof" not in shown and "karten wie bei uns" not in shown
    words = desk.search(generation, "Karten wie bei uns", everything=True)["found"]
    assert all(f["where"] != "notes.md" for f in words)  # Kellerhof's own notes stay out


def test_ending_the_package_ends_everything_too(setup) -> None:
    asked = []

    def tickets(rule, scope, source, cancelled):
        asked.append(source.id)
        return []

    desk, later = _desk(setup, tickets=tickets)
    generation = _packed(desk, later, sources=("pkg",))
    desk.start(generation, [])
    desk.everything(generation)
    desk.end(generation)
    later.run_all()  # the reading starts only now, after the end
    assert asked == [] and desk._everything is None
    generation = _packed(desk, later, sources=("pkg",))
    desk.start(generation, [])
    with pytest.raises(DeskError, match="changed"):
        desk.everything(generation - 1)


def test_everything_read_just_as_the_package_ended_is_thrown_away(setup, monkeypatch) -> None:
    desk, later = _desk(setup)
    generation = _packed(desk, later, sources=("pkg",))
    desk.start(generation, [])
    real = packing.build

    def build_then_end(*args, **kwargs):
        made = real(*args, **kwargs)
        desk.end(generation)
        return made

    indexed = []
    real_index = packing.Index

    def counting(passages):
        def counted():
            for passage in passages:
                indexed.append(passage)
                yield passage
        return real_index(counted())

    monkeypatch.setattr(packing, "Index", counting)
    monkeypatch.setattr(packing, "build", build_then_end)
    desk.everything(generation)
    later.run_all()
    assert indexed == [] and desk._everything is None  # not one passage indexed after End
    monkeypatch.setattr(packing, "build", real)
    _packed(desk, later, sources=("pkg",))  # a fresh package, without everything
    assert desk.state()["everything"] is None


def test_a_stale_picker_cannot_replace_a_newer_package(setup) -> None:
    desk, later = _desk(setup)
    seen = desk.state()["generation"]  # two tabs show the picker
    desk.pack("nordlicht", ["pkg"], seen)  # the first one packs
    later.run_all()
    with pytest.raises(DeskError, match="changed"):
        desk.pack("mine", ["own-notes"], seen)  # the second one, still on the old picker
    assert desk.state()["client"] == "nordlicht"


def test_ending_cancels_the_timer_which_holds_no_package(setup) -> None:
    desk, later = _desk(setup)
    generation = _packed(desk, later)
    desk.end(generation)
    assert later.cancelled == [0]
    import inspect
    held = inspect.getclosurevars(later.timers[0][1]).nonlocals
    assert all(not isinstance(v, packing.Package) for v in held.values())


def test_everything_keeps_the_rule_of_the_call(setup) -> None:
    (setup.tmp / "own" / "comparison.md").write_text("# Vergleich\n\nBei Kellerhof lief es so.", encoding="utf-8")
    desk, later = _desk(setup)
    generation = _packed(desk, later)
    desk.start(generation, [])
    # During the call the settings change: Kellerhof is no longer a client.
    text = setup.settings.read_text()
    text = text.replace('[[clients]]\nid = "kellerhof"\nnames = ["Kellerhof"]\n', "")
    text = text.replace('client = "kellerhof"', 'client = "nordlicht"')
    setup.settings.write_text(text, encoding="utf-8")
    desk.everything(generation)
    later.run_all()
    found = desk.search(generation, "Vergleich lief", everything=True)["found"]
    assert all(f["where"] != "comparison.md" for f in found)


def test_names_with_separators_and_tracker_keys_are_checked_as_names(setup) -> None:
    rule = parse_rule({"clients": [{"id": "nordlicht", "names": ["Nordlicht"]},
                                   {"id": "blue", "names": ["Blue River"]},
                                   {"id": "kellerhof", "names": ["Kellerhof"]}],
                       "sources": [{"id": "blue-river-archive", "kind": "folder", "client": "mine",
                                    "path": (setup.tmp / "own").as_posix()},
                                   {"id": "old-tickets", "kind": "tracker", "client": "mine",
                                    "project": "KELLERHOF"}]})
    asked = []
    scope = call_scope(rule, "nordlicht", {"blue-river-archive", "old-tickets"})
    made = build(rule, scope, lambda r, s, src, c: asked.append(src) or [])
    assert made.names["blue-river-archive"].startswith("source ")
    assert asked == [] and made.review()["held_reasons"] == {Held.OTHER_CLIENT.value: 1}


def test_another_clients_source_cannot_be_packed(setup) -> None:
    desk, later = _desk(setup)
    for client, sources in (("nordlicht", ["kellerhof-notes"]), ("nordlicht", ["loose"]),
                            ("nordlicht", ["nothing"]), ("nobody", ["pkg"]),
                            ("nordlicht", [])):
        with pytest.raises(DeskError):
            _pack(desk, client, sources)
    assert later.jobs == []
    with pytest.raises(DeskError):
        desk.sources("nobody")
    assert "kellerhof-notes" not in json.dumps(desk.sources("nordlicht"))


def test_the_todos_source_can_be_picked_but_packs_nothing(setup) -> None:
    desk, later = _desk(setup)
    _packed(desk, later, "mine", ("todos", "own-notes"))
    state = desk.state()
    assert [d["where"] for d in state["documents"]] == ["habits.md"]
    assert state["held_reasons"] == {Held.PRIVATE_TODOS.value: 1}
    assert state["problems"] == []  # refused before the tracker was even asked


def test_ending_a_package_stops_its_reading(setup) -> None:
    asked = []

    def tickets(rule, scope, source, cancelled):
        asked.append(source.id)
        return []

    desk, later = _desk(setup, tickets=tickets)
    for sources in (["plane"], ["plane", "pkg"]):
        generation = _pack(desk, "nordlicht", sources)["generation"]
        desk.end(generation)
        later.run_all()
        assert asked == [] and desk.state()["stage"] == "pick"


def test_a_package_ended_just_as_its_packing_finished_is_thrown_away(setup, monkeypatch) -> None:
    desk, later = _desk(setup)
    real = packing.build

    def build_then_end(*args, **kwargs):
        made = real(*args, **kwargs)
        desk.end(desk._generation)  # the user ends it after the last page, before it is kept
        return made

    monkeypatch.setattr(packing, "build", build_then_end)
    _pack(desk, "nordlicht", ["pkg"])
    later.run_all()
    assert desk.state()["stage"] == "pick" and desk._package is None


def test_a_package_replaced_while_packing_is_thrown_away(setup) -> None:
    desk, later = _desk(setup)
    _pack(desk, "nordlicht", ["pkg"])
    _pack(desk, "mine", ["own-notes"])
    later.run_all()
    assert desk.state()["client"] == "mine"


def test_a_forgotten_package_ends_by_itself(setup) -> None:
    now = [0.0]
    desk, later = _desk(setup, clock=lambda: now[0])
    generation = _packed(desk, later)
    desk.start(generation, [])
    (seconds, work), = later.timers
    assert seconds == packing.MAX_AGE_SECONDS
    work()  # the timer fires, with no page asking
    assert "12 hours" in desk.state()["ended"]
    generation = _packed(desk, later)
    now[0] = packing.MAX_AGE_SECONDS + 1  # also when the timer is late
    with pytest.raises(DeskError):
        desk.start(generation, [])
    later.timers[-1][1]()  # an old timer for a package already gone does nothing
    assert "12 hours" in desk.state()["ended"]


def test_an_old_timer_never_ends_a_newer_package(setup) -> None:
    desk, later = _desk(setup)
    _packed(desk, later)
    _packed(desk, later, "mine", ("own-notes",))
    later.timers[0][1]()  # the first package's timer
    assert desk.state()["stage"] == "review" and desk.state()["client"] == "mine"


def test_broken_settings_stop_everything(setup) -> None:
    desk, _ = _desk(setup)
    setup.settings.write_text(SETTINGS.replace('kind = "tracker"', 'kind = "web"', 1), encoding="utf-8")
    state = desk.state()
    assert state["stage"] == "settings" and "cannot be used" in state["problem"]
    with pytest.raises(DeskError):
        _pack(desk, "nordlicht", ["pkg"])
    setup.settings.unlink()
    assert desk.state()["stage"] == "settings"


def test_a_failed_package_is_said_and_nothing_is_kept(setup, monkeypatch) -> None:
    desk, later = _desk(setup)
    monkeypatch.setattr(packing, "build", lambda *a, **k: (_ for _ in ()).throw(MemoryError()))
    _pack(desk, "nordlicht", ["pkg"])
    later.run_all()
    assert desk.state()["ended"] == "the package could not be made (MemoryError)"


def test_search_words_are_bounded(setup) -> None:
    desk, later = _desk(setup)
    generation = _packed(desk, later)
    desk.start(generation, [])
    with pytest.raises(DeskError):
        desk.search(generation, "x" * 2_001)


def test_the_package_ends_with_the_recording_even_with_broken_settings(setup) -> None:
    import threading
    desk, later = _desk(setup)
    _packed(desk, later)
    setup.settings.write_text("[[clients]]\nid = []\n", encoding="utf-8")
    service = SimpleNamespace(live_help=desk, cards={"job": [{}]}, _cards_lock=threading.Lock(),
                              _help_since={"job": 12.0}, _web_confirm=("t", "job", "r", "w"))
    Service.recording_ended(service, "job")  # after every recording, saved or not
    assert desk._package is None and "with the recording" in desk._ended
    assert service.cards == {} and service._web_confirm is None
    assert service._help_since == {}
    processed = []
    Service.recording_saved(SimpleNamespace(_process_if_allowed=processed.append), "job")
    assert processed == ["job"]


def test_a_tracker_error_reaches_the_review_without_details(setup, monkeypatch) -> None:
    from local_call_assistant.live_help.desk import plane_tickets
    monkeypatch.setenv("TEST_PLANE_KEY", "")
    tickets = plane_tickets("https://api.plane.so", "my-workspace", "TEST_PLANE_KEY", True,
                            {"NOR": PROJECT})
    scope = call_scope(setup.rule, "nordlicht", {"plane"})
    with pytest.raises(TrackerUnavailable, match="key is missing"):
        list(tickets(setup.rule, scope, setup.rule.source("plane"), lambda: False))


# ----- settings and the command -------------------------------------------------------

def test_live_help_settings(tmp_path: Path) -> None:
    config = _from_dict(tmp_path, {})
    assert not config.live_help.enabled and config.live_help.rule_file == tmp_path / "live-help.toml"
    config = _from_dict(tmp_path, {"live_help": {"enabled": True, "plane_origin": "https://api.plane.so",
                                                 "plane_workspace": "my-workspace"}})
    assert config.live_help.plane_key_env == "PLANE_API_KEY"
    config = _from_dict(tmp_path, {"live_help": {"plane_projects": {"NOR": PROJECT}}})
    assert config.live_help.plane_projects == {"NOR": PROJECT}
    for wrong in ({"enabled": "yes"}, {"plane_origin": "https://api.plane.so"},
                  {"plane_origin": "http://api.plane.so", "plane_workspace": "x"},
                  {"plane_origin": "https://api.plane.so", "plane_workspace": "../x"},
                  {"plane_key_env": "lower"}, {"plane_comments": 1}, {"other": 1},
                  {"rule_file": ""}, {"plane_projects": {"NOR": "not-a-uuid"}},
                  {"plane_projects": {"../x": PROJECT}}, {"plane_projects": ["NOR"]},
                  {"plane_projects": {"NOR": PROJECT.upper()}}):
        with pytest.raises(ValueError):
            _from_dict(tmp_path, {"live_help": wrong})


def test_the_package_command(setup, capsys) -> None:
    home = setup.tmp / "home"
    home.mkdir()
    (home / "live-help.toml").write_text(setup.settings.read_text(), encoding="utf-8")
    assert main(["--home", str(home), "package", "--client", "nordlicht", "--source", "pkg",
                 "--search", "Wann kommen die Fotos?", "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert len(answer["documents"]) == 11
    assert answer["searches"][0]["found"][0]["where"] == "project/meeting-2026-12-17.md"
    assert main(["--home", str(home), "package", "--client", "nordlicht",
                 "--source", "kellerhof-notes"]) == 2
    assert main(["--home", str(home), "package", "--client", "nordlicht", "--source", "plane"]) == 1
    assert "no tracker is set up" in capsys.readouterr().out


# ----- through the page ---------------------------------------------------------------

def test_the_whole_way_through_the_page(setup, tmp_path: Path) -> None:
    import threading
    import time

    from local_call_assistant.cli import build_pipeline
    from local_call_assistant.config import Config, LiveHelpConfig
    from local_call_assistant.web import auth
    from local_call_assistant.web.auth import Gate
    from local_call_assistant.web.server import PageServer
    from local_call_assistant.web.worker import Worker
    from test_page import PUBLIC, Page

    root = tmp_path / "runtime"
    config = Config(runtime_root=root, live_help=LiveHelpConfig(enabled=True, rule_file=setup.settings))
    worker = Worker(root, lambda root, job: ["true"])
    service = Service(config, build_pipeline(config), worker)
    with PageServer(0, service, Gate(auth.load_or_create_key(root)), PUBLIC) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        page = Page(server, service, root)
        _, headers, _ = page.call("POST", "/api/sign-in", {"key": auth.load_or_create_key(root)})
        page.cookie = headers["set-cookie"].split(";")[0]
        try:
            assert page.json("GET", "/api/live-help")["stage"] == "pick"
            assert page.json("POST", "/api/live-help/pack", {"client": "nordlicht",
                                                             "sources": ["kellerhof-notes"],
                                                             "generation": 0},
                             expect=400)["error"].startswith("the package holds a source")
            page.json("POST", "/api/live-help/pack", {"client": "nordlicht", "sources": ["pkg"]},
                      expect=400)  # without the generation the page saw
            seen = page.json("GET", "/api/live-help")["generation"]
            generation = page.json("POST", "/api/live-help/pack", {"client": "nordlicht",
                                   "sources": ["pkg"], "generation": seen})["generation"]
            deadline = time.monotonic() + 20
            while (state := page.json("GET", "/api/live-help"))["stage"] == "packing":
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert state["stage"] == "review" and len(state["documents"]) == 11
            g = {"generation": generation}
            page.json("POST", "/api/live-help/search", {**g, "words": "Fotos"}, expect=409)
            page.json("POST", "/api/live-help/start", g, expect=400)  # the choice must be said
            page.json("POST", "/api/live-help/start", {**g, "excluded": []})
            found = page.json("POST", "/api/live-help/search", {**g, "words": "Wann kommen die Fotos?"})
            assert found["found"][0]["where"] == "project/meeting-2026-12-17.md"
            page.json("POST", "/api/live-help/search", {**g, "words": 3}, expect=400)
            page.json("POST", "/api/live-help/search", {"generation": "1", "words": "x"}, expect=400)
            page.json("POST", "/api/live-help/search", {"generation": generation + 1, "words": "x"},
                      expect=409)
            page.json("POST", "/api/live-help/everything", g)
            while page.json("GET", "/api/live-help")["everything"]["stage"] == "reading":
                assert time.monotonic() < deadline + 20
                time.sleep(0.05)
            found = page.json("POST", "/api/live-help/search",
                              {**g, "words": "Agenda questions", "everything": True})
            assert [f["where"] for f in found["found"]] == ["habits.md"]
            page.json("POST", "/api/live-help/search", {**g, "words": "x", "everything": 1},
                      expect=400)
            page.json("POST", "/api/live-help/choose", {**g, "excluded": "d1"}, expect=400)
            page.json("POST", "/api/live-help/end", {}, expect=400)
            assert page.json("POST", "/api/live-help/end", g)["stage"] == "pick"
        finally:
            server.shutdown()
            worker.close()


@pytest.mark.parametrize("moved", [False, True])
def test_withdrawn_note_and_custom_inbox_stay_out(setup, spool, recorded, moved):
    from local_call_assistant.integrations.obsidian import render_note, write_note
    from local_call_assistant.transcription import Segment
    from local_call_assistant.web.service import _desk

    inbox = setup.tmp / "own" / "Drafts"
    text = render_note(recorded, [Segment(0, 1, "kingfisher")], None, Path("speech.txt"),
                       spool.consent.get(recorded.job_id))
    note = write_note(inbox, recorded, text)
    spool.withdraw_consent(recorded.job_id)
    if moved:
        note.rename(inbox.parent / "copy.md")
    else:
        (inbox / "draft.md").write_text("kingfisher", encoding="utf-8")
    config = _from_dict(setup.tmp, {"live_help": {"enabled": True},
                                    "obsidian": {"inbox": str(inbox)}})
    rule = _desk(config)._rule()
    package = build(rule, call_scope(rule, "mine", {"own-notes"}))
    assert "kingfisher" not in repr(package)
