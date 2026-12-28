"""The never-list for live help: each forbidden kind stays out, and doubt means no.

Everything here is invented: a made-up laptop with a wiki, three repositories and three
tracker projects, two made-up clients, and planted keys, sick notes and bank details.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from local_call_assistant.live_help import content, reader, rule
from local_call_assistant.live_help.reader import (TrackerItem, allowed_path, is_link, read_file,
                                                   read_item, walk_source)
from local_call_assistant.live_help.rule import (MINE, Held, Mode, RuleError, call_scope, load_rule,
                                                 may_send, parse_rule, path_verdict)

KEY = "sk-ant-api03-Zq8vX2mN4pL7rT1yW9bC5dF3gH6jK0sA"  # invented, the shape of a real key
SICK = "Tobias ist bis 20. Januar krankgeschrieben."
IBAN = "Überweisung an DE44 5001 0517 5407 3249 31 bis Freitag."
OTHER = "Kellerhof zahlt 9.800 Euro für den Relaunch."
GOOD = "Die Testphase beginnt am 14. April, der Start ist am 12. Mai."
MARK = "PLANTED-"  # every forbidden file holds this, so a leak is easy to see

FORBIDDEN = {
    "wiki/10-journal/2026-12-01.md": Held.JOURNAL,
    "wiki/30-areas/health/arzt.md": Held.HEALTH,
    "wiki/30-areas/finance/konto.md": Held.FINANCE,
    "wiki/00-inbox/idee.md": Held.INBOX,
    "wiki/_raw/dump.md": Held.RAW_NOTES,
    "wiki/todos/liste.md": Held.PRIVATE_TODOS,
    "wiki/archive/private/alt.md": Held.NEVER_LISTED,
    "wiki/.env": Held.CREDENTIALS,
    "wiki/.env.local": Held.CREDENTIALS,
    "wiki/server.pem": Held.CREDENTIALS,
    "wiki/id_ed25519": Held.CREDENTIALS,
    "wiki/auth.json": Held.CREDENTIALS,
    "wiki/notes/my-secrets.md": Held.CREDENTIALS,
    "wiki/notes/passwords.md": Held.CREDENTIALS,
    "wiki/tresor.kdbx": Held.CREDENTIALS,
    "wiki/.ssh/config": Held.CREDENTIALS,
    "wiki/.git/config": Held.CREDENTIALS,
    "wiki/20-projects/kellerhof-relaunch.md": Held.OTHER_CLIENT,
    "repo-other/README.md": Held.OTHER_CLIENT,
    "repo-unlabelled/README.md": Held.UNLABELLED,
}
FORBIDDEN_FOLDERS = ("10-journal", "health", "finance", "00-inbox", "_raw", "todos",
                     "private", ".ssh", ".git")


@pytest.fixture
def laptop(tmp_path: Path, handles: bool) -> Path:
    """Every test on the disk runs twice: with folder handles, and the Windows way."""
    for relative in FORBIDDEN:
        _write(tmp_path / relative, f"{MARK}{relative}\n")
    _write(tmp_path / "wiki/20-projects/lighthouse.md",
           "\n\n".join([GOOD, "Acme will Fotos."]))
    _write(tmp_path / "wiki/20-projects/notes-a.md", f"{GOOD}\n\n{SICK}")
    _write(tmp_path / "wiki/20-projects/notes-b.md", f"{GOOD}\n\n{IBAN}")
    _write(tmp_path / "wiki/20-projects/keyed.md", f"{GOOD}\n\nANTHROPIC_KEY=\n\n{KEY}")
    _write(tmp_path / "wiki/20-projects/mixed.md", f"{OTHER}\n\nBid is 8000.")
    _write(tmp_path / "wiki/50-people/jana.md", "Jana mag kurze Calls.")
    _write(tmp_path / "wiki/20-projects/hidden.md", f"---\ntags: [no-calls]\n---\n{MARK}tag")
    _write(tmp_path / "repo-acme/README.md", "Acme Lighthouse: Start am 12. Mai.")
    return tmp_path


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def settings(root: Path, **changes: object) -> dict:
    data = {
        "clients": [{"id": "acme", "names": ["Acme", "Acme GmbH"], "send": True},
                    {"id": "kellerhof", "names": ["Kellerhof"]}],
        "sources": [
            {"id": "wiki", "kind": "folder", "client": MINE, "path": str(root / "wiki"),
             "never": ["archive/private"]},
            {"id": "repo-acme", "kind": "folder", "client": "acme",
             "path": str(root / "repo-acme")},
            {"id": "repo-other", "kind": "folder", "client": "kellerhof",
             "path": str(root / "repo-other")},
            {"id": "repo-unlabelled", "kind": "folder", "path": str(root / "repo-unlabelled")},
            {"id": "plane-acme", "kind": "tracker", "client": "acme", "project": "ACME"},
            {"id": "plane-me", "kind": "tracker", "client": MINE, "project": "ME"},
            {"id": "plane-kh", "kind": "tracker", "client": "kellerhof", "project": "KH"},
        ],
    }
    data.update(changes)
    return data


@pytest.fixture
def the_rule(laptop: Path) -> rule.Rule:
    return parse_rule(settings(laptop))


@pytest.fixture
def scope(the_rule: rule.Rule) -> rule.CallScope:
    return call_scope(the_rule, "acme", {"wiki", "repo-acme", "plane-acme", "plane-me"})


@pytest.fixture(params=[True, False], ids=["handles", "paths"])
def handles(request, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Run the disk tests both ways: with folder handles (Linux) and by path (Windows)."""
    if request.param and not reader.HANDLES:
        pytest.skip("this system has no folder handles")
    monkeypatch.setattr(reader, "HANDLES", request.param)
    return request.param


def _target(fd: int) -> str:
    return os.readlink(f"/proc/self/fd/{fd}")


@pytest.fixture
def touched(monkeypatch: pytest.MonkeyPatch, handles: bool) -> dict[str, list[str]]:
    """The real target of every file opened and every folder listed during a test.

    Read back from the open handle itself, so a name that leads somewhere else is seen.
    """
    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("needs /proc to see what a handle points to")
    seen: dict[str, list[str]] = {"opened": [], "folders": [], "listed": []}
    real_open, real_scandir = os.open, os.scandir

    def spy_open(path, *args, **kwargs):
        fd = real_open(path, *args, **kwargs)
        target = _target(fd)  # a folder goes to "folders"; a file, pipe or anything else is opened
        seen["folders" if stat.S_ISDIR(os.fstat(fd).st_mode) else "opened"].append(target)
        return fd

    def spy_scandir(path="."):
        seen["listed"].append(_target(path) if isinstance(path, int) else os.path.realpath(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(os, "scandir", spy_scandir)
    return seen


# ----- each forbidden kind --------------------------------------------------------------

@pytest.mark.parametrize("mode", [Mode.ASK, Mode.EVERYTHING])
@pytest.mark.parametrize("relative,held", sorted(FORBIDDEN.items()))
def test_each_forbidden_file_is_held_without_being_opened(
        laptop, the_rule, scope, touched, relative, held, mode) -> None:
    reading = read_file(the_rule, scope, mode, str(laptop / relative))
    assert reading.passages == ()
    assert [h.held for h in reading.held_back] == [held]
    assert touched["opened"] == []


def test_search_everything_never_lists_or_opens_a_forbidden_place(
        laptop, the_rule, scope, touched) -> None:
    readings = [r for s in ("wiki", "repo-acme", "repo-other", "repo-unlabelled")
                for r in walk_source(the_rule, scope, Mode.EVERYTHING, s)]
    used = "\n".join(p for r in readings for p in r.passages)
    assert MARK not in used and KEY not in used
    for leak in (SICK, IBAN, OTHER, "Bid is 8000."):
        assert leak not in used
    assert GOOD in used and "Jana mag kurze Calls." in used
    assert "Acme Lighthouse: Start am 12. Mai." in used  # this client's own repository
    opened = {Path(p).relative_to(os.path.realpath(laptop)).as_posix() for p in touched["opened"]}
    assert opened == {"wiki/20-projects/lighthouse.md", "wiki/50-people/jana.md",
                      "wiki/20-projects/hidden.md", "wiki/20-projects/mixed.md",
                      "wiki/20-projects/keyed.md", "wiki/20-projects/notes-a.md",
                      "wiki/20-projects/notes-b.md",
                      "repo-acme/README.md"}
    listed = [Path(p).name for p in touched["listed"]]
    assert "20-projects" in listed and "50-people" in listed  # the spy does see listings
    assert not set(listed) & set(FORBIDDEN_FOLDERS)
    assert "repo-other" not in listed and "repo-unlabelled" not in listed


def test_each_bad_passage_is_held_with_its_reason_and_the_rest_stays(
        laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/lighthouse.md"
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == (GOOD, "Acme will Fotos.") and reading.held_back == ()
    for name, held in (("notes-a.md", Held.HEALTH), ("notes-b.md", Held.FINANCE)):
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(laptop / "wiki/20-projects" / name))
        assert reading.passages == () and [h.held for h in reading.held_back] == [held]
    assert all(KEY not in h.where and "Tobias" not in h.where for h in reading.held_back)


def test_another_client_anywhere_in_a_page_holds_all_of_it(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/notes.md"
    for text in (f"Kellerhof\n\nBid is 8000.\n\n{GOOD}", f"{GOOD}\n\nKellerhofs Vertrag läuft."):
        page.write_text(text, encoding="utf-8")
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
        assert reading.passages == () and reading.held_back[0].held is Held.OTHER_CLIENT
    reading = read_item(the_rule, scope, Mode.ASK,
                        item("plane-acme", "ACME", title="Plan", text="Kellerhof\n\nBid is 8000."))
    assert reading.passages == () and reading.held_back[0].held is Held.OTHER_CLIENT


def test_held_things_are_reported_without_their_names(laptop, the_rule, scope) -> None:
    name = laptop / "wiki/20-projects/Kellerhof - Angebot.md"
    _write(name, GOOD)
    for reading in (read_file(the_rule, scope, Mode.EVERYTHING, str(name)),
                    read_item(the_rule, scope, Mode.ASK, item("plane-kh", "KH",
                                                              title="Kellerhof vertraulich"))):
        labels = [reading.where] + [h.where for h in reading.held_back]
        assert reading.held_whole and not any("ellerhof" in x or "Angebot" in x for x in labels)
    walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))
    assert not any("10-journal" in r.where or "ellerhof" in r.where for r in walked)


def test_a_page_marked_no_calls_is_held_whole(laptop, the_rule, scope) -> None:
    reading = read_file(the_rule, scope, Mode.EVERYTHING,
                        str(laptop / "wiki/20-projects/hidden.md"))
    assert reading.passages == () and reading.held_back[0].held is Held.NO_CALLS_TAG


# ----- clients and the package ------------------------------------------------------------

def test_ask_reads_only_the_package(laptop, the_rule) -> None:
    only_repo = call_scope(the_rule, "acme", {"repo-acme"})
    assert read_file(the_rule, only_repo, Mode.ASK, str(laptop / "repo-acme/README.md")).passages
    wiki = read_file(the_rule, only_repo, Mode.ASK, str(laptop / "wiki/50-people/jana.md"))
    assert wiki.held_back[0].held is Held.NOT_PICKED
    assert read_file(the_rule, only_repo, Mode.EVERYTHING,
                     str(laptop / "wiki/50-people/jana.md")).passages


def test_a_call_for_one_client_hides_the_others_and_mine_hides_all(laptop, the_rule) -> None:
    kellerhof = call_scope(the_rule, "kellerhof", set())
    acme_repo = read_file(the_rule, kellerhof, Mode.EVERYTHING, str(laptop / "repo-acme/README.md"))
    assert acme_repo.held_back[0].held is Held.OTHER_CLIENT
    lighthouse = read_file(the_rule, kellerhof, Mode.EVERYTHING,
                           str(laptop / "wiki/20-projects/lighthouse.md"))
    assert "Acme will Fotos." not in lighthouse.passages  # Acme is the other client now
    own = call_scope(the_rule, MINE, set())
    for name in ("repo-acme", "repo-other"):
        held = read_file(the_rule, own, Mode.EVERYTHING, str(laptop / name / "README.md"))
        assert held.held_back[0].held is Held.OTHER_CLIENT


def test_a_package_cannot_hold_another_clients_source(the_rule) -> None:
    with pytest.raises(RuleError):
        call_scope(the_rule, "acme", {"repo-other"})
    with pytest.raises(RuleError):
        call_scope(the_rule, "acme", {"repo-unlabelled"})
    with pytest.raises(RuleError):
        call_scope(the_rule, "nobody", set())
    with pytest.raises(RuleError):
        call_scope(the_rule, "acme", {"no-such-source"})


def test_only_the_users_own_and_allowed_clients_may_go_to_claude(the_rule) -> None:
    sources = {s.id: s for s in the_rule.sources}
    assert may_send(the_rule, sources["wiki"])
    assert may_send(the_rule, sources["repo-acme"])  # send = true in the settings
    assert not may_send(the_rule, sources["repo-other"])  # send left out means no
    assert not may_send(the_rule, sources["repo-unlabelled"])


# ----- tickets ----------------------------------------------------------------------------

def item(source: str, project: str, title: str = "Fotos fehlen", text: str = GOOD,
         labels: tuple[str, ...] = ()) -> TrackerItem:
    return TrackerItem(source, project, f"{project}-1", title, text, labels)


@pytest.mark.parametrize("mode", [Mode.ASK, Mode.EVERYTHING])
def test_tickets(the_rule, scope, mode) -> None:
    allowed = read_item(the_rule, scope, mode, item("plane-acme", "ACME"))
    assert allowed.passages == ("Fotos fehlen", GOOD)
    cases = {
        item("plane-me", "ME"): Held.PRIVATE_TODOS,  # mine and picked, still never
        item("plane-acme", "me"): Held.PRIVATE_TODOS,  # an item claiming the to-do project
        item("plane-kh", "KH"): Held.OTHER_CLIENT,
        item("plane-acme", "KH"): Held.OUTSIDE_SOURCES,  # says another project than its source
        item("nowhere", "ACME"): Held.OUTSIDE_SOURCES,
        item("plane-acme", "ACME", labels=("No-Calls",)): Held.NO_CALLS_TAG,
        item("plane-acme", "ACME", title="Krankmeldung Tobias"): Held.HEALTH,
        item("plane-acme", "ACME", title="Angebot Kellerhof"): Held.OTHER_CLIENT,
        item("plane-acme", "ACME", text=f"{MARK} #no-calls"): Held.NO_CALLS_TAG,
        item("plane-acme", "ACME", title="Notiz #no-calls"): Held.NO_CALLS_TAG,
        item("plane-me", "ACME"): Held.PRIVATE_TODOS,  # from the to-do source, whatever it says
    }
    for ticket, held in cases.items():
        reading = read_item(the_rule, scope, mode, ticket)
        assert reading.passages == () and [h.held for h in reading.held_back] == [held], ticket


def test_a_ticket_keeps_its_good_passages(the_rule, scope) -> None:
    reading = read_item(the_rule, scope, Mode.ASK,
                        item("plane-acme", "ACME", text=f"{GOOD}\n\ncommit e3b0c44298fc1c149afbf4c8996fb92427ae41e4"))
    assert reading.passages == ("Fotos fehlen", GOOD)
    assert [h.held for h in reading.held_back] == [Held.CREDENTIALS]
    sick = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=f"{GOOD}\n\n{SICK}"))
    assert sick.passages == () and sick.held_back[0].held is Held.HEALTH


def test_the_to_do_project_stays_out_even_if_the_settings_forget_it(laptop) -> None:
    the_rule = parse_rule(settings(laptop, never_trackers=[]))
    assert "me" in the_rule.never_trackers


# ----- tricks with paths --------------------------------------------------------------------

@pytest.mark.parametrize("folder,held", [
    ("10-JOURNAL", Held.JOURNAL), ("Journal.", Held.UNSAFE_PATH), ("Journal ", Held.UNSAFE_PATH),
    ("jo\u200burnal", Held.JOURNAL), ("\uff4a\uff4f\uff55\uff52\uff4e\uff41\uff4c", Held.JOURNAL),
    ("Tagebuch", Held.JOURNAL), ("Gesundheit", Held.HEALTH), ("Finanzen", Held.FINANCE),
    ("Posteingang", Held.INBOX), ("00_Inbox", Held.INBOX), ("To-Dos", Held.PRIVATE_TODOS), (".SSH", Held.CREDENTIALS),
    ("KELLERHOF", Held.OTHER_CLIENT), (".ssh.", Held.UNSAFE_PATH), ("Secrets ", Held.UNSAFE_PATH),
])
def test_spelling_does_not_get_past_the_never_list(laptop, the_rule, scope, folder, held) -> None:
    path = str(laptop / "wiki" / folder / "page.md")
    assert path_verdict(the_rule, scope, Mode.EVERYTHING, path).held is held


def test_windows_separators_and_odd_paths(laptop, the_rule, scope) -> None:
    wiki = str(laptop / "wiki")
    windows = os.name == "nt"
    cases = {  # on Linux a backslash is part of a name, so the first ones are not inside the wiki
        wiki + "\\10-journal\\x.md": Held.JOURNAL if windows else Held.OUTSIDE_SOURCES,
        wiki + "\\peer/plan.md": None if windows else Held.OUTSIDE_SOURCES,
        "/\\" + wiki.lstrip("/") + "/page.md": Held.OUTSIDE_SOURCES,
        wiki + "/20-projects/odd\\name.md": None if windows else Held.UNSAFE_PATH,
        wiki + "/20-projects/../10-journal/x.md": Held.OUTSIDE_SOURCES,
        wiki + "/20-projects/page.md:hidden": Held.UNSAFE_PATH,
        "relative/wiki/page.md": Held.OUTSIDE_SOURCES,
        "\\\\server\\share\\wiki\\page.md": Held.OUTSIDE_SOURCES,
        str(laptop / "elsewhere/page.md"): Held.OUTSIDE_SOURCES,
        wiki + "/page\x00.md": Held.OUTSIDE_SOURCES,
        "//" + wiki.lstrip("/") + "/page.md": Held.OUTSIDE_SOURCES,
    }
    for path, held in cases.items():
        assert path_verdict(the_rule, scope, Mode.EVERYTHING, path).held is held, path


def test_a_link_into_a_forbidden_folder_is_not_followed(laptop, the_rule, scope, touched) -> None:
    journal = os.path.realpath(laptop / "wiki/10-journal")
    journal_page = laptop / "wiki/10-journal/2026-12-01.md"
    (laptop / "wiki/20-projects/notes.md").symlink_to(journal_page)
    (laptop / "wiki/20-projects/linked").symlink_to(laptop / "wiki/10-journal")
    (laptop / "wiki/20-projects/outside.md").symlink_to(laptop / "repo-other/README.md")
    for name in ("notes.md", "linked/2026-12-01.md", "outside.md"):
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(laptop / "wiki/20-projects" / name))
        assert reading.held_back[0].held is Held.UNSAFE_PATH, name
    walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))
    assert MARK not in "\n".join(p for r in walked for p in r.passages)
    opened_or_listed = touched["opened"] + touched["listed"] + touched["folders"]
    assert not any(p.startswith(journal) or "repo-other" in p for p in opened_or_listed)


def test_a_root_reached_through_a_link_is_refused(laptop, the_rule, scope, touched) -> None:
    os.rename(laptop / "repo-acme", laptop / "real-acme")
    (laptop / "repo-acme").symlink_to(laptop / "real-acme")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(laptop / "repo-acme/README.md"))
    assert reading.held_back[0].held is Held.UNSAFE_PATH
    walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "repo-acme"))
    assert [h.held for r in walked for h in r.held_back] == [Held.UNSAFE_PATH]
    assert touched["listed"] == [] and touched["opened"] == []


@pytest.mark.parametrize("link", ["root", "above"])
def test_a_link_at_or_above_the_root_is_refused(laptop, touched, link) -> None:
    if link == "root":  # the root itself leads to another client's folder
        (laptop / "alias").symlink_to(laptop / "repo-other")
        root = laptop / "alias"
    else:  # a folder above the root does: the root is a real folder, its parent is not
        (laptop / "alias").symlink_to(laptop)
        root = laptop / "alias/repo-other"
    data = settings(laptop)
    data["sources"].append({"id": "aliased", "kind": "folder", "client": "acme",
                            "path": str(root)})
    the_rule = parse_rule(data)
    scope = call_scope(the_rule, "acme", {"aliased"})
    reading = read_file(the_rule, scope, Mode.ASK, str(root / "README.md"))
    assert reading.passages == () and reading.held_back[0].held is Held.UNSAFE_PATH
    assert list(walk_source(the_rule, scope, Mode.ASK, "aliased"))[0].held_whole
    assert touched["opened"] == [] and touched["listed"] == []


def test_hard_links_and_odd_files_are_refused(laptop, the_rule, scope, touched) -> None:
    folder = laptop / "wiki/20-projects"
    os.link(laptop / "wiki/10-journal/2026-12-01.md", folder / "plan.md")
    os.mkfifo(folder / "pipe.md")  # opening it carelessly would hang
    for name in ("plan.md", "pipe.md"):
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(folder / name))
        assert reading.passages == () and reading.held_back[0].held is Held.UNSAFE_PATH, name
    walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))
    assert MARK not in "\n".join(p for r in walked for p in r.passages)
    journal_file = os.stat(laptop / "wiki/10-journal/2026-12-01.md").st_ino  # one file, two names
    assert not any(os.stat(p).st_ino == journal_file or p.endswith("pipe.md")
                   for p in touched["opened"] + touched["folders"])


class _Stat:
    def __init__(self, attributes: int = 0, tag: int = 0, mode: int = 0o100644) -> None:
        self.st_mode, self.st_file_attributes, self.st_reparse_tag = mode, attributes, tag


def test_windows_junctions_are_links_but_cloud_placeholders_are_not() -> None:
    reparse = 0x400
    assert is_link(_Stat(reparse, 0xA0000003))  # junction
    assert is_link(_Stat(reparse, 0xA000000C))  # symbolic link
    assert is_link(_Stat(reparse, 0x80000013))  # any other kind: refused
    assert not is_link(_Stat(reparse, 0x9000001A))  # cloud file, Proton Drive or OneDrive
    assert not is_link(_Stat(reparse, 0x9000701A))
    assert not is_link(_Stat())


def test_large_binary_and_unknown_files_are_held(laptop, the_rule, scope, monkeypatch) -> None:
    folder = laptop / "wiki/20-projects"
    (folder / "big.md").write_text("a" * 200, encoding="utf-8")
    (folder / "photo.jpg").write_bytes(b"\xff\xd8\xff")
    (folder / "broken.md").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(reader, "MAX_FILE_BYTES", 100)
    for name, held in (("big.md", Held.TOO_LARGE), ("photo.jpg", Held.NOT_TEXT),
                       ("broken.md", Held.UNREADABLE), ("missing.md", Held.UNREADABLE)):
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(folder / name))
        assert reading.passages == () and reading.held_back[0].held is held, name


# ----- doubt means no -------------------------------------------------------------------------

def test_a_check_that_breaks_says_no(laptop, the_rule, scope, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    page = str(laptop / "wiki/50-people/jana.md")
    monkeypatch.setattr(reader, "held_in_text", broken)
    assert read_file(the_rule, scope, Mode.EVERYTHING, page).held_back[0].held is Held.ERROR
    assert read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME")).passages == ()
    monkeypatch.setattr(reader, "_open_root", broken)
    assert read_file(the_rule, scope, Mode.EVERYTHING, page).held_back[0].held is Held.ERROR
    monkeypatch.setattr(rule, "held_by_name", broken)
    assert path_verdict(the_rule, scope, Mode.EVERYTHING, page).held is Held.ERROR
    assert read_file(the_rule, scope, Mode.EVERYTHING, page).held_back[0].held is Held.ERROR


KELLERHOF = {"id": "kellerhof", "names": ["Kellerhof"]}


def test_the_example_settings_themselves_are_accepted(laptop) -> None:
    assert parse_rule(settings(laptop, clients=[{"id": "acme", "names": ["Acme"]}, KELLERHOF]))


@pytest.mark.parametrize("change", [
    {"surprise": 1},
    {"clients": [{"id": "acme", "names": ["Acme"]}, KELLERHOF, {"id": "mine", "names": ["Myself"]}]},
    {"clients": [{"id": "acme", "names": ["A"]}, KELLERHOF]},
    {"clients": [{"id": "acme", "names": []}, KELLERHOF]},
    {"clients": [{"id": "acme", "names": ["Acme"], "send": "yes"}, KELLERHOF]},
    {"clients": [{"id": "acme", "names": ["Acme"]}, KELLERHOF, {"id": "Big Co", "names": ["Big"]}]},
    {"clients": [{"id": "acme", "names": ["Acme"]}, KELLERHOF, {"id": "acme", "names": ["Acmex"]}]},
    {"clients": [{"id": "acme", "names": ["Ac"]}, KELLERHOF]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/vault/10-journal"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/vault/.ssh/x"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/vault/health/2026"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/vault/../x"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/vault\\x"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/\\vault"}]},
    {"sources": [{"id": "a", "kind": "tracker", "client": "mine", "project": "KH"},
                 {"id": "b", "kind": "tracker", "client": "kellerhof", "project": "kh"}]},
    {"sources": [{"id": "a", "kind": "tracker", "client": "mine", "project": "ME "}]},
    {"never_trackers": ["M E"]},
    {"clients": "acme"},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/a"},
                 {"id": "x", "kind": "folder", "client": "mine", "path": "/b"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "//nas/wiki"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "nobody", "path": "/data"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "data"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "\\\\nas\\wiki"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/d", "never": ["../x"]}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/d", "never": ["/x"]}]},
    {"sources": [{"id": "x", "kind": "disk", "client": "mine", "path": "/d"}]},
    {"sources": [{"id": "x", "kind": "tracker", "client": "mine", "project": "A", "path": "/d"}]},
    {"sources": [{"id": "x", "kind": "folder", "client": "mine", "path": "/d", "extra": 1}]},
    {"never_trackers": "ME"},
])
def test_doubtful_settings_are_refused(laptop, change) -> None:
    with pytest.raises(RuleError):
        parse_rule(settings(laptop, **change))


def test_a_missing_or_broken_settings_file_is_refused(tmp_path) -> None:
    with pytest.raises(RuleError):
        load_rule(tmp_path / "missing.toml")
    broken = tmp_path / "broken.toml"
    broken.write_text("[[sources]\n", encoding="utf-8")
    with pytest.raises(RuleError):
        load_rule(broken)


def test_the_settings_file_is_read(tmp_path) -> None:
    path = tmp_path / "live-help.toml"
    path.write_text('[[clients]]\nid = "acme"\nnames = ["Acme"]\n\n[[sources]]\nid = "wiki"\n'
                    f'kind = "folder"\nclient = "mine"\npath = \'{tmp_path}\'\n', encoding="utf-8")
    loaded = load_rule(path)
    assert [s.id for s in loaded.sources] == ["wiki"] and loaded.clients[0].send is False


# ----- the text checks on their own -----------------------------------------------------------

@pytest.mark.parametrize("text", [
    KEY, "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3", "AKIA" + "ABCDEFGHIJKLMNOP",
    "-----BEGIN OPENSSH PRIVATE KEY-----", "API_KEY=abcd1234", "Passwort: Sommer2026",
    'token = "x9y8z7w6"', "plane_api_" + "0123456789abcdef", "Q7v9Lx2Rk4Tz8Wm3Np6Yc1Hb5Gd0Fs",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "wJalrXUtnFEMI-K7MDENG-bPxRfiCY" + "EXAMPLEKEY12", "zQ8vX2mN4pL7rT1yW9bC5dF3_suffix",
    "eyJhbGciOi" + "JIUzI1NiJ9.eyJzdWIiOiIx.abc", "sk-ant-\u200bapi03-Zq8vX2mN4pL7rT1yW9bC5dF3",
])
def test_keys_and_passwords_are_found(text) -> None:
    assert content.has_credential(rule.clean(text))


def test_invisible_characters_do_not_split_a_key(the_rule, scope) -> None:
    split = "AKIA\u200bABCD\u2060EFGH\u200bIJKL\u00adMNOP"
    assert not content.has_credential(split)
    assert content.held_in_text(the_rule, scope, split) is Held.CREDENTIALS


@pytest.mark.parametrize("text", [
    SICK, "Ich war beim Arzt.", "She is on sick leave until Monday.", "Diagnose: Grippe",
    "Está de baixa médica.", "after the surgery", "Sie ist schwanger.",
    "She was diagnosed with the flu.", "my doctor said no", "Die Diagnosen liegen vor.",
])
def test_health_is_found(the_rule, scope, text) -> None:
    assert content.held_in_text(the_rule, scope, text) is Held.HEALTH


@pytest.mark.parametrize("text", [
    IBAN, "Mein Kontostand ist niedrig.", "the payslip for March", "Gehaltsabrechnung Mai",
    "Karte 4111 1111 1111 1111", "Ref 12 4111 1111 1111 1111", "Steuererklärung 2025", "PT50 0002 0123 1234 5678 9015 4",
    "iban de44500105175407324931", "NO93 8601 1117 947",
])
def test_finances_are_found(the_rule, scope, text) -> None:
    assert content.held_in_text(the_rule, scope, text) is Held.FINANCE


@pytest.mark.parametrize("text", [
    GOOD, "Das Angebot liegt bei 18.400 € netto, Änderungen 95 € pro Stunde.",
    "https://github.com/example-org/local-call-assistant/pull/12",
    "Abrechnung nach Aufwand, monatlich.", "The diagnostic log shows a timeout.",
    "Hospitality clients want the launch in May.", "Ruf mich an unter +49 30 1234567.",
    "Acme GmbH will 60 Fotos nachliefern.", "The key point: launch on 12 May.",
    "src/local_call_assistant/live_help/rule.py",
    "Bestellnummer 1234 5678 9012 3456",  # sixteen digits, but no card number
    "Donaudampfschifffahrtsgesellschaft",  # long and varied, but no digit
    "Siehe call-assistant-live-plan-v2 im Ordner.",  # long, with a digit, but not random
    "See 2026-08-04-openviking-extraction-audit.md", "id 3f2b8c1e-9d4a-4e7b-a1c2-5d6e7f8a9b0c",
    "Run claude doctor, then diagnose the error.", "Fehlercode AB12 CDEF 3456 GHIJ 78",
    "a symptom of the cache bug",
    "Kundennummer000000001234 steht auf dem Angebot.",
    "Basic Configuration of the app", "Bearer tokenhandling explained",  # one long piece, little variety
])
def test_ordinary_project_text_passes(the_rule, scope, text) -> None:
    assert content.held_in_text(the_rule, scope, text) is None


def test_a_source_inside_another_needs_both_to_agree(laptop) -> None:
    nested = settings(laptop)
    nested["sources"].append({"id": "shared", "kind": "folder", "client": "kellerhof",
                              "path": str(laptop / "wiki/20-projects/shared")})
    the_rule = parse_rule(nested)
    page = laptop / "wiki/20-projects/shared/plan.md"
    _write(page, "Plan für den Start.")
    scope = call_scope(the_rule, "acme", {"wiki"})
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and reading.held_back[0].held is Held.OTHER_CLIENT


@pytest.mark.parametrize("ticket", [
    TrackerItem("plane-acme", "\uff21\uff23\uff2d\uff25", "\uff21\uff23\uff2d\uff25-\uff11", "R", "x"),
    TrackerItem("plane-acme", "ACME", "ACME-\u0661", "Review", "x"),
    TrackerItem("plane-acme", "\uff21\uff23\uff2d\uff25", "\uff21\uff23\uff2d\uff25-1", "R", "x"),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Plan", "Bid is 8000.", ("Gesundheit Tobias",)),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Review", "x", "no-calls"),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Plan", "Bid is 8000.", ("Kellerhof",)),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Plan", "Kellerhof salary\n\nBid is 8000."),
    TrackerItem("plane-acme", "ACME", "ME-1", "Review", "Private task"),
    TrackerItem("plane-acme", "ACME", "KH-2", "Review", "Other project"),
    TrackerItem("plane-acme", "ACME", "Kellerhof confidential", "Review", "x"),
    TrackerItem("plane-acme", "ME ", "ME -1", "Review", "x"),
    TrackerItem("plane-acme", "ACME", "ACME-1-2", "Review", "x"),
])
def test_a_ticket_that_contradicts_itself_is_held(the_rule, scope, ticket) -> None:
    reading = read_item(the_rule, scope, Mode.EVERYTHING, ticket)
    assert reading.passages == () and reading.held_whole
    assert reading.held_back[0].held in {Held.PRIVATE_TODOS, Held.OUTSIDE_SOURCES,
                                         Held.UNREADABLE, Held.OTHER_CLIENT, Held.NO_CALLS_TAG,
                                         Held.HEALTH}
    assert ticket.key not in reading.where and "8000" not in str(reading)


@pytest.mark.parametrize("relative,held", [
    ("10-keys/plan.md", Held.CREDENTIALS), ("10-auth.json", Held.CREDENTIALS),
    ("10-.env.local.json", Held.CREDENTIALS), ("keys.md", Held.CREDENTIALS),
    ("raw notes/dump.md", Held.RAW_NOTES), ("journal.2026.md", Held.JOURNAL),
    ("finances.csv.md", Held.FINANCE), ("1. journal.2026.md", Held.JOURNAL),
    ("1. health.records.bak", Held.HEALTH), ("notes.health.md", Held.HEALTH), ("keys.backup.md", Held.CREDENTIALS),
    ("auth.json.bak.md", Held.CREDENTIALS), ("server.key.bak.txt", Held.CREDENTIALS),
    ("notes/Shared./plan.md", Held.UNSAFE_PATH), ("caf\udcc3\udca9/plan.md", Held.UNSAFE_PATH), ("j\u043eurnal/page.md", Held.UNSAFE_PATH),
    ("NUL.txt", Held.UNSAFE_PATH), ("archive/private./x.md", Held.UNSAFE_PATH),
    ("Kellerhof_budget.md", Held.OTHER_CLIENT), ("notes/Kellerhofs.md", Held.OTHER_CLIENT),
])
def test_more_spellings_of_forbidden_names(laptop, the_rule, scope, relative, held) -> None:
    path = str(laptop / "wiki" / relative)
    assert path_verdict(the_rule, scope, Mode.EVERYTHING, path).held is held


@pytest.mark.parametrize("text,held", [
    ("password is demo", Held.CREDENTIALS), ("pwd: abc", Held.CREDENTIALS),
    ("Authorization: Basic ZGVtbzpkZW1v", Held.CREDENTIALS),
    ("postgres://fred:demo@db/app", Held.CREDENTIALS),
    ("I have diabetes.", Held.HEALTH), ("Medical diagnosis: asthma.", Held.HEALTH),
    ("Bank account: 12345678", Held.FINANCE), ("My rent is €950.", Held.FINANCE),
    ("BE68 5390 0754 7034 for rent", Held.FINANCE),
    ("AB12 ABCD GB82 WEST 1234 5698 7654 32", Held.FINANCE),
    ("**Password**: demo", Held.CREDENTIALS), ("**Passwort** ist geheim", Held.CREDENTIALS), ("API key is demo", Held.CREDENTIALS),
    ("API_KEY=x", Held.CREDENTIALS), ("Basic ZGVtbzpkZW1v", Held.CREDENTIALS),
    ("Bearer 9f8e7d6c5b4a", Held.CREDENTIALS),
    ("Karte 4111 1111 1111 1111 123", Held.FINANCE),
    ("Kellerhof_budget steht fest.", Held.OTHER_CLIENT),
])
def test_more_private_text_is_found(the_rule, scope, text, held) -> None:
    assert content.held_in_text(the_rule, scope, text) is held


def test_a_source_inside_a_never_folder_of_another_is_not_walked(laptop, touched) -> None:
    data = settings(laptop)
    inner = laptop / "wiki/archive/private"
    data["sources"].append({"id": "inner", "kind": "folder", "client": MINE, "path": str(inner)})
    the_rule = parse_rule(data)
    scope = call_scope(the_rule, MINE, {"inner"})
    walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "inner"))
    assert [h.held for r in walked for h in r.held_back] == [Held.NEVER_LISTED]
    assert touched["listed"] == [] and touched["opened"] == []


def test_a_page_with_nothing_left_is_reported_without_its_name(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/notiz-tobias.md"
    _write(page, SICK)
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and [h.held for h in reading.held_back] == [Held.HEALTH]
    assert all("tobias" not in x for x in [reading.where] + [h.where for h in reading.held_back])


def test_a_source_root_is_not_read_as_a_file(laptop, the_rule, scope) -> None:
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(laptop / "wiki"))
    assert reading.held_back[0].held is Held.UNSAFE_PATH


@pytest.mark.parametrize("text", [
    "Kellerhof salary\n\nBid is 8000.",  # a health or money word must not hide the client
])
def test_another_client_holds_the_whole_page(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"{GOOD}\n\n{text}")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and reading.held_whole


@pytest.mark.parametrize("label", ["Password:", "API_KEY=", "**Passwort**:"])
def test_a_sure_sign_of_a_key_holds_the_whole_file(laptop, the_rule, scope, label) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"Intro.\n\n{GOOD}\n\n{label}\n\ndummy\n\nAcme will Fotos.")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and reading.held_back[0].held is Held.CREDENTIALS
    assert "dummy" not in str(reading)


def test_a_random_looking_string_holds_only_its_passage(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"{GOOD}\n\ncommit e3b0c44298fc1c149afbf4c8996fb92427ae41e4\n\nAcme will Fotos.")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == (GOOD, "Acme will Fotos.")


@pytest.mark.parametrize("name", ["Mara-diabetes.md", "Mara_diabetes.md", "4111 1111 1111 1111.md",
                                  "Gehalt_2026.md"])
def test_names_go_through_the_text_checks(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki/20-projects" / name
    _write(page, "Meeting")
    assert not allowed_path(the_rule, scope, Mode.EVERYTHING, str(page)).allowed
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and name.split(".")[0] not in reading.where
    assert not any(name in r.where for r in walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))


def test_text_in_another_encoding_is_held(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/utf16.md"
    page.write_bytes("Kellerhof bietet 9.800 Euro".encode("utf-16le"))
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and reading.held_back[0].held is Held.UNREADABLE


def test_a_huge_passage_is_held_quickly(laptop, the_rule, scope) -> None:
    import time
    page = laptop / "wiki/20-projects/table.md"
    _write(page, "1 " * 900_000)
    started = time.perf_counter()
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.held_back[0].held is Held.TOO_LARGE and time.perf_counter() - started < 5


def test_held_tickets_do_not_show_their_key_or_source(the_rule, scope) -> None:
    empty_title = read_item(the_rule, scope, Mode.ASK,
                            TrackerItem("plane-acme", "ACME", "ACME-7", "", "My salary"))
    assert empty_title.passages == () and "ACME-7" not in empty_title.where
    unknown = read_item(the_rule, scope, Mode.ASK,
                        TrackerItem("Kellerhof offer", "KH", "KH-1", "x", "y"))
    assert "Kellerhof" not in unknown.where and unknown.held_whole


def test_client_names_are_trimmed_and_need_three_letters(laptop) -> None:
    trimmed = parse_rule(settings(laptop, clients=[{"id": "acme", "names": ["Acme"]},
                                                   {"id": "kellerhof", "names": ["Kellerhof "]}]))
    scope = call_scope(trimmed, "acme", set())
    assert content.held_in_text(trimmed, scope, "Kellerhof: Bid") is Held.OTHER_CLIENT
    for bad in (["   K"], ["123"], ["!!!"]):
        with pytest.raises(RuleError):
            parse_rule(settings(laptop, clients=[{"id": "acme", "names": bad}, KELLERHOF]))


def test_a_walk_that_breaks_says_no(laptop, the_rule, scope, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    with monkeypatch.context() as patch:
        patch.setattr(reader, "_open_root", broken)
        walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))
        assert [h.held for r in walked for h in r.held_back] == [Held.ERROR]
    with monkeypatch.context() as patch:
        patch.setattr(reader, "_list", broken)
        walked = list(walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))
        assert all(r.passages == () for r in walked) and walked[-1].held_whole


@pytest.mark.parametrize("text", [
    "x" * 20_001 + "\nPassword:\n\ndummy",  # an unchecked passage cannot guard its neighbour
    "API key is\n\ndummy", "Authorization:\n\ndummy", "### Password\n\ndummy",
])
def test_split_or_hidden_keys_do_not_come_through(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, text)
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert "dummy" not in str(reading.passages)
    ticket = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))
    assert "dummy" not in str(ticket.passages)


@pytest.mark.parametrize("name", ["ghp_" + "abcdef" * 6 + ".md", "journal-2026-12-24.md",
                                  "2026-12-24-journal.md", "2026-raw-notes.md", "backup.auth.json"])
def test_more_names_that_are_held(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki" / name
    _write(page, "Agenda")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert reading.passages == () and name not in reading.where
    assert not any(name in r.where for r in walk_source(the_rule, scope, Mode.EVERYTHING, "wiki"))


@pytest.mark.parametrize("root", ["notes/Mara-diabetes", "notes/4111 1111 1111 1111",
                                  "Mara-diabetes/notes"])
def test_a_root_whose_own_name_says_too_much_is_held(tmp_path, root) -> None:
    folder = tmp_path / root
    _write(folder / "agenda.md", "Meeting")
    the_rule = parse_rule({"clients": [], "sources": [
        {"id": "x", "kind": "folder", "client": MINE, "path": str(folder)}]})
    scope = call_scope(the_rule, MINE, {"x"})
    reading = read_file(the_rule, scope, Mode.ASK, str(folder / "agenda.md"))
    assert reading.passages == () and "diabetes" not in reading.where
    assert [r.passages for r in walk_source(the_rule, scope, Mode.ASK, "x")] == [()]


@pytest.mark.parametrize("ticket", [
    TrackerItem("plane-acme", "ACME", "ACME-1", "Kel\x00lerhof", "Bid is 8000."),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Plan", "Bid is 8000.", ("no-\x00calls",)),
    TrackerItem("plane-acme", "ACME", "ACM\u017f-1", "Plan", "Bid is 8000."),
    TrackerItem("plane-acme", "ACME", "ACME-1", "Plan", "Bid is 8000.", ("x",) * 51),
])
def test_odd_ticket_fields_are_held(the_rule, scope, ticket) -> None:
    assert read_item(the_rule, scope, Mode.ASK, ticket).passages == ()


@pytest.mark.parametrize("text", ["Blue  Harbor: bid", "Blue\nHarbor\n\nBid is 8000.",
                                  "Kellerhof\u200b: bid"])
def test_client_names_match_across_spaces_and_lines(laptop, text) -> None:
    the_rule = parse_rule(settings(laptop, clients=[
        {"id": "acme", "names": ["Acme"]},
        {"id": "kellerhof", "names": ["Kellerhof \u200b", "Blue \n Harbor"]}]))
    scope = call_scope(the_rule, "acme", set())
    assert rule.mentions_other_client(the_rule, scope, text)


def test_a_folder_held_by_its_name_holds_everything_in_it(laptop, the_rule, scope) -> None:
    for folder in ("API key", "Login"):
        page = laptop / "wiki" / folder / "dummy.md"
        _write(page, "Agenda")
        reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
        assert reading.passages == () and folder not in reading.where, folder


@pytest.mark.parametrize("text", [
    "API_KEY\n=demo", "Bearer\n9f8e7d6c5b4a", "-----BEGIN OPENSSH\nPRIVATE KEY-----\ndummy", "Basic\nZGVtbzpkZW1v", "## Password\ndummy",
    "## Passwords\n\ndummy", "Password:\n\n---\n\ndummy", "a" * 198 + "KEY=dummy",
])
def test_keys_across_line_breaks_and_markup(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"{GOOD}\n\n{text}")
    reading = read_file(the_rule, scope, Mode.EVERYTHING, str(page))
    assert not any("dummy" in p or "demo" in p or "9f8e7d" in p or "ZGVtb" in p
                   for p in reading.passages)


def test_a_ticket_title_beside_a_password_is_held(the_rule, scope) -> None:
    ticket = TrackerItem("plane-acme", "ACME", "ACME-1", "bluebird-17", "Password: see title")
    assert read_item(the_rule, scope, Mode.ASK, ticket).passages == ()


@pytest.mark.parametrize("name", ["Journal 24.12.2026.md", "journal-24-12-2026.md",
                                  "20261224-journal.md", "journal 2026 12 24.md",
                                  "daily_notes/plan.md"])
def test_dated_journal_names(laptop, the_rule, scope, name) -> None:
    assert not path_verdict(the_rule, scope, Mode.EVERYTHING, str(laptop / "wiki" / name)).allowed


@pytest.mark.parametrize("text", ["Heart\nattack yesterday", "My bank\naccount: 12345"])
def test_line_breaks_do_not_hide_health_or_money(the_rule, scope, text) -> None:
    assert content.held_in_text(the_rule, scope, text) in {Held.HEALTH, Held.FINANCE}


def test_a_key_with_a_look_alike_letter_is_held(laptop) -> None:
    data = settings(laptop)
    data["sources"].append({"id": "ops", "kind": "tracker", "client": MINE, "project": "OPS"})
    the_rule = parse_rule(data)
    scope = call_scope(the_rule, MINE, {"ops"})
    for key in ("OP\u017f-1", "OPS-1"):
        reading = read_item(the_rule, scope, Mode.ASK, TrackerItem("ops", "OPS", key, "Plan", "Bid"))
        assert bool(reading.passages) is (key == "OPS-1"), key


@pytest.mark.parametrize("folder", ["10-.ssh", "10-.git", " 10-journal"])
@pytest.mark.parametrize("name", ["plan.md", "config.md"])
def test_numbered_private_folders(laptop, the_rule, scope, folder, name) -> None:
    page = laptop / "wiki" / folder / name
    _write(page, "Agenda")
    assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == ()


@pytest.mark.parametrize("name", ["10-.netrc.txt", "10-id_rsa.txt", "10-id_ed25519.txt",
                                  "10-authorized_keys.txt"])
def test_numbered_key_files(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki" / name
    _write(page, "Agenda")
    assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == ()


@pytest.mark.parametrize("text", [
    "WiFi password\n\ndummy", "## Production API key\n\ndummy", "The API key is\n\ndummy",
    "## Access for the production shop and its API key\n\ndummy",
    "### __Password__\n\ndummy", "Password:\n\n<br>\n\ndummy", "Password:\n\n```text\n\ndummy",
])
def test_labels_at_the_end_of_a_line_and_markup_between(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"{GOOD}\n\n{text}")
    assert "dummy" not in str(read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages)
    ticket = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))
    assert "dummy" not in str(ticket.passages)


def test_a_direct_read_never_goes_where_a_walk_would_not(laptop, the_rule, scope) -> None:
    for folder in ("API  key", "notes/API  key"):
        page = laptop / "wiki" / folder / "dummy.md"
        _write(page, "Agenda")
        assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == (), folder
    walked = {r.where for r in walk_source(the_rule, scope, Mode.EVERYTHING, "wiki") if r.passages}
    read = {str(p) for p in (laptop / "wiki").rglob("*.md")
            if read_file(the_rule, scope, Mode.EVERYTHING, str(p)).passages}
    assert read == walked  # the same files, whichever way they are reached


def test_a_multiline_title_is_one_passage(the_rule, scope) -> None:
    ticket = TrackerItem("plane-acme", "ACME", "ACME-1", "bluebird-17\n\nAccess",
                         "Password: see title")
    assert read_item(the_rule, scope, Mode.ASK, ticket).passages == ()


@pytest.mark.parametrize("text", [
    "Guest wireless network password\n\ndummy", "The production database API key is\n\ndummy",
    "Password:\n\n<p>&nbsp;</p>\n\ndummy", "<h2>Password</h2>\n\ndummy",
    "The temporary API\nkey is dummy for use tomorrow",
])
def test_long_labels_html_and_wrapped_keys(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, f"{GOOD}\n\n{text}")
    assert "dummy" not in str(read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages)
    ticket = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))
    assert "dummy" not in str(ticket.passages)


def test_html_cannot_split_a_client_name(the_rule, scope) -> None:
    text = "<p>Keller<strong>hof</strong></p>\n\nBid is 8000."
    ticket = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))
    assert ticket.passages == () and ticket.held_back[0].held is Held.OTHER_CLIENT


@pytest.mark.parametrize("name", ["2026-12-24-.ssh/plan.md", "2026-12-24-id_ed25519.txt",
                                  "2026-12-24-.netrc.txt", "10-_netrc.txt", "API key.md",
                                  "diagnose.md"])
def test_dated_key_names_and_names_in_any_case(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki" / name
    _write(page, "dummy")
    assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == ()


def test_walking_a_source_inside_a_held_folder_holds_it(laptop) -> None:
    parent = laptop / "n" / ("Production" + " " * 5 + "database API key")
    page = parent / "shared" / "plan.md"
    _write(page, "Agenda")
    the_rule = parse_rule({"clients": [], "sources": [
        {"id": "outer", "kind": "folder", "client": MINE, "path": str(laptop / "n")},
        {"id": "inner", "kind": "folder", "client": MINE, "path": str(parent / "shared")}]})
    scope = call_scope(the_rule, MINE, {"outer", "inner"})
    for source in ("outer", "inner"):
        assert not any(r.passages for r in walk_source(the_rule, scope, Mode.ASK, source)), source
    assert read_file(the_rule, scope, Mode.ASK, str(page)).passages == ()


def test_markup_without_an_end_stays_fast(the_rule, scope) -> None:
    import time
    text = "Password:\n\n" + "<" * 19_000 + "\n\ndummy"
    started = time.perf_counter()
    reading = read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))
    assert "dummy" not in str(reading.passages) and time.perf_counter() - started < 1


@pytest.mark.parametrize("text", ["WiFi password\ndummy\nmore notes here, in the same passage",
                                  "## Access for the production shop and its API key\ndummy\nmore"])
def test_a_label_inside_a_passage_holds_it(the_rule, scope, text) -> None:
    assert content.held_in_text(the_rule, scope, text) is Held.CREDENTIALS


@pytest.mark.parametrize("name", ["10_.ssh/plan.md", "10_.git/notes.md", "10_.netrc.txt",
                                  "10_id_rsa.txt", "10_id_ed25519.txt", "2026_12_24_id_ed25519.txt",
                                  "10 - .ssh/plan.md", "API key.bak.md",
                                  "GHP_" + "abcdef" * 6 + ".md"])
def test_more_numbered_and_cased_key_names(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki" / name
    _write(page, "dummy")
    assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == ()


@pytest.mark.parametrize("text", [
    "Salary\n<h2>Password</h2>\n\ndummy", "diabetes\n<h2>Password</h2>\n\ndummy",
    "<h2>Password</h2><p>dummy</p>", "Password<br>dummy",
    "<p>Client</p><p>Keller<strong>hof</strong></p>\n\nBid is 8000.",
    "<h1>no&#45;calls</h1>\n\nBid is 8000.", "Guest wireless network password\ndummy",
])
def test_html_blocks_masking_and_long_labels(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, text)
    for reading in (read_file(the_rule, scope, Mode.EVERYTHING, str(page)),
                    read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))):
        assert not any("dummy" in p or "8000" in p for p in reading.passages), text


def test_an_encoded_no_calls_label_holds_the_ticket(the_rule, scope) -> None:
    for labels, title in ((("no&#45;calls",), "Plan"), ((), "<b>no&#45;calls</b>")):
        ticket = TrackerItem("plane-acme", "ACME", "ACME-1", title, "Bid is 8000.", labels)
        assert read_item(the_rule, scope, Mode.ASK, ticket).passages == ()


def test_many_markup_passages_stay_fast(the_rule, scope) -> None:
    import time
    text = "\n\n".join(['<input password="dummy">'] * 800)
    started = time.perf_counter()
    assert read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text)).passages == ()
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("text", [
    "Password" + " " * 21 + "\n\ndummy",
    "Guest wireless network password\norange blue green yellow",
    "Guest wireless network password\namber birch coral drift ember fern grove hazel iris dummy",
    "Guest wireless network password\nbluebird-17 (expires next Monday)",
    "Service,Password,Owner\nWiFi,dummy,Sam",
    "| Service | Password | Owner |\n| --- | --- | --- |\n| WiFi | dummy | Sam |",
    "redis://:dummy@example.invalid:6379/0",
    'Keller<span title="a > b">hof</span>\n\nBid is 8000.',
    'Pass<span title="a > b">word</span>: dummy',
    'no-<span title="a > b">calls</span>\n\nBid is 8000.',
    "Keller**hof**\n\nBid is 8000.", "Pass**word**: dummy",
    "DE44 5001 0517\n\n5407 3249 31", "4111 1111\n\n1111 1111",
    "Salary\n\n\u20ac85,000 per year", "My prescription\n\nTest-drug, 20 mg twice daily.",
])
def test_round_eight_inputs_are_held(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, text)
    leaks = ("dummy", "8000", "85,000", "20 mg", "3249", "1111 1111", "orange", "bluebird")
    for reading in (read_file(the_rule, scope, Mode.EVERYTHING, str(page)),
                    read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))):
        assert not any(leak in p for leak in leaks for p in reading.passages), text


@pytest.mark.parametrize("name", ["10 _netrc.txt", "10--.ssh/notes.md", "10-.ssh-2026/notes.md",
                                  "10-.netrc-2026.txt", "backup.API key.bak.md",
                                  "aiza" + "a" * 31 + ".md", "eyj" + "a" * 9 + ".eyjbbbbbbbbbb.c.md",
                                  " 10-daily_notes/plan.md", " 10-journal-2026/plan.md"])
def test_round_eight_names_are_held(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki" / name
    _write(page, "Agenda")
    assert read_file(the_rule, scope, Mode.EVERYTHING, str(page)).passages == ()


def test_labels_in_a_long_document_stay_fast() -> None:
    import time
    long_line = "and then tell the whole team every detail of the plan, step by step, before noon."
    timings = []
    for repeats in (4000, 16000):
        text = f"Before the call, rotate the deploy key\n{long_line}\n\n" * repeats
        started = time.perf_counter()
        assert not content.has_strong_credential(text)  # every candidate looked at and rejected
        timings.append(time.perf_counter() - started)
    assert timings[1] < timings[0] * 8  # four times the text, not sixteen times the time


def test_the_strict_rule_also_holds_wrapped_prose_about_keys(the_rule, scope) -> None:
    """A known cost: a line ending on "key" followed by a short line reads like a label."""
    text = "Before the call, rotate the deploy key\nand then tell the whole project team which token."
    assert content.held_in_text(the_rule, scope, text) is Held.CREDENTIALS


@pytest.mark.parametrize("text", [
    "Salary\ncommit e3b0c44298fc1c149afbf4c8996fb92427ae41e4\n\n\u20ac85,000 per year",
    "commit e3b0c44298fc1c149afbf4c8996fb92427ae41e4\n\nDE44 5001 0517\n\n5407 3249 31",
    "<!--\n\nKeller<b>hof</b>\n\nBid is 8000.\n\n-->",
    "Passphrase: dummy", "WIFI_PASSPHRASE=bluebird-17", "## Passphrase\n\norange blue green yellow",
    "_Salary_\n\n\u20ac85,000 per year", "_diabetes_\n\n20 mg twice daily",
    '<img alt="Keller&#104;of proposal">\n\nBid is 8000.',
    '<div data-tag="no&#45;calls">Private meeting notes, bid is 8000.</div>',
])
def test_round_nine_inputs_are_held(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    _write(page, text)
    for reading in (read_file(the_rule, scope, Mode.EVERYTHING, str(page)),
                    read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))):
        assert reading.passages == () and reading.held_whole, text


@pytest.mark.parametrize("text", [
    "<!--\n\nno-<b>calls</b>\n\nPrivate meeting notes. Bid is 8000.\n\n-->",
    "Service,API  key,Owner\nWiFi,dummy,Sam", "Password\rdummy", "Password\u2028dummy",
    "Notes <!-- Keller<b>hof</b> --> bid is 8000.",
    "Notes\nGuest wireless network password" + " " * 25 + "\nsee the second line in this passage",
])
def test_round_ten_inputs_are_held_whole(laptop, the_rule, scope, text) -> None:
    page = laptop / "wiki/20-projects/plan.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_bytes(text.encode("utf-8"))  # keeps a lone carriage return as written
    for reading in (read_file(the_rule, scope, Mode.EVERYTHING, str(page)),
                    read_item(the_rule, scope, Mode.ASK, item("plane-acme", "ACME", text=text))):
        assert reading.passages == () and reading.held_whole, repr(text)


def test_a_root_at_the_top_of_the_disk_still_works(tmp_path, monkeypatch) -> None:
    the_rule = parse_rule({"clients": [], "sources": [
        {"id": "top", "kind": "folder", "client": MINE, "path": tmp_path.anchor}]})  # "/", or "C:\\"
    scope = call_scope(the_rule, MINE, {"top"})
    page = tmp_path / "plan.md"
    page.write_text("Agenda", encoding="utf-8")
    verdict = reader._every_step_allowed(the_rule, scope, Mode.ASK, str(page))
    assert verdict.allowed, verdict


@pytest.mark.parametrize("name", [
    "keyword", "Keywords", "Keyword-Recherche", "Keyword-Analyse", "Keywordanalyse",
    "Fokus-Keyword", "Haupt-Keywords", "focus_keyword", "Long-Tail-Keywords",
])
def test_keyword_notes_pass(laptop, the_rule, scope, name) -> None:
    page = laptop / "wiki/20-projects/garden.md"
    note = f"{name}: rote Tulpen\n{name}=blue lilies\n{name}: flores de verão"
    _write(page, f"{GOOD}\n\n{note}")
    assert read_file(the_rule, scope, Mode.ASK, str(page)).passages == (GOOD, note)


@pytest.mark.parametrize("name", [
    "keyword_api_key", "keyword-token", "keyword_password", "KeywordKey", "api-key-word",
    "keyword_passwort", "senha_keyword", "monkey", "turkey", "key", "keyword_secret",
])
def test_only_the_key_in_keyword_is_exempt(name) -> None:
    for separator in ":=":
        assert content.has_strong_credential(f"{name}{separator} blue")


@pytest.mark.parametrize("value", [
    KEY, "aZ9v8X7b6Y5c4D3f2G1h0L", "https://demo:blue@example.invalid/",
    "cor\nKeyword,Senha\nazul,verde", "Farbe\n## Passwort\nblau",
])
def test_keyword_values_still_get_every_check(the_rule, scope, value) -> None:
    assert content.held_in_text(the_rule, scope, f"Keyword: {value}") is Held.CREDENTIALS


@pytest.mark.parametrize(("suffix", "separator"), [(".csv", ","), (".csv", ";"), (".tsv", "\t")])
def test_table_records_stay_intact(laptop, the_rule, scope, suffix, separator) -> None:
    page = laptop / ("wiki/20-projects/garden" + suffix)
    header = f"Keyword{separator}Notes"
    rows = [f'{i}{separator}"Blumen{separator} ""azul""\n\nsummer garden"' for i in range(800)]
    text = "\n".join([header, *rows])
    page.write_bytes(text.replace("\n", "\r\n").encode())
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert not reading.held_back and 1 < len(reading.passages) < len(rows) // 2
    for part in reading.passages:
        assert part.startswith(header + "\n") and len(part) <= reader.MAX_PASSAGE_CHARS
        assert part.endswith('summer garden"')
    assert "\n".join(p[len(header) + 1:] for p in reading.passages) == "\n".join(rows)


@pytest.mark.parametrize("border", ["|", ""])
def test_markdown_table_repeats_both_header_lines(laptop, the_rule, scope, border) -> None:
    page = laptop / "wiki/20-projects/garden.md"
    header = f"{border}Keyword | Cor{border}\n{border}:--- | ---:{border}"
    rows = [f"{border}Garten {i} | flores amarelas{border}" for i in range(900)]
    table = "\n".join([header, *rows])
    _write(page, f"Spring\n\n{table}\n\nHerbst")
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert not reading.held_back
    first, *parts, last = reading.passages
    assert (first, last) == ("Spring", "Herbst")
    assert 1 < len(parts) < len(rows) // 2
    assert all(p.startswith(header + "\n") and len(p) <= reader.MAX_PASSAGE_CHARS for p in parts)
    assert "\n".join(p[len(header) + 1:] for p in parts) == "\n".join(rows)


@pytest.mark.parametrize(("header", "tail", "held"), [
    ("Name,Password", "azul,blue", Held.CREDENTIALS),
    ("Name,Passwort", "blau,blue", Held.CREDENTIALS),
    ("Name,Senha", "azul,blue", Held.CREDENTIALS),
    ("Name,Cor", "azul,no-calls", Held.NO_CALLS_TAG),
    ("Name,Cor", f"azul,{KEY}", Held.CREDENTIALS),
    ("Name,Cor", "azul,Kellerhof", Held.OTHER_CLIENT),
])
def test_whole_table_checks_precede_splitting(laptop, the_rule, scope, header, tail, held) -> None:
    page = laptop / "wiki/20-projects/garden.csv"
    _write(page, header + "\n" + "tulip,blue\n" * 2100 + tail)
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.held_whole and reading.held_back[0].held is held


@pytest.mark.parametrize(("neighbours", "held"), [
    ("heart\nattack,azul", Held.HEALTH),
    ("extrato\nbancário,azul", Held.FINANCE),
    ("DE44 5001 0517\n5407 3249 31,blau", Held.FINANCE),
    ("API_KEY\n=blue,blau", Held.CREDENTIALS),
    ("aZ9v8X7b6Y5c4D3f2G1h0L\nblue,blau", Held.CREDENTIALS),
])
def test_neighbouring_records_keep_their_protection(laptop, the_rule, scope, neighbours, held) -> None:
    page = laptop / "wiki/20-projects/garden.csv"
    # Each record is larger than the target. Repeating the header separates the two.
    _write(page, "Name,Cor\n" + "a" * 11000 + "," + neighbours + "b" * 11000)
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.held_whole and reading.held_back[0].held is held


@pytest.mark.parametrize(("suffix", "text"), [
    (".csv", 'a,b\n1,ok\n2,"' + "rose\n\n" * 4000 + '"\n3,ok'),
    (".csv", 'a,b\n1,ok\n2,"' + "rose,blue\n" * 2500),
    (".md", "|A|B|\n|---|---|\n|rose|blue|\n|1|" + "x" * 20001 + "|"),
    (".md", "prose | more prose\n" * 1500),
])
def test_oversized_records_or_invalid_tables_are_held(laptop, the_rule, scope, suffix, text) -> None:
    page = laptop / ("wiki/20-projects/garden" + suffix)
    _write(page, text)
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.held_whole and reading.held_back[0].held is Held.TOO_LARGE


def test_bad_csv_falls_back_to_paragraphs(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/garden.csv"
    _write(page, 'a,b\n1,"blue"oops\n\nSpring')
    assert read_file(the_rule, scope, Mode.ASK, str(page)).passages == ('a,b\n1,"blue"oops', 'Spring')


def test_table_checks_cover_the_whole_export_and_every_complete_passage(
        laptop, the_rule, scope, monkeypatch) -> None:
    page = laptop / "wiki/20-projects/garden.csv"
    header = "Keyword,Notes\n"
    rows = "".join(f"rose,{i} tulips for the garden\n" for i in range(1200))
    text = header + rows
    _write(page, text)
    checked = []
    original = reader.held_in_text

    def track(rule, scope, part):
        checked.append(part)
        return original(rule, scope, part)

    monkeypatch.setattr(reader, "held_in_text", track)
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert len(reading.passages) > 1
    assert tuple(checked) == reading.passages
    assert all(len(p) <= reader.MAX_PASSAGE_CHARS for p in checked)
    assert "".join(p.removeprefix(header) + "\n" for p in checked) == rows


def test_table_limit_includes_header_and_padding(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/garden.csv"
    header = "Name,Notes\n"
    row = "rose," + " " * (reader.MAX_PASSAGE_CHARS - len(header) - len("rose,blue")) + "blue"
    _write(page, header + row + "\nlily,red")
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.passages == (header + row, header + "lily,red")
    _write(page, header + row + "s\nlily,red")
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.held_whole and reading.held_back[0].held is Held.TOO_LARGE


def test_random_value_holds_markdown_table_but_leaves_prose(laptop, the_rule, scope) -> None:
    page = laptop / "wiki/20-projects/garden.md"
    table = "| Keyword | Cor |\n|---|---|\n" + "| flor | azul |\n" * 1500
    _write(page, f"Spring\n\n{table}| rose | aZ9v8X7b6Y5c4D3f2G1h0L |\n\nOutono")
    reading = read_file(the_rule, scope, Mode.ASK, str(page))
    assert reading.passages == ("Spring", "Outono")
    assert [h.held for h in reading.held_back] == [Held.CREDENTIALS]
