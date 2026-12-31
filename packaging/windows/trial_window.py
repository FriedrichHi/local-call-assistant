"""GitHub Windows runner only. Exercise the installed helper before speech setup."""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import tempfile
import threading
import time
import wave
from ctypes import wintypes as win
from pathlib import Path

from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config
from local_call_assistant.desktop import window, window_engine
from local_call_assistant.storage.ingest import ingest_file
from local_call_assistant.web import server
from local_call_assistant.web.app import sign_in_address
from local_call_assistant.web.auth import Gate, load_or_create_key
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker


def processes() -> dict[int, tuple[int, str, int]]:
    script = """
Get-CimInstance Win32_Process | ForEach-Object {
    '{0}|{1}|{2}|{3}' -f $_.ProcessId,$_.ParentProcessId,$_.Name,$_.PrivatePageCount
}
"""
    output = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script])
    found = {}
    for line in output.decode(errors="replace").splitlines():
        pid, parent, name, size = line.split("|")
        found[int(pid)] = (int(parent), name.lower(), int(size or 0))
    return found


def check_form(root: Path, pid: int) -> None:
    user = ctypes.WinDLL("user32")
    user.FindWindowW.restype = win.HWND
    hwnd = win.HWND(user.FindWindowW(None, window.TITLE))
    owner = win.DWORD()
    assert hwnd and user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner)) and owner.value == pid
    assert user.SendMessageW(hwnd, 0x7F, 1, 0)  # WM_GETICON, ICON_BIG
    user.ShowWindow(hwnd, 6)
    assert user.IsIconic(hwnd)
    assert window.bring_to_front(root)
    deadline = time.monotonic() + 5
    while user.IsIconic(hwnd) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not user.IsIconic(hwnd)


def check_profile(folder: Path) -> None:
    assert folder.is_dir()
    # InPrivate can leave an empty profile. Inspect every profile it did persist.
    for path in folder.rglob("*"):
        if path.name in ("Preferences", "Secure Preferences", "Local State"):
            data = json.loads(path.read_bytes())
            assert not data.get("account_info")
            for profile in data.get("profile", {}).get("info_cache", {}).values():
                assert not profile.get("user_name") and not profile.get("gaia_id")
            for extension in data.get("extensions", {}).get("settings", {}).values():
                assert extension.get("location") == 5  # built-in component only
        if path.name == "Extensions" and path.is_dir():
            assert not list(path.iterdir())


def run(root: Path) -> None:
    assert window_engine.present(), "Runner needs the Evergreen WebView2 Runtime"
    config = Config(root)
    service = Service(config, build_pipeline(config), Worker(root))
    with wave.open(str(root / "invented.wav"), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        file.writeframes(bytes(32000))
    job = ingest_file(service.spool, root / "invented.wav", min_age_seconds=0)
    assert job.job_id
    gate = Gate(load_or_create_key(root))
    before = processes()
    blocked, signed_in, stayed = threading.Event(), threading.Event(), threading.Event()
    seen: list[str] = []

    class Outside(server.Handler):
        def do_GET(self) -> None:
            print("Outside request:", self.path, self.headers.get("Sec-Purpose"),
                  self.headers.get("Sec-Fetch-Dest"), flush=True)
            blocked.set()
            self._send(b"unexpected navigation", "text/plain")

    # An external origin on another loopback port. No Internet request or
    # debugger. The script runs only in the test server's in-memory copy.
    with server.PageServer(0, service, gate) as page, server.PageServer(0, service, gate) as other:
        other.RequestHandlerClass = Outside
        original = server.Handler._checked

        def observe(handler: server.Handler, method: str) -> None:
            original(handler, method)
            seen.append(f"{method} {handler.path}")  # invented data only
            if gate.is_session(handler._cookie()):
                if handler.path == "/api/jobs?signed-in":
                    signed_in.set()
                elif handler.path == "/api/jobs?still-here":
                    stayed.set()

        server.Handler._checked = observe
        server.STATIC["page.js"] += f"""
;(() => {{
  const timer = setInterval(() => {{
    if (!document.querySelector('#jobs a[href="#{job.job_id}"]')) return;
    clearInterval(timer);
    fetch('/api/jobs?signed-in');
    const link = document.createElement('a');
    link.href = 'http://127.0.0.1:{other.server_port}/outside';
    link.click();
    setTimeout(() => fetch('/api/jobs?still-here'), 1500);
  }}, 200);
}})();
""".encode()
        for host in (page, other):
            threading.Thread(target=host.serve_forever, daemon=True).start()
        try:
            assert window._start(sign_in_address(page.server_port, gate.new_code()), root,
                                 threading.Event()), "WebView2 did not load the signed-in page"
            child = window._children[root]
            signed_in.wait(15)
            stayed.wait(15)
            print("Window running:", child.poll() is None, "| signed in:", signed_in.is_set(),
                  "| page stayed after the outside link:", stayed.is_set(),
                  "| outside page reached:", blocked.is_set(), flush=True)
            if not (signed_in.is_set() and stayed.is_set()):
                print("Requests:", *seen, sep="\n  ", flush=True)
            assert not blocked.is_set(), "The window loaded an outside page"
            assert signed_in.is_set(), "The page did not list the recording"
            assert stayed.is_set(), "The page did not go on after the outside link"
            check_form(root, child.pid)
            time.sleep(30)
            snapshot = processes()
            tree = {child.pid}
            while more := {pid for pid, row in snapshot.items() if row[0] in tree} - tree:
                tree.update(more)
            assert any(snapshot[pid][1] == "msedgewebview2.exe" for pid in tree)
            print("Private MiB after 30 seconds, host and children:",
                  round(sum(snapshot[pid][2] for pid in tree) / 2**20, 1))
            assert not blocked.is_set()
            assert not any(snapshot[p][1] in ("msedge.exe", "chrome.exe") for p in snapshot.keys() - before.keys())
        finally:
            window.close(root)
            page.shutdown()
            other.shutdown()
        assert child.returncode == 0
        deadline = time.monotonic() + 20
        while tree.intersection(processes()) and time.monotonic() < deadline:
            time.sleep(0.5)
        assert not tree.intersection(processes())
        check_profile(root / "page-window")


if __name__ == "__main__":
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
