"""The settings editor, through the page guards without needing a listening port."""

import io
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant.config import load_config
from local_call_assistant.desktop import folder_picker
from local_call_assistant.live_help import checks, list_file, rule
from local_call_assistant.live_help.desk import Desk, DeskError
from local_call_assistant.web.controls import Controls
from local_call_assistant.web.server import Handler, addresses
from local_call_assistant.web.service import RequestError


@pytest.fixture
def page(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    worker = SimpleNamespace(add=lambda job: None, busy_with=lambda: (None, []))
    service = SimpleNamespace(config=load_config(root), worker=worker, start_recording=lambda: None,
                              recorder_status=lambda: {"state": "idle"}, live_help=None)
    controls = Controls(SimpleNamespace(), service, None)
    local, _, other = addresses(1234, "https://phone.example")
    server = SimpleNamespace(controls=controls, addresses={a.host: a for a in (local, other)},
                             gate=SimpleNamespace(is_session=lambda _: True))

    def call(body, address=local, status=200, origin=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        h = object.__new__(Handler)
        h.server, h.headers, h.rfile = server, Message(), io.BytesIO(data)
        h.path = "/api/app/settings/sources"
        h.headers["Host"], h.headers["Origin"] = address.host, origin or address.origin
        h.headers["Content-Type"], h.headers["Content-Length"] = "application/json", str(len(data))
        h._json = lambda answer, code=200: setattr(h, "result", (code, answer))
        h.do_POST()
        assert h.result[0] == status, h.result
        return h.result[1]

    path = root / "live-help.toml"

    def draft():
        loaded = call({"action": "load"})
        return {key: loaded[key] for key in ("clients", "sources", "digest")} | {"action": "save"}

    return SimpleNamespace(call=call, draft=draft, root=root, file=path, other=other,
                           controls=controls, server=server, service=service)


CLIENT = {"id": "orchid", "names": ["Orchid"]}
PLANE = {"id": "plane", "kind": "tracker", "project": "SSG"}
HAND = """# Keep this
never_trackers = ["NOR"] # private

[[sources]]  # tickets
project='SSG'
kind="tracker"
client = "orchid" # stays
id = "plane"

[[clients]] # my notes
names = [ "Orchid", "Orchid #2" ] # alias
id = "orchid"
""".replace("\n", "\r\n").encode()


def test_preserve_order_comments_optional_fields_backup_and_remove(page):
    page.file.write_bytes(HAND)
    request = page.draft()
    assert "NOR" not in str(request) and not request["clients"][0].get("send")
    request["clients"][0]["names"] = ["Orchid", 'Orchid "GmbH"']
    assert page.call(request) == {"needs_restart": False}
    backup = page.file.with_suffix(".toml.bak")
    assert backup.read_bytes() == HAND
    first = page.file.read_bytes()
    assert first.split(b"names")[0] == HAND.split(b"names")[0]
    assert first.endswith(b'# alias\r\nid = "orchid"\r\n')
    assert rule.load_rule(page.file).clients[0].names[1] == 'Orchid "GmbH"'
    if os.name != "nt":
        for path in (page.file, backup):
            assert path.stat().st_mode & 0o777 == 0o600
    request = page.draft()
    request["clients"].clear()
    del request["sources"][0]["client"]
    page.call(request)
    assert backup.read_bytes() == first
    assert rule.load_rule(page.file).sources[0].client is None
    for comment in (b"# stays", b"# alias", b"# my notes", b"# private"):
        assert comment in page.file.read_bytes()


def test_default_hidden_default_no_send_and_no_switch(page):
    page.call(page.draft() | {"clients": [CLIENT], "sources": [PLANE]})
    parsed = rule.load_rule(page.file)
    assert not parsed.clients[0].send and parsed.sources[0].client is None
    assert not load_config(page.root).live_help.enabled
    assert not (page.root / "config.toml").exists()


@pytest.mark.parametrize("initial", [None, HAND])
def test_digest_conflict_including_new_or_invalid_file(page, initial):
    if initial:
        page.file.write_bytes(initial)
    draft = page.draft()
    page.file.write_bytes(b"Orchid = [")
    assert page.call(draft, status=409) == {"error": list_file.CHANGED}
    assert page.file.read_bytes() == b"Orchid = ["


def test_configured_location_guard_and_stale_picker(page, tmp_path):
    old = page.draft()
    other = tmp_path / "orchid.toml"
    (page.root / "config.toml").write_text(f"[live_help]\nrule_file='{other}'\n")
    assert page.call(old, status=409)["error"] == list_file.CHANGED
    desk = page.service.live_help = Desk(other)
    reply = page.call(page.draft() | {"sources": [PLANE | {"client": "mine"}]})
    assert other.exists() and not page.file.exists() and reply["needs_restart"]
    with pytest.raises(DeskError, match="changed"):
        desk.pack("mine", ["plane"], 0)


def test_one_save_wins(page):
    request = page.draft()
    def save(name):
        try:
            page.controls.clients_and_sources(request | {"clients": [CLIENT | {"names": [name]}]})
        except RequestError as error:
            return str(error)
        return "saved"
    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(save, ["Kellerhof", "Orchid"])) == {"saved", list_file.CHANGED}


@pytest.mark.parametrize("text,reason", [
    ("clients='Orchid'", "list of clients"), ("sources='Orchid'", "list of sources"),
    ("never_trackers='Orchid'", "projects to skip"),
    ("[[clients]]\nid='orchid'\nnames='Orchid'", "list of names"),
    ("[[clients]]\nid='mine'\nnames=['Orchid']", "reserved"),
    ("[[clients]]\nid='Orchid'\nnames=['Orchid']", "lowercase"),
    ("[[clients]]\nid='orchid'\nnames=['']", "non-empty"),
    ("[[clients]]\nid='orchid'\nnames=['Orchid']\n" * 2, "client ID twice"),
    ("[[sources]]\nid='orchid'\nkind='other'", "kind"),
    ("[[sources]]\nid='orchid'\nkind='tracker'\nproject='SSG'\nclient='orchid'", "unknown client"),
    ("[[sources]]\nid='orchid'\nkind='folder'\npath='Orchid'", "full path"),
    ("[[sources]]\nid='orchid'\nkind='tracker'\nproject='SSG'\npath='Orchid'", "path or subfolder"),
    ("[[sources]]\nid='orchid'\nkind='tracker'\nproject='SSG'\n" * 2, "source ID twice"),
    ("sources=[{id='a',kind='tracker',project='SSG'},{id='b',kind='tracker',project='ssg'}]", "project twice"),
    ("Orchid = [", "syntax"), ("Orchid = 1", "unknown"), ("[[clients]]", "name"),
    ("[[clients]]\nid='orchid'\nnames=['Orchid']\nsend=1", "true or false"),
    ("[[sources]]\nid='orchid'\nkind='tracker'\nproject='plane_api_invented'", "project"),
])
def test_mistake_and_private_errors(page, text, reason, caplog):
    page.file.write_text(text)
    answer = page.call({"action": "load"}, status=409)
    assert reason in answer["error"]
    assert page.file.read_text() == text
    assert "Orchid" not in str((answer, Desk(page.file).state(), page.controls.state(), caplog.text))


def test_cannot_patch_multiline_and_parse_must_match(page, monkeypatch):
    earlier = HAND.replace(b'[ "Orchid", "Orchid #2" ]', b'[\n"Orchid", # important\n]')
    page.file.write_bytes(earlier)
    request = page.draft()
    request["clients"][0]["names"].append("Orchid GmbH")
    assert page.call(request, status=409)["error"] == list_file.BY_HAND
    page.file.write_bytes(HAND)
    monkeypatch.setattr(list_file, "render", lambda *_: HAND.decode() + "send = true\n")
    assert page.call(page.draft(), status=409)["error"] == list_file.BY_HAND
    assert page.file.read_bytes() == HAND and list(page.root.iterdir()) == [page.file]


@pytest.mark.parametrize("project", ["plane_api_invented", "a" * 11, "API_KEY", "SSG-1", "password"])
def test_keys_refused(page, project):
    answer = page.call(page.draft() | {"sources": [PLANE | {"project": project}]}, status=409)
    assert not page.file.exists() and project not in str(answer)


@pytest.mark.parametrize("change", [{"file": "orchid"}, {"clients": [CLIENT | {"send": 1}]},
                                      {"clients": [CLIENT] * 51}, {"sources": [PLANE | {"token": "x"}]},
                                      {"clients": [CLIENT | {"names": ["x" * 121]}]}])
def test_strict_json(page, change):
    page.call(page.draft() | change, status=409)
    page.call(b'{"action":"save","action":"load"}', status=400)
    page.call(b" " * (list_file.MAX_BYTES + 1), status=413)
    assert not page.file.exists()


def test_folder_reasons_without_names_or_contents(page, tmp_path, monkeypatch, caplog):
    notes = tmp_path / "Orchid"
    notes.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(notes, target_is_directory=True)
    file = notes / "notes.md"
    file.touch()
    monkeypatch.setattr(os, "scandir", lambda *_: pytest.fail("looked inside"))
    for path, reason in [
        ("//Orchid/notes", "Network"), ("Orchid", "full path"), (link / "Orchid", "link"),
        (page.root / "Orchid", "recordings"), (file, "folder"), (Path.home(), "smaller"),
        (Path.home().anchor, "smaller"), (notes / "OneDrive", "smaller"),
        (notes / "Proton Drive", "smaller"), (notes / "..", "unsafe"),
        (notes / "absent", "find"), (notes / "diabetes", "health"),
        *((notes / name, "never-list") for name in
          (".ssh", "journal", "health", "tax", "inbox", "raw notes", "todo")),
    ]:
        answer = page.call({"action": "folder", "path": str(path)}, status=409)
        assert reason in answer["error"] and "Orchid" not in str(answer)
    assert page.call({"action": "folder", "path": str(notes)}) == {}
    draft = page.draft() | {"sources": [{"kind": "folder", "id": "notes", "path": str(notes)}]}
    page.call(draft)
    assert checks._sources(page.service.config)[1]
    assert "Orchid" not in str((page.controls.state(), caplog.text, checks._sources(page.service.config)))


def test_summary_from_parsed_rule_for_each_call_and_no_client(page):
    clients = [CLIENT, {"id": "kh", "names": ["Kellerhof"], "send": True}]
    rows = [dict(id="s" + str(i), kind="tracker", project="SSG" + str(i), client=client)
            for i, client in enumerate(("mine", "kh", "orchid"))] + [PLANE]
    rows.append(dict(id="private", kind="tracker", project="ME", client="mine"))
    draft = page.draft() | {"clients": clients, "sources": rows}
    preview = page.call(draft | {"action": "preview"})["summary"]
    assert not page.file.exists()
    page.call(draft)
    parsed = rule.load_rule(page.file)
    assert [r["client"] for r in preview] == ["orchid", "kh", "mine"]
    for row in preview:
        for s in parsed.sources:
            try:
                rule.call_scope(parsed, row["client"], {s.id})
                readable = s.project.casefold() not in parsed.never_trackers
            except rule.RuleError:
                readable = False
            assert (s.id in row["read"]) == readable
            assert (s.id in row["hidden"]) != readable
            assert (s.id in row["send"]) == (readable and rule.may_send(parsed, s))


def test_route_guards_and_busy_cases(page):
    draft = page.draft()
    page.call(draft, address=page.other, status=403)
    page.call(draft, origin=page.other.origin, status=403)
    page.server.gate.is_session = lambda _: False
    page.call(draft, status=401)
    page.server.gate.is_session = lambda _: True
    for state in ("recording", "paused", "saving"):
        page.service.recorder_status = lambda: {"state": state}
        for payload in (draft, {"action": "load"}, {"action": "open"}):
            assert "recording" in page.call(payload, status=409)["error"]
    page.service.recorder_status = lambda: {"state": "idle"}
    desk = page.service.live_help = Desk(page.file)
    for attr in ("_packing", "_package"):
        setattr(desk, attr, object())
        desk._built_at = desk.clock()
        assert "package" in page.call(draft, status=409)["error"]
        setattr(desk, attr, None)
    assert not page.file.exists()


def test_picker_cancel_crash_hang_and_private_arguments(page, tmp_path, monkeypatch, caplog):
    notes = tmp_path / "Orchid"
    notes.mkdir()
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    def run(args, **kw):
        assert "Orchid" not in str(args) and kw["timeout"] > 0
        assert kw["stderr"] == subprocess.DEVNULL and not kw.get("shell")
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(stdout=result)
    from local_call_assistant.live_help import choices
    monkeypatch.setattr(choices, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(folder_picker.subprocess, "run", run)
    pick = dict(action="choose", kind="folder", client="mine")
    for result in (b"", str(notes).encode()):
        chosen = page.controls.clients_and_sources(pick, "local")
        assert len(chosen["tokens"]) == int(bool(result))
        assert chosen["names"] == (["Orchid"] if result else [])
        assert str(notes) not in str(chosen) and "Orchid" not in caplog.text
    for result in (subprocess.TimeoutExpired("Orchid", 1), subprocess.CalledProcessError(1, "Orchid")):
        with pytest.raises(RequestError) as error:
            page.controls.clients_and_sources(pick, "local")
        assert "Orchid" not in str(error.value) + caplog.text
        assert not folder_picker.WINDOW.locked()


def test_status_stream_and_disk_error_do_not_name_the_list(page, tmp_path, caplog, monkeypatch):
    from contextlib import nullcontext

    notes = tmp_path / "Orchid"
    notes.mkdir()
    folder = {"id": "notes", "kind": "folder", "path": str(notes)}
    page.call(page.draft() | {"clients": [CLIENT], "sources": [folder]})
    h = object.__new__(Handler)
    page.service.recorder = None
    h.server = SimpleNamespace(service=page.service,
                               streams=SimpleNamespace(one=lambda: nullcontext(lambda: True)))
    h.wfile = io.BytesIO()
    h.send_response = h._headers = h.end_headers = lambda *_: None
    h._page_closed = lambda _: True
    h.get_recorder_stream()
    assert json.loads(h.wfile.getvalue()) == {"state": "idle"}

    def broken(*args):
        raise OSError(1, str(notes))

    monkeypatch.setattr(list_file, "read", broken)
    answer = page.call({"action": "load"}, status=409)
    assert "Orchid" not in str((h.wfile.getvalue(), answer, page.controls.state(), caplog.text))


def test_nested_folder_requires_both_send_permissions_and_respects_never(page, tmp_path):
    outer = tmp_path / "notes"
    inner = outer / "project"
    inner.mkdir(parents=True)
    rows = [{"kind": "folder", "id": "outer", "client": "orchid", "path": str(outer)},
            {"kind": "folder", "id": "inner", "client": "mine", "path": str(inner)}]
    draft = page.draft() | {"clients": [CLIENT], "sources": rows, "action": "preview"}
    client, no_client = page.call(draft)["summary"]
    assert client["read"] == ["outer", "inner"] and client["send"] == []
    assert no_client["hidden"] == ["outer", "inner"]
    rows[0]["never"] = ["Project"]
    assert page.call(draft)["summary"][0]["hidden"] == ["inner"]
    rows[0]["never"] = ["../Orchid"]
    assert "subfolder" in page.call(draft, status=409)["error"]


def test_recheck_before_replace_and_atomic_failure(page, monkeypatch):
    page.file.write_bytes(HAND)
    request = page.draft() | {"sources": []}
    replace = os.replace
    def changed(source, target):
        replace(source, target)
        page.file.write_bytes(b"# changed")
    monkeypatch.setattr(os, "replace", changed)
    assert page.call(request, status=409)["error"] == list_file.CHANGED
    assert page.file.read_bytes() == b"# changed"

    def broken(source, target):
        raise OSError("Orchid")
    monkeypatch.setattr(os, "replace", broken)
    page.call(page.draft(), status=409)
    assert page.file.read_bytes() == b"# changed"
    assert not list(page.root.glob("*.tmp"))


def test_no_name_leaves_in_editor_arguments(page, monkeypatch):
    from local_call_assistant.web import controls
    seen = []
    page.file.write_bytes(HAND)
    monkeypatch.setattr(controls, "os", SimpleNamespace(name="nt", environ={"SystemRoot": "Windows"}))
    monkeypatch.setattr(controls.subprocess, "Popen", lambda cmd, **kwargs: seen.append(cmd))
    assert page.call({"action": "open"}) == {"opened": True}
    assert seen[0][1:] == ["live-help.toml"]
    assert str(page.root) not in str(seen) and "Orchid" not in str(seen)


def test_no_follow_for_file_links_and_no_directory_listing(page, tmp_path, monkeypatch):
    outside = tmp_path / "other"
    outside.write_bytes(HAND)
    page.file.symlink_to(outside)
    assert page.call({"action": "load"}, status=409)["error"] == list_file.LOCAL
    page.file.unlink()
    os.link(outside, page.file)
    assert page.call({"action": "load"}, status=409)["error"] == list_file.LOCAL
    assert outside.read_bytes() == HAND


def test_recording_start_during_preparation_stops_save(page, monkeypatch):
    from local_call_assistant.live_help import sources
    request = page.draft() | {"clients": [CLIENT]}
    prepare = sources.prepare

    def begin(config, body):
        result = prepare(config, body)
        page.service.recorder_status = lambda: {"state": "recording"}
        return result

    monkeypatch.setattr(sources, "prepare", begin)
    assert "recording" in page.call(request, status=409)["error"]
    assert not page.file.exists()


def test_picker_checks_selected_folder_and_busy_before_return(page, monkeypatch):
    from local_call_assistant.live_help import choices
    monkeypatch.setattr(choices, "os", SimpleNamespace(name="nt"))
    pick = dict(action="choose", kind="folder", client="mine")
    monkeypatch.setattr(folder_picker, "choose", lambda: str(page.root))
    with pytest.raises(RequestError, match="recordings"):
        page.controls.clients_and_sources(pick, "local")

    def begin():
        page.service.recorder_status = lambda: {"state": "paused"}
        return "Orchid"

    monkeypatch.setattr(folder_picker, "choose", begin)
    with pytest.raises(RequestError, match="recording"):
        page.controls.clients_and_sources(pick, "local")


def test_network_mount_and_cloud_list_are_not_touched(page, tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "network_mount", lambda path: path.name == "Orchid")
    answer = page.call({"action": "folder", "path": str(tmp_path / "Orchid")}, status=409)
    assert "Network" in answer["error"]
    cloud = tmp_path / "OneDrive"
    cloud.mkdir()
    (page.root / "config.toml").write_text(f"[live_help]\nrule_file='{cloud / 'Orchid.toml'}'")
    assert page.call({"action": "load"}, status=409)["error"] == list_file.LOCAL


def test_optional_name_choice_round_trips_without_reformatting(page):
    page.file.write_bytes(HAND)
    request = page.draft()
    assert "remove_names" not in request["clients"][0]
    page.call(request)
    assert page.file.read_bytes() == HAND
    for value in (False, True):
        request = page.draft()
        request["clients"][0]["remove_names"] = value
        page.call(request)
        assert rule.load_rule(page.file).clients[0].remove_names is value
        assert not rule.load_rule(page.file).clients[0].send
    request = page.draft()
    del request["clients"][0]["remove_names"]
    page.call(request)
    assert page.file.read_bytes() == HAND
    for bad in (0, 1, "false", None, []):
        request["clients"][0]["remove_names"] = bad
        page.call(request, status=409)
        with pytest.raises(rule.RuleError):
            rule.parse_rule({"clients": request["clients"]})


def test_keep_multiple_files_and_remove_without_changing_them(page, tmp_path, monkeypatch):
    from local_call_assistant.live_help import choices
    notes = tmp_path / "garden"
    notes.mkdir()
    paths = [notes / "plants.md", notes / "dates.txt"]
    for path in paths:
        path.write_text("Plant tulips in November.")
    original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in notes.iterdir()}
    monkeypatch.setattr(choices, "browse", lambda kind: list(map(str, paths)))
    def request(body):
        return page.controls.clients_and_sources(body, "local")
    result = request(dict(action="choose", client="mine", kind="file"))
    assert set(result) == {"tokens", "names"} and len(result["tokens"]) == 2
    assert result["names"] == [p.name for p in paths] and str(notes) not in str(result)
    rows = [dict(kind="file", id=f"page-{n}", client="mine", token=value)
            for n, value in enumerate(result["tokens"])]
    draft = page.draft() | {"sources": rows}
    preview = request(json.loads(json.dumps(draft | {"action": "preview"})))
    with pytest.raises(RequestError):
        request(json.loads(json.dumps(draft)))
    for row in rows:
        row["token"] = preview["tokens"][row["id"]]
    request(draft)
    saved = page.file.read_bytes()
    assert [s.path for s in rule.load_rule(page.file).sources] == list(map(str, paths))
    page.call(page.draft())
    assert page.file.read_bytes() == saved
    page.call(page.draft() | {"sources": []})
    assert not rule.load_rule(page.file).sources
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in notes.iterdir()} == original
