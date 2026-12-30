"""Only invented pages. Exercise the local HTTP guards without a listening socket."""

import io
import json
import os
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant.config import load_config
from local_call_assistant.desktop import folder_picker
from local_call_assistant.live_help import choices, package, reader, rule
from local_call_assistant.live_help.desk import Desk, DeskError
from local_call_assistant.web.server import Handler, addresses


@pytest.fixture
def call(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    path = runtime / "live-help.toml"
    path.write_text("""# preserve this
[[clients]]
id = "orchid"
names = ["Orchid"]
[[clients]]
id = "tulip"
names = ["Tulip"]
send = true
""")
    config = load_config(runtime)
    desk = Desk(path, run=lambda f: f(), later=lambda *args: lambda: None)
    notes = tmp_path / "notes"
    notes.mkdir()
    page = notes / "plan.md"
    page.write_text("Sunflower timetable")
    other = notes / "map.md"
    other.write_text("Bluebell hillside")
    selection = [str(page)]
    monkeypatch.setattr(choices, "browse", lambda kind: selection)

    def request(action, client="mine", session="local", generation=None, **data):
        g = desk.state()["generation"] if generation is None else generation
        return desk.context(config, session, dict(action=action, client=client, generation=g, **data))

    def read(client="mine", keep=False, kind="file"):
        picked = request("pick", client, kind=kind)
        assert set(picked) == {"token"}
        return request("read", client, sources=[], keep=keep, **picked)

    return SimpleNamespace(**locals())


def snapshot(root):
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns) if p.is_file() else None
            for p in root.rglob("*")}


@pytest.mark.parametrize("handles", [True, False])
def test_one_file_only(call, monkeypatch, handles):
    if handles and not reader.HANDLES:
        pytest.skip("No folder handles")
    monkeypatch.setattr(reader, "HANDLES", handles)
    opened = []
    real = reader._read_child
    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", lambda *_: pytest.fail("listed parent"))
        def read(parent, name):
            opened.append(name)
            return real(parent, name)
        patch.setattr(reader, "_read_child", read)
        state = call.read(keep=True)
        assert state["stage"] == "review"
        assert opened == ["plan.md"]
        assert call.page.name not in call.path.read_text()
        call.desk.start(state["generation"], [], "local")
        saved = rule.load_rule(call.path)
        assert saved.sources[0].kind is rule.Kind.FILE
        assert not rule.containing_sources(saved, str(call.other))
        assert not rule.containing_sources(saved, str(call.page / "extra.md"))
        made = package.build(saved, rule.call_scope(saved, "mine", {saved.sources[0].id}))
        assert opened == ["plan.md", "plan.md"] and len(made.documents) == 1


@pytest.mark.parametrize("case", ["other", "never", "link", "two", "inbox", "recordings", "windows"])
def test_a_choice_cannot_cross_a_boundary(call, case, monkeypatch):
    if case in ("other", "never"):
        owner = "tulip" if case == "other" else "mine"
        call.path.write_text(call.path.read_text() + f"""
[[sources]]
id="library"
kind="folder"
client="{owner}"
path='{call.notes.as_posix()}'
never=["plan.md"]
""")
    elif case == "link":
        link = call.notes / "alias.md"
        link.symlink_to(call.page)
        call.selection[:] = [str(link)]
    elif case == "two":
        os.link(call.page, call.notes / "double.md")
    elif case == "inbox":
        path = call.tmp_path / "inbox" / "note.md"
        path.parent.mkdir()
        path.write_text("Sunflower")
        call.selection[:] = [str(path)]
    elif case == "recordings":
        call.selection[:] = [str(call.path)]
    elif case == "windows":
        call.selection[:] = [r"C:\Garden\..\plot.md"]
    # The leaf checks (including link count) are inside _read_child. Observe the
    # actual open, allowing the safe parent handles needed to inspect the leaf.
    real_open = os.open
    def guard(name, flags, *args, **kwargs):
        if Path(name).name in {Path(call.selection[0]).name, call.page.name} and case != "recordings":
            pytest.fail("opened private file")
        return real_open(name, flags, *args, **kwargs)
    monkeypatch.setattr(os, "open", guard)
    state = call.read()
    assert state["held_whole"] == 1 and not state["documents"]
    if case in ("never", "other"):
        assert not state["problems"]
    assert call.page.name not in str(state) and call.selection[0] not in str(state)
    if case == "other":
        assert rule.Held.OTHER_CLIENT.value in state["held_reasons"]


def test_local_session_and_origin_only(call):
    local, _, phone = addresses(1234, "https://phone.example")
    service = SimpleNamespace(config=call.config, live_help=call.desk)
    for address, origin, signed, status in [
            (phone, phone, True, 403), (local, phone, True, 403),
            (local, local, False, 401), (local, local, True, 200)]:
        h = object.__new__(Handler)
        h.server = SimpleNamespace(service=service, addresses={address.host: address},
                                   gate=SimpleNamespace(is_session=lambda _: signed))
        h.path = "/api/live-help/context"
        data = json.dumps(dict(action="pick", generation=0, client="mine", kind="file")).encode()
        h.headers, h.rfile = Message(), io.BytesIO(data)
        h.headers["Host"], h.headers["Origin"] = address.host, origin.origin
        h.headers["Content-Length"] = str(len(data))
        h.headers["Cookie"] = "lca_session=local"
        h._json = lambda answer, code=200: setattr(h, "result", (code, answer))
        h.do_POST()
        assert h.result[0] == status
        assert str(call.page) not in str(h.result)


def test_one_use_and_late_window(call, monkeypatch):
    for changes in (dict(session="other"), dict(client="orchid"), dict(generation=7),
                    dict(path=str(call.other))):
        picked = call.request("pick", kind="file")
        with pytest.raises(DeskError):
            call.request("read", sources=[], keep=False, **picked, **changes)
    first = call.read()
    call.desk.start(first["generation"], [], "local")
    picked = call.request("pick", kind="file")
    call.request("read", sources=[], keep=False, **picked)
    call.request("cancel", id=call.desk.state()["addition"]["id"])
    with pytest.raises(DeskError):
        call.request("read", sources=[], keep=False, **picked)
    def end(kind):
        call.desk.dispose("ended")
        return [str(call.page)]
    monkeypatch.setattr(choices, "browse", end)
    with pytest.raises(DeskError):
        call.request("pick", kind="folder")
    with pytest.raises(DeskError):
        call.request("pick", kind="folder")  # even without a package


def test_only_for_this_call_and_no_send(call, caplog):
    before = snapshot(call.tmp_path)
    review = call.read("orchid")
    g = review["generation"]
    assert not review["send"]
    with pytest.raises(DeskError):
        call.desk.search(g, "Sunflower")
    call.desk.start(g, [], "local")
    assert call.desk.search(g, "Sunflower")["found"]
    assert call.desk.passages_for_ask(g, "Sunflower", []) == ([], 1)
    call.desk.end(g)
    assert before == snapshot(call.tmp_path) and call.page.name not in caplog.text
    assert call.desk._rule_used is None and not call.desk.picks._pending


def test_add_remove_everything_and_keep_only_the_second(call):
    before = snapshot(call.notes)
    original = call.path.read_bytes()
    g = call.read()["generation"]
    call.desk.start(g, [], "local")
    call.selection[:] = [str(call.other)]
    preview = call.read(keep=True)["addition"]
    assert not call.desk.search(g, "Bluebell")["found"] and call.path.read_bytes() == original
    state = call.request("use", id=preview["id"], excluded=[])
    new = state["generation"]
    assert g != new and call.desk.search(new, "Bluebell")["found"]
    assert call.path.with_suffix(".toml.bak").read_bytes() == original
    assert [s.path for s in rule.load_rule(call.path).sources] == [str(call.other)]
    call.desk.everything(new)
    assert call.desk.search(new, "Bluebell", True)["found"]
    found, _ = call.desk.passages_for_ask(new, "Bluebell", [])
    assert found and call.desk.still_in_package(found)
    removed = call.request("remove", id=found[0].document.source_id)["generation"]
    assert not call.desk.still_in_package(found)
    with pytest.raises(DeskError):
        call.desk.search(new, "Bluebell")
    call.desk.everything(removed)
    assert not call.desk.search(removed, "Bluebell", True)["found"]
    assert not call.desk.search(removed, "Bluebell")["found"]
    assert call.desk.search(removed, "Sunflower")["found"]
    assert snapshot(call.notes) == before


def test_cancel_before_second_file(call, monkeypatch):
    g = call.read()["generation"]
    call.desk.start(g, [], "local")
    call.selection[:] = [str(call.notes)]
    real = reader._read_child
    opened = []
    def cancel(parent, name):
        opened.append(name)
        call.request("cancel", id=call.desk.state()["addition"]["id"])
        return real(parent, name)
    monkeypatch.setattr(reader, "_read_child", cancel)
    result = call.read(kind="folder")
    assert result["addition"] is None and len(opened) == 1
    assert call.desk.search(g, "Sunflower")["found"]


@pytest.mark.parametrize("limit,word", [("MAX_ENTRIES_PER_SOURCE", "entries"),
                                        ("MAX_DOCUMENTS", "files"), ("MAX_PASSAGES", "passages")])
def test_stable_prefix_and_limit(call, monkeypatch, limit, word):
    monkeypatch.setattr(reader if limit.startswith("MAX_ENTRIES") else package, limit, 1)
    call.selection[:] = [str(call.notes)]
    for _ in range(2):
        result = call.read(kind="folder")
        assert [d["where"] for d in result["documents"]] == ["map.md"]
        assert "This folder is too large." in result["limit"] and word in result["limit"]
        call.desk.end(result["generation"])


def test_private_reasons_are_only_counts(call):
    call.page.write_text("Password: invented")
    call.other.write_text("Tulip calendar")
    call.selection[:] = [str(call.notes)]
    result = call.read(kind="folder")
    assert result["held_reasons"] == {rule.Held.CREDENTIALS.value: 1, rule.Held.OTHER_CLIENT.value: 1}
    assert call.page.name not in str(result) and call.other.name not in str(result)


def test_fixed_windows_dialogs(monkeypatch, tmp_path):
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    def run(args, **kw):
        assert "Petal" not in str(args) and "MyDocuments" in args[-1] and kw["timeout"] > 0
        if "OpenFileDialog" in args[-1]:
            assert "Multiselect = $true" in args[-1] and "AddToRecent" in args[-1]
            return SimpleNamespace(stdout=b"C:\\Petal\\a.md\x00C:\\Petal\\b.md")
        return SimpleNamespace(stdout=b"C:\\Petal")
    monkeypatch.setattr(folder_picker.subprocess, "run", run)
    assert folder_picker.files() == [r"C:\Petal\a.md", r"C:\Petal\b.md"]
    assert folder_picker.choose() == r"C:\Petal"


def test_keep_checks_bytes_during_read_and_after_review(call, monkeypatch):
    before = call.path.read_bytes()
    changed = before + b"# edited elsewhere\n"
    read = reader._read_child
    def edit(parent, name):
        call.path.write_bytes(changed)
        return read(parent, name)
    with monkeypatch.context() as patch:
        patch.setattr(reader, "_read_child", edit)
        review = call.read(keep=True)
    assert review["problems"] and not review["documents"]
    call.desk.end(review["generation"])
    assert call.path.read_bytes() == changed
    review = call.read(keep=True)
    call.path.write_bytes(before)
    with pytest.raises(DeskError, match="save"):
        call.desk.start(review["generation"], [], "local")
    assert call.path.read_bytes() == before and not call.desk.current(review["generation"])


def test_only_usable_files_count(call, monkeypatch):
    monkeypatch.setattr(package, "MAX_DOCUMENTS", 2)
    for i in range(40):
        (call.notes / f"image{i}.jpg").touch()
    call.selection[:] = [str(call.notes)]
    state = call.read(kind="folder")
    assert [d["where"] for d in state["documents"]] == ["map.md", "plan.md"]
    assert state["held_reasons"] == {rule.Held.NOT_TEXT.value: 40}
    assert "Only the first 2 usable files were taken in." in state["limit"]


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_only_explicit_repick_restores_removed_path(call, kind):
    nested = call.notes / "nested"
    nested.mkdir()
    page = nested / "report.md"
    page.write_text("Forgetmenot calendar")
    target = nested if kind == "folder" else page
    call.selection[:] = [str(target)]
    initial = call.read(kind=kind)
    call.desk.start(initial["generation"], [], "local")
    call.request("remove", id=next(iter(initial["manual"])))
    call.selection[:] = [str(call.notes)]
    parent = call.read(kind="folder")["addition"]
    assert [d["where"] for d in parent["documents"]] == ["map.md", "plan.md"]
    g = call.request("use", id=parent["id"], excluded=[])["generation"]
    call.desk.everything(g)
    assert not call.desk.search(g, "Forgetmenot", True)["found"]
    page.write_text("Lavender calendar")
    call.selection[:] = [str(target)]
    preview = call.read(kind=kind)["addition"]
    assert [d["where"] for d in preview["documents"]] == ["report.md"]
    assert not call.desk.search(g, "Lavender")["found"]
    call.request("cancel", id=preview["id"])
    assert not call.desk.search(g, "Forgetmenot", True)["found"]
    preview = call.read(kind=kind)["addition"]
    g = call.request("use", id=preview["id"], excluded=[])["generation"]
    assert call.desk.search(g, "Lavender")["found"]


def test_saved_folder_and_children_keep_beta4_mount_access(call, monkeypatch):
    from local_call_assistant.live_help import checks
    child = call.notes / "nested"
    child.mkdir()
    page = child / "brief.md"
    page.write_text("Lavender calendar")
    saved = rule.parse_rule({"sources": [
        dict(id="notes", kind="folder", client="mine", path=str(call.notes))]})
    scope = rule.call_scope(saved, "mine", {"notes"})
    monkeypatch.setattr(checks, "network_mount", lambda path: path.is_relative_to(call.notes))
    assert len(package.build(saved, scope).documents) == 3
    assert reader.read_file(saved, scope, rule.Mode.ASK, str(page)).passages
    def guard(fn):
        def checked(path, *args, **kwargs):
            if isinstance(path, (str, Path)) and Path(path).is_relative_to(call.notes):
                pytest.fail("touched network path")
            return fn(path, *args, **kwargs)
        return checked
    monkeypatch.setattr(os, "stat", guard(os.stat))
    monkeypatch.setattr(os, "lstat", guard(os.lstat))
    for target, kind in [(call.notes, "folder"), (page, "file")]:
        call.selection[:] = [str(target)]
        state = call.read(kind=kind)
        assert not state["documents"] and "Network" in str(state["problems"])
        call.desk.end(state["generation"])
    saved_file = rule.parse_rule({"sources": [
        dict(id="single", kind="file", client="mine", path=str(page))]})
    assert not package.build(saved_file, rule.call_scope(saved_file, "mine", {"single"})).documents


def test_saved_root_does_not_require_extra_ancestor_check(call, monkeypatch):
    original = reader._check_folder
    def check(path):
        if path == str(call.tmp_path):
            raise reader.Unsafe(path)
        original(path)
    monkeypatch.setattr(reader, "_check_folder", check)
    saved = rule.parse_rule({"sources": [
        dict(id="notes", kind="folder", client="mine", path=str(call.notes))]})
    assert len(package.build(saved, rule.call_scope(saved, "mine", {"notes"})).documents) == 2
    call.selection[:] = [str(call.notes)]
    assert not call.read(kind="folder")["documents"]


@pytest.mark.parametrize("case,words", [
    ("drive", "smaller folder"), ("home", "home folder"), ("network", "Network paths"),
    ("link", "uses a link"), ("recordings", "separate from the recordings"),
    ("inbox", "inside the inbox"), ("missing", "Cannot find or reach"),
])
def test_whole_choice_refusal_uses_settings_words_without_paths(call, case, words):
    link = call.tmp_path / "alias"
    link.symlink_to(call.notes, target_is_directory=True)
    target = dict(drive=Path(call.tmp_path.anchor), home=Path.home(), network="//remote/share",
                  link=link, recordings=call.tmp_path, inbox=call.tmp_path / "inbox",
                  missing=call.notes / "missing")[case]
    call.selection[:] = [str(target)]
    state = call.read(kind="folder")
    assert not state["documents"] and words in str(state["problems"])
    assert str(target) not in str(state["problems"])
    assert call.tmp_path.name not in str(state)
    if case in ("network", "link", "missing"):
        # On Windows a bare share has no name of its own: Path("//remote/share").name is "".
        assert str(target).replace("\\", "/").rpartition("/")[2] not in str(state)


def test_picked_folder_still_skips_nested_mount_in_everything(call, monkeypatch):
    from local_call_assistant.live_help import checks
    mount = call.notes / "remote"
    mount.mkdir()
    (mount / "report.md").write_text("Lavender calendar")
    monkeypatch.setattr(checks, "network_mount", lambda path: path.is_relative_to(mount))
    call.selection[:] = [str(call.notes)]
    state = call.read(kind="folder")
    assert [d["where"] for d in state["documents"]] == ["map.md", "plan.md"]
    g = state["generation"]
    call.desk.start(g, [], "local")
    call.desk.everything(g)
    assert not call.desk.search(g, "Lavender", True)["found"]


def test_a_password_like_choice_gets_only_a_count(call):
    target = call.notes / "passwords.md"
    call.selection[:] = [str(target)]
    state = call.read()
    assert state["held_reasons"] == {rule.Held.CREDENTIALS.value: 1}
    assert not state["problems"] and target.name not in str(state)


def test_refused_repick_in_a_mix_can_be_tried_again(call):
    state = call.read()
    call.desk.start(state["generation"], [], "local")
    call.request("remove", id=next(iter(state["manual"])))
    call.page.write_text("Password: invented")
    call.selection.append(str(call.other))
    preview = call.read()["addition"]
    assert [d["where"] for d in preview["documents"]] == ["map.md"]
    call.request("use", id=preview["id"], excluded=[])
    call.page.write_text("Lavender calendar")
    call.selection[:] = [str(call.page)]
    assert [d["where"] for d in call.read()["addition"]["documents"]] == ["plan.md"]
