"""No display, network or engine needed."""
from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from local_call_assistant.desktop import page_window as page, window

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8123"
ADDRESS = ORIGIN + "/sign-in#invented"


@pytest.mark.parametrize("other", [
    "https://127.0.0.1:8123", "http://localhost:8123", ORIGIN + "4/", ORIGIN + "@evil.test",
    "http://evil.test@127.0.0.1:8123", ORIGIN + "\\evil.test", "file:///test", "about:blank",
    "//127.0.0.1:8123", "http://[", "data:text/html,test", "http://127.0.0.1:99999",
])
def test_origin(other):
    assert page.same_origin(ADDRESS, ORIGIN + "/?a=b")
    assert not page.same_origin(ADDRESS, other)


def test_browser_requires_https_and_a_click(monkeypatch):
    visits = []
    monkeypatch.setattr(page.webbrowser, "open", visits.append)
    for url in ("file:///x", "http://site", "javascript:x", "https://a@b", "https://[",
                "https://bad\\path", "https://", "https://site\n--option"):
        page.external(url, True)
    page.external("https://site", False)
    assert not visits
    page.external("https://site", True)
    assert visits == ["https://site"]


def test_protocol_fails_without_echoing_request():
    result = subprocess.run([sys.executable, "-I", page.__file__], input=b'{"address":"secret"}\n',
                            capture_output=True, timeout=10)
    assert result.stdout.strip() == b"failed" and not result.stderr


def test_protocol_and_lifetime(monkeypatch, tmp_path):
    import threading

    class Pipe(io.BytesIO):
        def close(self):
            pass

    commands = []
    stdin = Pipe()
    child = SimpleNamespace(stdin=stdin, stdout=Pipe(b"started\n"), wait=lambda timeout: 0,
                            poll=lambda: None)

    def launch(command, **kwargs):
        commands.append(command)
        assert kwargs["stdin"] == subprocess.PIPE and kwargs["stderr"] == subprocess.DEVNULL
        return child

    monkeypatch.setattr(window.subprocess, "Popen", launch)
    assert window._start(ADDRESS, tmp_path, threading.Event())
    assert window.is_open(tmp_path)
    assert not window.bring_to_front(tmp_path / "other")
    assert window.bring_to_front(tmp_path)
    window.close(tmp_path)
    assert not window.is_open(tmp_path)
    request, *actions = stdin.getvalue().splitlines()
    assert actions == [b"front", b"close"]
    assert json.loads(request) == dict(address=ADDRESS, title="Local Call Assistant",
                                       app_id=window.APP_ID, icon=str(window._icon()),
                                       data_folder=str(tmp_path / "page-window"))
    assert len(commands) == 1 and "invented" not in repr(commands)


@pytest.mark.parametrize("engine,started,yes", [(False, False, False), (False, False, True),
                                                (True, False, False), (True, False, True),
                                                (True, True, False)])
def test_one_browser_question_after_failure(monkeypatch, tmp_path, engine, started, yes):
    import threading

    events = []
    monkeypatch.setattr(window, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(window.window_engine, "ready", lambda _: engine)
    monkeypatch.setattr(window, "_start", lambda *_: events.append("launch") or started)
    monkeypatch.setattr(window.window_engine, "ask", lambda _, label, icon: events.append(label) or yes)
    monkeypatch.setattr(window.webbrowser, "open", events.append)

    def fresh():
        events.append("issue")
        return ADDRESS

    window._show(fresh, tmp_path, threading.Event())
    assert events == (["issue", "launch"] if engine else []) + ([] if started else ["Open in browser"]) + (
        ["issue", ADDRESS] if yes else [])


@pytest.mark.parametrize("installed,yes", [(True, False), (False, False), (False, True)])
def test_engine_setup_only_if_missing(monkeypatch, installed, yes):
    engine = window.window_engine
    events = []
    monkeypatch.setattr(engine, "present", lambda: installed)
    monkeypatch.setattr(engine, "ask", lambda *args: events.append("question") or yes)
    monkeypatch.setattr(engine, "install", lambda: events.append("install") or True)
    assert engine.ready(Path("icon")) == (installed or yes)
    assert events == ([] if installed else ["question"] + (["install"] if yes else []))


def test_registry_read_only_both_scopes(monkeypatch):
    from contextlib import nullcontext

    seen = []
    def read(hive, name):
        seen.append((hive, name))
        return {0: "0.0.0.0", 1: "144.0.1.2"}[hive], 1
    registry = SimpleNamespace(OpenKey=lambda hive, key: nullcontext(hive),
                               HKEY_CURRENT_USER=0, HKEY_LOCAL_MACHINE=1,
                               QueryValueEx=read, REG_SZ=1)
    monkeypatch.setitem(sys.modules, "winreg", registry)
    assert page.runtime_present()
    assert seen == [(0, "pv"), (1, "pv")]


@pytest.mark.parametrize("valid", [False, True])
def test_installer_is_held_across_signature_and_launch(tmp_path, monkeypatch, valid):
    from contextlib import contextmanager
    engine = window.window_engine
    events = []
    @contextmanager
    def hold(path):
        events.append("hold")
        assert path.read_bytes() == b"installer"
        yield
        events.append("release")

    monkeypatch.setattr(engine.ctypes, "windll", SimpleNamespace(
        shell32=SimpleNamespace(IsUserAnAdmin=lambda: False)), raising=False)
    monkeypatch.setattr(engine.update_files, "local_folder", lambda: tmp_path)
    monkeypatch.setattr(engine.update_files, "hold", hold)
    monkeypatch.setattr(engine.Transport, "stream", lambda *a: [b"installer"])
    monkeypatch.setattr(engine, "_verified", lambda path: events.append("verify") or valid)
    monkeypatch.setattr(engine, "present", lambda: True)
    monkeypatch.setattr(engine.subprocess, "run",
                        lambda *a, **k: events.append("start") or SimpleNamespace(returncode=0))
    assert engine.install() == valid
    assert events == ["hold", "verify"] + (["start"] if valid else []) + ["release"]
    assert all(host.endswith(".microsoft.com") for host in engine.HOSTS)


def test_gtk_policy_blocks_frames_and_automated_popups(monkeypatch):
    types = SimpleNamespace(RESPONSE=0, NAVIGATION_ACTION=1, NEW_WINDOW_ACTION=2)
    kit = SimpleNamespace(PolicyDecisionType=types, NavigationType=SimpleNamespace(LINK_CLICKED=3))
    events = []
    monkeypatch.setattr(page.webbrowser, "open", events.append)
    action = SimpleNamespace(get_request=lambda: action, get_uri=lambda: "https://example.org",
                             get_navigation_type=lambda: 3, get_frame_name=lambda: None,
                             is_user_gesture=lambda: False)
    decision = SimpleNamespace(get_navigation_action=lambda: action, get_response=lambda: action,
                               is_mime_type_supported=lambda: True, use=lambda: events.append("use"),
                               ignore=lambda: events.append("ignore"))
    for kind in (0, 1, 2):
        assert page.gtk_policy(kit, ADDRESS, decision, kind)
    action.is_user_gesture = lambda: True
    page.gtk_policy(kit, ADDRESS, decision, 2)
    action.get_uri = lambda: ORIGIN + "/page"
    page.gtk_policy(kit, ADDRESS, decision, 1)
    assert events == ["ignore"] * 4 + ["https://example.org", "use"]


@pytest.mark.parametrize("tty,reply", [(True, b"\n"), (True, b"\r\n"), (True, b""), (True, b"no\n"), (False, b"\n")])
def test_terminal_requires_enter(monkeypatch, capsys, tty, reply):
    stream = SimpleNamespace(isatty=lambda: tty, fileno=lambda: 0)
    monkeypatch.setattr(window, "sys", SimpleNamespace(stdin=stream, stdout=stream))
    events = []
    monkeypatch.setattr(window, "os", SimpleNamespace(read=lambda fd, size: reply))
    monkeypatch.setattr(window.webbrowser, "open", events.append)
    window.terminal(ORIGIN, lambda: events.append("issue") or ADDRESS)
    assert ("Press Enter" in capsys.readouterr().out) == tty
    assert events == (["issue", ADDRESS] if tty and reply in (b"\n", b"\r\n") else [])


@pytest.mark.parametrize("had_window", [False, True])
def test_new_port_only_restores_a_live_window(tmp_path, monkeypatch, had_window):
    from contextlib import nullcontext
    from local_call_assistant.cli import build_pipeline
    from local_call_assistant.config import Config
    from local_call_assistant.web import app

    config = Config(tmp_path)
    opened = []
    server = SimpleNamespace(server_address=("127.0.0.1", 8200), serve_forever=lambda: None)
    monkeypatch.setattr(app, "_page_server", lambda *a: nullcontext(server))
    monkeypatch.setattr(app, "_add_recorder", lambda *a: None)
    monkeypatch.setattr(app.Controls, "watch", lambda self: None)
    monkeypatch.setattr(window, "is_open", lambda root: had_window)
    desktop = app.Desktop(open_url=lambda address: opened.append(address()), port=8100)
    assert app.serve(config, build_pipeline(config), desktop=desktop, open_browser=False) == 0
    assert bool(opened) == had_window


def test_installer_only_restores_a_confirmed_window():
    source = (ROOT / "packaging/windows/installer.iss").read_text(encoding="utf-8")
    assert "HadWindow := (Code = WindowEnded) or (Code = WindowEnding)" in source
    assert "Args := Args + ' --background';" in source.split("if not HadWindow then")[1].split("end;")[0]
    assert "postinstall nowait skipifsilent unchecked; Check: MayOpenNow" in source
    assert source.count(f'AppUserModelID: "{window.APP_ID}"') == 2


def test_only_audited_browser_calls_exist():
    import re
    calls = []
    for folder in ("src", "scripts", "launcher", "packaging"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix not in (".py", ".ps1", ".cmd", ".iss", ".js"):
                continue
            source = path.read_text(encoding="utf-8-sig")
            launches = source
            if path.name == "call_programs.py":
                launches = re.sub(r'Program\("(Chrome|Edge)", \{"(msedge|chrome)\.exe": "seen"', "", source)
            if path.name == "trial_window.py":
                launches = launches.replace('assert not any(snapshot[p][1] in ("msedge.exe", "chrome.exe")', "")
            assert not re.search(r"(?i)\b(msedge|chrome)\.exe\b|--app=|window\.open\(", launches), path
            if path.suffix != ".py" or "webbrowser" not in source:
                continue
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert node.module != "webbrowser"
                if isinstance(node, ast.Import):
                    assert not any(n.name == "webbrowser" and n.asname for n in node.names)
                if isinstance(node, ast.Name) and node.id == "webbrowser":
                    parents = [n for n in ast.walk(tree) if isinstance(n, (ast.If, ast.FunctionDef))
                               and node in ast.walk(n)]
                    if parents[0].name == "_show":
                        assert "window_engine.ask" in ast.unparse(parents[-2].test)
                    gate = parents[-1].test
                    if parents[0].name == "terminal":
                        assert ast.unparse(gate) == r"os.read(sys.stdin.fileno(), 4096) in (b'\n', b'\r\n')"
                        calls.append((path.name, parents[0].name, "Enter"))
                    elif parents[0].name == "main":
                        assert isinstance(gate, ast.Compare) and isinstance(gate.ops[0], ast.Eq)
                        assert gate.comparators[0].value == "" and gate.left.func.id == "input"
                        calls.append((path.name, parents[0].name, "Enter"))
                    else:
                        calls.append((path.name, parents[0].name, ast.unparse(gate)))
    assert sorted(calls) == [
        ("page_window.py", "external", "clicked and url and (url[0] == 'https')"),
        ("show_recording.py", "main", "Enter"),
        ("window.py", "_show", "not cancelled.is_set()"),
        ("window.py", "terminal", "Enter"),
    ]


def test_pinned_gtk_signals_if_unpacked_source_available():
    from importlib.metadata import distribution, PackageNotFoundError
    try:
        dependency = distribution("pywebview")
    except PackageNotFoundError:
        pytest.skip("optional window extra absent")
    assert dependency.version == "6.2.1"
    source = dependency.locate_file("webview/platforms/gtk.py").read_text(encoding="utf-8")
    assert "connect('decide-policy', self.on_navigation)" in source
    assert "connect('load_changed', self.on_load_finish)" in source
    assert "register_script_message_handler('jsBridge')" in source
    # Match the extension points in the supplied backend, including bridge
    # injection and the unchecked browser call which must stay overridden.
    tree = ast.parse(source)
    hidden = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
              and any(isinstance(c, ast.Call) and ast.unparse(c.func) in
                      ("webbrowser.open", "inject_pywebview") for c in ast.walk(fn))}
    assert hidden == {"on_navigation", "on_load_finish"}
    gi = pytest.importorskip("gi")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import WebKit2
    for name in ("get_request", "is_user_gesture", "get_navigation_type", "get_frame_name"):
        assert hasattr(WebKit2.NavigationAction, name)
    assert hasattr(WebKit2.UserContentManager, "unregister_script_message_handler")


@pytest.mark.parametrize("open_browser", [False, True])
def test_serve_answers_while_terminal_waits_without_silent_fallback(tmp_path, monkeypatch, open_browser):
    from contextlib import nullcontext
    from local_call_assistant.cli import build_pipeline
    from local_call_assistant.config import Config
    from local_call_assistant.web import app

    monkeypatch.delenv("LCA_PAGE_WINDOW", raising=False)
    config = Config(tmp_path)
    server = SimpleNamespace(server_address=("127.0.0.1", 8200), serve_forever=lambda: None)
    monkeypatch.setattr(app, "_page_server", lambda *a: nullcontext(server))
    monkeypatch.setattr(app, "_add_recorder", lambda *a: None)
    monkeypatch.setattr(window.webbrowser, "open", pytest.fail)
    requests = []
    asking, served, done = threading.Event(), threading.Event(), threading.Event()

    def terminal(plain, fresh):
        asking.set()
        if served.wait(2):
            requests.append((plain, fresh, threading.current_thread().daemon))
        done.set()

    def serve_forever():
        if open_browser:
            assert asking.wait(2)
            served.set()
            assert done.wait(2)
        raise KeyboardInterrupt

    server.serve_forever = serve_forever
    monkeypatch.setattr(window, "terminal", terminal)
    monkeypatch.setattr(app.Gate, "new_code", lambda _: "invented")
    assert app.serve(config, build_pipeline(config), open_browser=open_browser) == 0
    assert asking.is_set() == open_browser
    if open_browser:
        assert len(requests) == 1
        plain, fresh, daemon = requests[0]
        assert daemon and plain == "http://127.0.0.1:8200/"
        assert fresh() == "http://127.0.0.1:8200/sign-in#invented"


@pytest.mark.parametrize("visible", [True, False])
@pytest.mark.parametrize("slow", [True, False])
def test_quit_reports_visibility_to_installer(monkeypatch, tmp_path, visible, slow):
    from local_call_assistant.config import Config
    from local_call_assistant.desktop import starter
    running = iter((True, slow))
    monkeypatch.setattr(starter, "_is_running", lambda _: next(running))
    monkeypatch.setattr(starter, "_started_from", lambda _: "this installation")
    monkeypatch.setattr(starter, "_sign_in", lambda *a: "session")
    monkeypatch.setattr(starter, "_post", lambda *a: ({"window": visible}, None))
    monkeypatch.setattr(starter, "END_SECONDS", 0)
    result = starter.ask_to_end(Config(tmp_path), False, "this installation")
    assert result == ((11 if slow else 10) if visible else (9 if slow else 0))


def test_windows_controls_are_restricted_before_navigation(monkeypatch):
    class Event:
        def __iadd__(self, callback):
            self.fire = lambda args: callback(None, args)
            return self

    filters = []
    core = SimpleNamespace(Settings=SimpleNamespace(), NavigationStarting=Event(), ContextMenuRequested=Event(),
                           AddWebResourceRequestedFilter=lambda *given: filters.append(given),
                           WebResourceRequested=Event(), Environment=SimpleNamespace(
                               CreateWebResourceResponse=lambda *given: given),
                           FrameNavigationStarting=Event(), PermissionRequested=Event(),
                           LaunchingExternalUriScheme=Event(), DownloadStarting=Event(),
                           NewWindowRequested=Event(), BasicAuthenticationRequested=Event())
    monkeypatch.setitem(sys.modules, "Microsoft.Web.WebView2.Core", SimpleNamespace(
        CoreWebView2PermissionState=SimpleNamespace(Deny="denied"),
        CoreWebView2WebResourceContext=SimpleNamespace(All="every kind"),
        CoreWebView2WebResourceRequestSourceKinds=SimpleNamespace(All="every source")))
    page._restrict(core, ADDRESS)
    assert filters == [("*", "every kind", "every source")]
    for uri, ours in ((ORIGIN + "/static/page.js", True), ("https://example.org/", False),
                      ("http://127.0.0.1:1/outside", False), ("http://localhost:8123/", False)):
        args = SimpleNamespace(Request=SimpleNamespace(Uri=uri), Response=None)
        core.WebResourceRequested.fire(args)
        assert (args.Response is None) == ours
        assert ours or args.Response[1] == 403
    assert core.Settings.AreBrowserAcceleratorKeysEnabled
    assert core.Settings.AreDefaultContextMenusEnabled

    class Items(list):
        Count = property(len)
        RemoveAt = list.pop

    allowed = ["undo", "redo", "cut", "copy", "paste", "selectAll"]
    items = Items(SimpleNamespace(Name=name, Kind="Command") for name in
                  ["searchWeb", "saveAs", *allowed, "inspectElement", "openLinkInNewWindow", "print"])
    items.append(SimpleNamespace(Name="copy", Kind="Submenu"))
    menu = SimpleNamespace(MenuItems=items)
    core.ContextMenuRequested.fire(menu)
    assert not menu.Handled and [item.Name for item in items] == allowed
    for unsupported in (Items(), None):
        menu = SimpleNamespace(MenuItems=unsupported)
        core.ContextMenuRequested.fire(menu)
        assert menu.Handled
    for name in ("IsPasswordAutosaveEnabled", "IsGeneralAutofillEnabled", "IsReputationCheckingRequired",
                 "AreDevToolsEnabled", "IsWebMessageEnabled", "AreHostObjectsAllowed"):
        assert getattr(core.Settings, name) is False
    for event in (core.NavigationStarting, core.FrameNavigationStarting):
        for uri in (ORIGIN + "/", "http://127.0.0.1:8124/", "https://example.org", "file:///x"):
            args = SimpleNamespace(Uri=uri)
            event.fire(args)
            assert args.Cancel == (uri != ORIGIN + "/")
    args = SimpleNamespace()
    core.PermissionRequested.fire(args)
    assert args.Handled and args.State == "denied" and not args.SavesInProfile
    for event in (core.LaunchingExternalUriScheme, core.DownloadStarting, core.BasicAuthenticationRequested):
        args = SimpleNamespace()
        event.fire(args)
        assert args.Cancel
    visits = []
    monkeypatch.setattr(page.webbrowser, "open", visits.append)
    for clicked in (False, True):
        args = SimpleNamespace(Uri="https://example.org", IsUserInitiated=clicked)
        core.NewWindowRequested.fire(args)
        assert args.Handled and len(visits) == int(clicked)
    del core.ContextMenuRequested
    page._restrict(core, ADDRESS)
    assert not core.Settings.AreDefaultContextMenusEnabled


def test_second_click_needs_more_than_a_browser_session():
    import threading
    from local_call_assistant.web import controls
    from local_call_assistant.web.auth import Gate

    requests = []
    gate = Gate("invented")
    state = SimpleNamespace(show_page=lambda: requests.append(True), gate=gate,
                            _lock=threading.Lock(), outcome=None)
    body = {}
    handler = SimpleNamespace(server=SimpleNamespace(controls=state), _body=lambda: body,
                              _json=lambda answer: None)
    with pytest.raises(controls.RequestError):
        controls.post_show(handler)
    assert not requests
    body["key"] = "invented"
    controls.post_show(handler)
    assert requests == [True]


def test_absent_terminal_never_starts_an_experimental_window(tmp_path, monkeypatch):
    monkeypatch.setenv("LCA_PAGE_WINDOW", "1")
    monkeypatch.setattr(window, "sys", SimpleNamespace(platform="linux", stdin=None, stdout=None))
    monkeypatch.setattr(window, "_start", lambda *_: pytest.fail("unattended"))
    window.open_page(lambda: ADDRESS, tmp_path)
    assert not window.opening(tmp_path)


def test_links_announce_the_browser():
    static = ROOT / "src/local_call_assistant/web/static"
    for file in static.iterdir():
        if file.suffix in (".html", ".js"):
            for line in file.read_text(encoding="utf-8").splitlines():
                if '"_blank"' in line:
                    assert "opens in your browser" in line


def test_window_trial_and_setup_cannot_be_skipped():
    script = (ROOT / "packaging/windows/Test-Installer.ps1").read_text(encoding="utf-8")
    assert script.index("trial_window.py") < script.index("# The speech parts, as")
    for launcher in ("packaging/windows/Build-Installer.ps1", "launcher/windows/Install-Parts.ps1"):
        assert "Install-WindowParts " in (ROOT / launcher).read_text(encoding="utf-8")
    parts = (ROOT / "launcher/windows/Window-Parts.ps1").read_text(encoding="utf-8")
    assert "--require-hashes --only-binary ':all:'" in parts
    update = (ROOT / "launcher/windows/Update-CallAssistant.ps1").read_text(encoding="utf-8")
    assert "Start-App" not in update and update.count("Start-Process") == 1
    assert "if (Confirm-Choice $text) { Start-Process $script:Parts.Home }" in update


@pytest.mark.parametrize("timeout", [False, True])
def test_user_close_waits_once_and_can_be_cancelled(monkeypatch, timeout):
    now = [0.0]
    monkeypatch.setattr(page.time, "monotonic", lambda: now[0])
    events = []
    task = SimpleNamespace(IsCompleted=False, Result=json.dumps("Close?"))
    view = SimpleNamespace(ExecuteScriptAsync=lambda script: events.append(script) or task)

    def close(reason="user"):
        event = SimpleNamespace(CloseReason=reason, Cancel=False)
        guard.request(None, event)
        if not event.Cancel:
            events.append("closed")

    def confirm(text):
        events.append(text)
        guard.poll()  # modal dialog pumps timer messages
        return accepted

    guard = page._CloseGuard(view, close, confirm, "user")
    accepted = False
    close()
    close()
    guard.poll()
    assert events == ["window.pageCloseQuestion()"]
    task.IsCompleted = True
    guard.poll()
    guard.poll()
    assert events == ["window.pageCloseQuestion()", "Close?"]
    accepted = True
    close()
    guard.poll()
    assert events[-3:] == ["window.pageCloseQuestion()", "Close?", "window.pageClosing()"]
    task.Result = "false"
    guard.poll()
    assert "closed" not in events
    assert events[-1] == "window.pageClosing.done"
    if timeout:
        task.IsCompleted = False
        now[0] = 4.99
        guard.poll()
        assert "closed" not in events
        now[0] = 5
    else:
        task.Result = "true"
    guard.poll()
    assert events.count("closed") == 1


def test_a_stop_that_failed_keeps_the_window_until_the_next_close(monkeypatch):
    monkeypatch.setattr(page.time, "monotonic", lambda: 0.0)
    replies = {"window.pageCloseQuestion()": "Close?", "window.pageClosing()": False,
               "window.pageClosing.done": "failed"}
    view = SimpleNamespace(ExecuteScriptAsync=lambda script: SimpleNamespace(
        IsCompleted=True, Result=json.dumps(replies[script])))
    closed = []
    guard = page._CloseGuard(view, lambda: closed.append(True), lambda text: True, "user")
    for _ in range(2):
        event = SimpleNamespace(CloseReason="user", Cancel=False)
        guard.request(None, event)
        for _ in range(5):
            guard.poll()
        assert event.Cancel and not closed
    replies["window.pageClosing()"] = True  # the page showed the failure, and the user closes again
    guard.request(None, SimpleNamespace(CloseReason="user", Cancel=False))
    guard.poll()
    guard.poll()
    assert closed == [True]


@pytest.mark.parametrize("reason", ["parent", "shutdown", "timeout", "empty", "failed"])
def test_no_question_for_forced_close_or_no_answer(monkeypatch, reason):
    now = [0.0]
    monkeypatch.setattr(page.time, "monotonic", lambda: now[0])
    requests, closed = [], []
    task = SimpleNamespace(IsCompleted=reason != "timeout", Result='""' if reason == "empty" else "null")
    view = SimpleNamespace(ExecuteScriptAsync=lambda script: requests.append(script) or task)

    def close():
        event = SimpleNamespace(CloseReason="shutdown" if reason == "shutdown" else "user", Cancel=False)
        guard.request(None, event)
        if not event.Cancel:
            closed.append(True)

    guard = page._CloseGuard(view, close, pytest.fail, "user")
    if reason == "parent":
        guard.finish()
    else:
        close()
    guard.poll()
    if reason == "timeout":
        now[0] = 0.99
        guard.poll()
        assert not closed
        now[0] = 1.0
        guard.poll()
        task.IsCompleted, task.Result = True, '"too late"'
        guard.poll()
    assert closed == [True]
    assert len(requests) == (0 if reason in ("parent", "shutdown") else 1)


def test_windows_shortcuts_keep_editing_find_zoom_reload_print_and_close():
    def blocked(key, ctrl=False, shift=False, alt=False):
        event = SimpleNamespace(KeyCode=key, Control=ctrl, Shift=shift, Alt=alt, Handled=False)
        page._shortcut(None, event)
        return event.Handled

    for key in ("F", "P", "R", "C", "V", "X", "A", "Z", "Y", "Oemplus", "OemMinus", "D0"):
        assert not blocked(key, ctrl=True)
    assert not blocked("F5") and not blocked("F4", alt=True)
    for key in ("N", "T", "S", "O", "J", "H", "U", "E", "L"):
        assert blocked(key, ctrl=True)
    for key in ("E", "L", "I", "C", "N"):
        assert blocked(key, ctrl=True, shift=True)
    assert blocked("F1") and blocked("F12")


def test_notes_are_refused_inside_the_window_folders(tmp_path):
    from local_call_assistant import settings
    from local_call_assistant.config import Config

    for name in ("window", "page-window"):
        notes = tmp_path / name / "Notes"
        notes.mkdir(parents=True)
        with pytest.raises(settings.SettingsError):
            settings.changes_from({"inbox": str(notes)}, Config(tmp_path))
        with pytest.raises(settings.SettingsError):
            settings.save(tmp_path, [settings.Change("obsidian", "inbox", str(notes))])
