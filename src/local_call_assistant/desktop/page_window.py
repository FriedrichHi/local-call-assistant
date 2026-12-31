"""Standalone window host. UTF-8 JSON line in, one status out, then front/close lines.

Run as a file, with private pipes. Never print an exception, URL or the request.
The initial page can redirect after signing in. Report success only on its home page.
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

CLOSE_WAIT_SECONDS = 5.0
_FIELDS = {"address", "title", "icon", "data_folder", "app_id"}
_commands: queue.SimpleQueue[str] = queue.SimpleQueue()
_answered = False


def _url(value: str) -> tuple[str, str, int] | None:
    try:
        if re.search(r"[\\\x00-\x20\x7f]", value):
            return None
        url = urlsplit(value)
        if url.hostname and url.username is None and not url.netloc.endswith(":"):
            return url.scheme, url.hostname, url.port or 0
    except ValueError:
        pass
    return None


def same_origin(address: str, target: str) -> bool:
    origin = _url(address)
    return bool(origin and origin[:2] == ("http", "127.0.0.1") and origin[2]
                and origin == _url(target))


def external(address: str, clicked: bool) -> None:
    url = _url(address)
    if clicked and url and url[0] == "https":
        webbrowser.open(address)


def _answer(status: str) -> None:
    global _answered
    if not _answered:
        _answered = True
        print(status, flush=True)


def _loaded(request: dict[str, str], uri: str) -> None:
    if same_origin(request["address"], uri) and urlsplit(uri).path == "/":
        _answer("started")


def _listen() -> None:
    try:
        for line in sys.stdin.buffer:
            if line.strip() != b"front":
                break
            _commands.put("front")
    finally:
        _commands.put("close")  # including EOF on a parent crash


def _command() -> str | None:
    try:
        return _commands.get_nowait()
    except queue.Empty:
        return None


def runtime_present() -> bool:
    import winreg

    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, base in ((winreg.HKEY_CURRENT_USER, "SOFTWARE"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node")):
        try:
            with winreg.OpenKey(hive, base + "\\" + client) as key:
                version, kind = winreg.QueryValueEx(key, "pv")
                if kind == winreg.REG_SZ and re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version):
                    if version.strip(".0"):
                        return True
        except FileNotFoundError:
            continue
    return False


def _windows_policy(app_id: str) -> None:
    # The loader allows environment and policy to replace even explicit options.
    import winreg

    for name in list(os.environ):
        if name.upper().startswith("WEBVIEW2_"):
            del os.environ[name]
    base = r"Software\Policies\Microsoft\Edge\WebView2"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for option in ("AdditionalBrowserArguments", "BrowserExecutableFolder", "UserDataFolder",
                       "ReleaseChannels", "ReleaseChannelPreference", "ChannelSearchKind"):
            try:
                with winreg.OpenKey(hive, base + "\\" + option) as key:
                    for name in (app_id, Path(sys.executable).name, "*"):
                        try:
                            winreg.QueryValueEx(key, name)
                        except FileNotFoundError:
                            continue
                        raise RuntimeError("WebView2 override")
            except FileNotFoundError:
                continue


_EDIT_COMMANDS = {"undo", "redo", "cut", "copy", "paste", "selectAll"}


def _edit_menu(_: Any, event: Any) -> None:
    event.Handled = True
    try:
        items = event.MenuItems
        for index in reversed(range(items.Count)):
            item = items[index]
            if str(item.Kind) != "Command" or item.Name not in _EDIT_COMMANDS:
                items.RemoveAt(index)
        if items.Count:
            event.Handled = False
    except Exception:  # Never fall back to an unfiltered menu on an incompatible runtime.
        event.Handled = True


def _shortcut(_: Any, event: Any) -> None:
    # WinForms forwards WebView2 accelerator keys to KeyDown. Keep AltGr for typing.
    key = str(event.KeyCode)
    if key in ("F1", "F12"):
        event.Handled = True
    elif event.Control and not event.Alt and len(key) == 1:
        allowed = "GRVZ" if event.Shift else "ACFGPRVXYZ"
        if key not in allowed:
            event.Handled = True
    elif event.Alt and not event.Control and len(key) == 1:
        event.Handled = True


def _restrict(core: Any, address: str) -> None:
    from Microsoft.Web.WebView2.Core import (
        CoreWebView2PermissionState, CoreWebView2WebResourceContext as Context,
        CoreWebView2WebResourceRequestSourceKinds as Sources)

    def request(_: Any, event: Any) -> None:
        # WebView2 may already send the request of a navigation while the handler
        # below decides, even if it cancels. Answered here, nothing leaves.
        if not same_origin(address, event.Request.Uri):
            event.Response = core.Environment.CreateWebResourceResponse(None, 403, "Blocked", "")

    def navigate(_: Any, event: Any) -> None:
        event.Cancel = not same_origin(address, event.Uri)

    def popup(_: Any, event: Any) -> None:
        event.Handled = True
        external(event.Uri, event.IsUserInitiated)

    def deny(_: Any, event: Any) -> None:
        event.State = CoreWebView2PermissionState.Deny
        event.SavesInProfile = False
        event.Handled = True

    def cancel(_: Any, event: Any) -> None:
        event.Cancel = True

    core.AddWebResourceRequestedFilter("*", Context.All, Sources.All)
    core.WebResourceRequested += request
    core.NavigationStarting += navigate
    core.FrameNavigationStarting += navigate
    core.NewWindowRequested += popup
    core.LaunchingExternalUriScheme += cancel
    core.PermissionRequested += deny
    core.DownloadStarting += cancel
    core.BasicAuthenticationRequested += cancel
    settings = core.Settings
    for name in ("AreDevToolsEnabled", "AreDefaultContextMenusEnabled", "AreHostObjectsAllowed",
                 "IsWebMessageEnabled", "IsStatusBarEnabled",
                 "IsBuiltInErrorPageEnabled", "AreDefaultScriptDialogsEnabled",
                 "IsGeneralAutofillEnabled", "IsPasswordAutosaveEnabled",
                 "IsReputationCheckingRequired"):
        setattr(settings, name, False)
        if getattr(settings, name):
            raise RuntimeError("required setting unavailable")
    settings.AreBrowserAcceleratorKeysEnabled = True
    try:
        core.ContextMenuRequested += _edit_menu
        settings.AreDefaultContextMenusEnabled = True
    except Exception:
        settings.AreDefaultContextMenusEnabled = False


def _windows(request: dict[str, str]) -> None:
    if not runtime_present():
        _answer("no engine")
        return
    _windows_policy(request["app_id"])
    if ctypes.oledll.shell32.SetCurrentProcessExplicitAppUserModelID(request["app_id"]):
        raise OSError
    sdk = Path(sys.executable).parent / "webview2"
    sys.path.insert(0, str(sdk))
    import clr

    clr.AddReference("System.Drawing")
    clr.AddReference("System.Windows.Forms")
    for library in ("Core", "WinForms"):
        clr.AddReference(str(sdk / f"Microsoft.Web.WebView2.{library}.dll"))
    from Microsoft.Web.WebView2.Core import (CoreWebView2Environment as Environment,
                                            CoreWebView2EnvironmentOptions as Options,
                                            CoreWebView2ReleaseChannels as Channels)
    from System.Threading import ApartmentState, Thread, ThreadStart

    Environment.SetLoaderDllFolderPath(str(sdk))

    def run() -> None:
        try:
            options = Options(None, None, None, False, None)
            options.ReleaseChannels = Channels.Stable
            options.AreBrowserExtensionsEnabled = False
            options.AllowSingleSignOnUsingOSPrimaryAccount = False
            options.IsCustomCrashReportingEnabled = True
            options.ExclusiveUserDataFolderAccess = True
            if not Environment.GetAvailableBrowserVersionString(None, options):
                _answer("no engine")
                return
            _form(request, Environment, options)
        except Exception:
            _answer("failed")

    thread = Thread(ThreadStart(run))
    thread.SetApartmentState(ApartmentState.STA)
    thread.Start()
    thread.Join()


class _CloseGuard:
    """Poll on the UI timer. Blocking FormClosing would also block WebView2's reply."""

    def __init__(self, view: Any, close: Callable[[], None], confirm: Callable[[str], bool],
                 user_reason: Any) -> None:
        self.view, self.close, self.confirm = view, close, confirm
        self.user_reason = user_reason
        self.finished = self.pending = self.asking = self.accepted = False
        self.task: Any = None

    def request(self, _: Any, event: Any) -> None:
        if self.finished or event.CloseReason != self.user_reason:
            self.finished = True
            return
        event.Cancel = True
        if self.pending:
            return
        self.pending = True
        self.deadline = time.monotonic() + 1.0
        try:
            self.task = self.view.ExecuteScriptAsync("window.pageCloseQuestion()")
        except Exception:  # Engine unavailable. Close on the next tick, outside FormClosing.
            self.task = None

    def poll(self) -> None:
        if self.finished or self.asking or not self.pending:
            return
        reply = None
        if self.task is not None and time.monotonic() < self.deadline:
            if not self.task.IsCompleted:
                return
            try:
                reply = json.loads(self.task.Result)
            except Exception:  # Faulted .NET task or no usable script result.
                reply = None
        self.task = None
        if self.accepted:
            # ExecuteScriptAsync returns immediately for a JS promise. Poll the
            # page's completion flag without sending the request twice.
            if reply is False:
                self._closing_script("window.pageClosing.done")
                return
            if reply == "failed":  # The page says so. Another close asks again.
                self.pending = self.accepted = False
                return
        elif isinstance(reply, str) and reply:
            # A modal message box pumps timer events too.
            self.asking = True
            accepted = self.confirm(reply)
            self.asking = False
            if not accepted or self.finished:
                self.pending = False
                return
            self.accepted = True
            self.deadline = time.monotonic() + CLOSE_WAIT_SECONDS
            self._closing_script("window.pageClosing()")
            return
        self.finish()

    def _closing_script(self, script: str) -> None:
        try:
            self.task = self.view.ExecuteScriptAsync(script)
        except Exception:
            self.finish()

    def finish(self) -> None:
        if not self.finished:
            self.finished = True
            self.close()


def _form(request: dict[str, str], environment: Any, options: Any) -> None:
    from Microsoft.Web.WebView2.Core import CoreWebView2ScriptDialogKind as Kind
    from Microsoft.Web.WebView2.WinForms import WebView2
    from System import Action
    from System.Drawing import Icon
    from System.Windows.Forms import (Application, CloseReason, DialogResult, DockStyle, Form,
                                      FormWindowState, MessageBox, MessageBoxButtons,
                                      MessageBoxDefaultButton, MessageBoxIcon, Timer)

    Application.EnableVisualStyles()
    form = Form()
    form.Icon = Icon(request["icon"])
    form.Width, form.Height = 1040, 900
    form.Opacity = 0.0
    view = WebView2()
    view.KeyDown += _shortcut
    view.Dock = DockStyle.Fill
    form.Controls.Add(view)
    folder = request["data_folder"]
    timer = Timer()
    timer.Interval = 80
    creating = initializing = None
    navigating = False

    def confirm_close(text: str) -> bool:
        return MessageBox.Show(form, text, form.Text, MessageBoxButtons.OKCancel,
                               MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.OK

    closing = _CloseGuard(view, form.Close, confirm_close, CloseReason.UserClosing)
    form.FormClosing += closing.request

    def dialog(_: Any, event: Any) -> None:
        # Keep the page's destructive-action confirmations. WebView2 forbids
        # nested modal event loops inside its callbacks.
        deferred = event.GetDeferral()

        def show() -> None:
            try:
                if event.Kind == Kind.Alert:
                    MessageBox.Show(form, event.Message, form.Text)
                elif event.Kind == Kind.Beforeunload:
                    if closing.finished or (not closing.pending and confirm_close("Leave this page?")):
                        event.Accept()
                elif event.Kind == Kind.Confirm:
                    if MessageBox.Show(form, event.Message, form.Text, MessageBoxButtons.OKCancel) == DialogResult.OK:
                        event.Accept()
            finally:
                deferred.Complete()

        form.BeginInvoke(Action(show))

    def loaded(sender: Any, event: Any) -> None:
        # Sign-in can replace the first navigation before it completes.
        if (not _answered and event.IsSuccess and event.HttpStatusCode == 200
                and same_origin(request["address"], sender.Source)
                and urlsplit(sender.Source).path == "/"):
            form.Text = request["title"]
            form.Opacity = 1.0
            form.Activate()
            _answer("started")

    def tick(*_: Any) -> None:
        nonlocal creating, initializing, navigating
        try:
            command = _command()
            if command == "close":
                closing.finish()
            elif closing.pending:
                closing.poll()
            elif command == "front":
                if form.WindowState == FormWindowState.Minimized:
                    form.WindowState = FormWindowState.Normal
                form.Activate()
            elif navigating:
                return
            elif creating is None:
                creating = environment.CreateAsync(None, folder, options)
            elif initializing is None and creating.IsCompleted:
                env = creating.Result
                if Path(env.UserDataFolder).resolve() != Path(folder).resolve():
                    raise RuntimeError
                controller = env.CreateCoreWebView2ControllerOptions()
                controller.IsInPrivateModeEnabled = True
                initializing = view.EnsureCoreWebView2Async(env, controller)
            elif initializing is not None and initializing.IsCompleted:
                initializing.GetAwaiter().GetResult()
                view.AllowExternalDrop = False
                core = view.CoreWebView2
                _restrict(core, request["address"])
                core.ScriptDialogOpening += dialog
                core.NavigationCompleted += loaded
                navigating = True
                core.Navigate(request["address"])
        except Exception:
            closing.finish()

    timer.Tick += tick
    timer.Start()
    try:
        Application.Run(form)
    finally:
        timer.Dispose()
        form.Dispose()


def gtk_policy(webkit: Any, address: str, decision: Any, kind: Any) -> bool:
    types = webkit.PolicyDecisionType
    if kind == types.RESPONSE:
        if (decision.is_mime_type_supported()
                and same_origin(address, decision.get_response().get_uri())):
            decision.use()
            return True
    elif kind in (types.NAVIGATION_ACTION, types.NEW_WINDOW_ACTION):
        action = decision.get_navigation_action()
        target = action.get_request().get_uri()
        if kind == types.NEW_WINDOW_ACTION or action.get_frame_name() == "_blank":
            decision.ignore()
            external(target, action.is_user_gesture()
                     and action.get_navigation_type() == webkit.NavigationType.LINK_CLICKED)
            return True
        if same_origin(address, target):
            decision.use()
            return True
    decision.ignore()
    return True


def _linux(request: dict[str, str]) -> None:
    from importlib.metadata import version

    if version("pywebview") != "6.2.1":
        raise RuntimeError
    import webview
    from webview.platforms import gtk

    class Restricted(gtk.BrowserView):
        def __init__(self, window: Any) -> None:
            # The pinned backend queues load_uri in __init__. Do not allow
            # navigation until the bridge is gone and the signals are in place.
            self.ready = False
            super().__init__(window)
            self.manager.unregister_script_message_handler("jsBridge")
            settings = self.webview.get_settings().props
            settings.javascript_can_access_clipboard = settings.enable_media_stream = False
            self.webview.connect("permission-request", self.deny)
            self.webview.get_context().connect("download-started", lambda _, d: d.cancel())
            self.webview.connect("load-failed", self.failed)
            gtk.glib.timeout_add(80, self.commands)
            self.ready = True

        def commands(self) -> bool:
            command = _command()
            if command == "close":
                self.close_window()
                return False
            if command == "front":
                self.window.present()
            return True

        def failed(self, *_: Any) -> bool:
            if not _answered:
                self.close_window()
            return True

        def deny(self, _: Any, permission: Any) -> bool:
            permission.deny()
            return True

        def on_navigation(self, _: Any, decision: Any, kind: Any) -> bool:
            if not self.ready:
                decision.ignore()
                return True
            return gtk_policy(gtk.webkit, request["address"], decision, kind)

        def on_load_finish(self, view: Any, status: Any) -> None:
            if status == gtk.webkit.LoadEvent.FINISHED:
                view.set_opacity(1.0)
                _loaded(request, view.get_uri())

    gtk.BrowserView = Restricted
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.create_window(request["title"], request["address"], width=1040, height=900)
    webview.start(gui="gtk", http_server=False, private_mode=True, debug=False,
                  storage_path=request["data_folder"], icon=request["icon"])


def main() -> None:
    try:
        request = json.loads(sys.stdin.buffer.readline(32768))
        if (set(request) != _FIELDS or not all(isinstance(s, str) and s for s in request.values())
                or not same_origin(request["address"], request["address"])):
            raise ValueError
        threading.Thread(target=_listen, daemon=True).start()
        if sys.platform == "win32":
            _windows(request)
        elif sys.platform == "linux":
            _linux(request)
        else:
            _answer("no engine")
    except ImportError:
        _answer("no engine")
    except Exception:
        _answer("failed")
    _answer("failed")  # event loop ended before the first successful load


if __name__ == "__main__":
    main()
    os._exit(0)  # the pipe reader may still be blocked
