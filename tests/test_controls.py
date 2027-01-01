"""Quit and Settings on the page: only on this computer, and never through a recording."""

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from conftest import install_model
from test_first_start import Bench, bench  # noqa: F401
from test_page import NO_JOB, PUBLIC, Page, StandInRecorder, _example, page  # noqa: F401

from local_call_assistant import settings, version
from local_call_assistant.config import config_path, load_config
from local_call_assistant.desktop import first_start
from local_call_assistant.web import auth, controls as controls_module
from local_call_assistant.web.controls import CLOSED, QUIT, RESTART, Controls
from local_call_assistant.web.server import CONTROL_ROUTES, ROUTES

STATIC = Path(controls_module.__file__).parent / "static"


class Recording(StandInRecorder):
    def __init__(self) -> None:
        super().__init__()
        self.state = "recording"

    def status(self) -> dict:
        return {"state": self.state, "message": ""}


class Ends:
    """Stands in for the server's shutdown, so the page of the test stays up."""

    def __init__(self, controls: Controls, monkeypatch: pytest.MonkeyPatch) -> None:
        self.happened = threading.Event()
        monkeypatch.setattr(controls, "_shut_down", self.happened.set)


def with_controls(page: Page, monkeypatch: pytest.MonkeyPatch, **options) -> tuple[Controls, Ends]:
    page.server.controls = made = Controls(page.server, page.service, page.server.gate, **options)
    return made, Ends(made, monkeypatch)


def test_these_routes_are_checked_like_all_others_and_stay_on_this_computer(page: Page) -> None:
    assert not set(CONTROL_ROUTES) & set(ROUTES) and len(CONTROL_ROUTES) == 22
    page.server.controls = Controls(page.server, page.service, page.server.gate)
    host = PUBLIC.removeprefix("https://")
    _, headers, _ = page.call("POST", "/api/sign-in", {"key": auth.load_or_create_key(page.root)},
                              cookie="", host=host, origin=PUBLIC)
    elsewhere = headers["set-cookie"].split(";")[0]
    for route in CONTROL_ROUTES:
        path = _example(route).replace("check|trial|notice", "check").replace("download|speakers", "download")
        path = path.replace("controls.js|controls.css|sources.js|setup.js|setup.css|updates.js", "setup.js")
        assert not route.public
        assert page.call(route.method, path, host="evil.example")[0] == 421
        assert page.call(route.method, path, cookie="x=y")[0] == 401
        if route.method == "POST":
            assert page.call("POST", path, origin="http://evil.example")[0] == 403
        status, _, body = page.call(route.method, path, headers={"tailscale-funnel-request": "?1"})
        assert status == 403 and b"public internet" in body
        status = page.call(route.method, path, host=host, origin=PUBLIC, cookie=elsewhere)[0]
        assert status == (403 if route.local else 200), path
    assert [r.pattern.pattern for r in CONTROL_ROUTES if not r.local] == [
        r"/static/(controls\.js|controls\.css|sources\.js|setup\.js|setup\.css|updates\.js)"]
    assert page.server.controls.outcome is None


def test_settings_say_what_the_default_is_and_where_things_are_kept(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch)
    shown = page.json("GET", "/api/app/settings")
    assert set(shown["defaults"]) == set(shown["values"])
    assert shown["where"] == {"recordings": str(page.root),
                              "settings": str(config_path(page.root)), "old_window": None,
                              "models": str(settings.model_cache()), "parts": None}
    assert shown["setup"] is False and shown["ends_with_window"] is False
    assert shown["from_setup"] == {}  # no setup chose anything: the defaults are the start
    # Started any other way than by the installer, there is no first start to show.
    page.json("GET", "/api/app/setup", expect=404)
    page.json("POST", "/api/app/setup/start",
              {"model": "tiny", "graphics_card": False, "megabytes": 0}, expect=404)


def test_what_the_setup_chose_is_never_called_changed() -> None:
    script = (Path(controls_module.__file__).parent / "static" / "controls.js").read_text(encoding="utf-8")
    # Only the two settings the setup chooses start from it. Whatever sends something out
    # or lets somebody in starts at the program's own default, whatever a setup did.
    assert 'const FROM_SETUP = ["transcription", "model"];' in script
    for words in ('"Chosen in the setup."', '" In the setup: "', '"Use that again"', '" (from the setup)"'):
        assert words in script


def test_every_setting_has_its_explanation_and_a_place_for_its_default(page: Page) -> None:
    status, _, body = page.call("GET", "/")
    text = body.decode() if isinstance(body, bytes) else body
    assert status == 200
    for name in settings.DEFAULTS:
        assert f'id="default-{name}"' in text, name
        assert f'aria-controls="more-{name}"' in text, name
    assert text.count('class="info"') == text.count('id="default-') == len(settings.DEFAULTS)
    assert ">?</button>" not in text  # the explanation button is an i, as in the shared look
    assert 'id="setup-stages"' in text


def test_only_the_folder_with_the_recordings_is_opened(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch)
    opened: list[Path] = []
    monkeypatch.setattr(controls_module.os, "startfile", opened.append, raising=False)
    # Whatever the request names: the folder is the program's own.
    answer = page.json("POST", "/api/app/open-folder", {"folder": "C:/", "path": "C:/"})
    assert answer == {"folder": str(page.root), "opened": os.name == "nt"}
    assert opened == ([page.root] if os.name == "nt" else [])


def test_the_old_browser_folder_is_shown_and_opened_but_never_touched(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch)
    opened: list[Path] = []
    monkeypatch.setattr(controls_module.os, "startfile", opened.append, raising=False)
    old = page.root / "window"
    old.mkdir()
    (old / "notes.txt").write_text("mine", encoding="utf-8")
    # A folder that only has the name is nobody's old browser folder.
    assert page.json("GET", "/api/app/settings")["where"]["old_window"] is None
    page.json("POST", "/api/app/open-folder", {"old_window": True}, expect=404)
    (old / "Local State").touch()
    assert page.json("GET", "/api/app/settings")["where"]["old_window"] == str(old)
    answer = page.json("POST", "/api/app/open-folder", {"old_window": True, "path": "C:/"})
    assert answer == {"folder": str(old), "opened": os.name == "nt"}
    assert opened == ([old] if os.name == "nt" else [])
    assert (old / "notes.txt").read_text(encoding="utf-8") == "mine" and (old / "Local State").exists()


@pytest.mark.parametrize(("path", "held", "refuses"), [
    ("/api/app/settings/notice", "needs_attention", False),
    ("/api/app/settings/trial", "trial", True),
])
def test_only_work_someone_asked_for_holds_up_an_update(
        page: Page, monkeypatch: pytest.MonkeyPatch, path: str, held: str, refuses: bool) -> None:
    # The page asks for the reminder by itself while it loads. Install pressed in
    # that moment was refused with "Wait for the current work to finish."
    controls, _ = with_controls(page, monkeypatch)
    begun, go_on = threading.Event(), threading.Event()

    def slow(config):
        begun.set()
        go_on.wait(10)
        return "" if held == "trial" else False

    monkeypatch.setattr(controls_module.checks, held, slow)
    asking = threading.Thread(target=page.json, args=("POST", path, {}))
    asking.start()
    try:
        assert begun.wait(10)
        assert (path in controls._requests) == refuses
        if refuses:
            with pytest.raises(controls_module.updates.Refused):
                controls.admit_update(final=True)
        else:
            controls.admit_update(final=True)
        assert controls.updates.phase == ("" if refuses else "updating")
    finally:
        go_on.set()
        asking.join(10)


class Desk:
    """Stands in for the live-help desk: the stage it is in, and its lock."""

    def __init__(self, stage: str) -> None:
        self.stage, self._lock = stage, threading.RLock()

    def state(self) -> dict:
        return {"stage": self.stage}

    def free(self) -> bool:
        """Whether another request could start a package right now."""
        found: list[bool] = []

        def ask() -> None:
            found.append(self._lock.acquire(blocking=False))
            if found[0]:
                self._lock.release()

        asking = threading.Thread(target=ask)
        asking.start()
        asking.join()
        return found[0]


def test_nothing_private_is_opened_beside_an_open_package(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _ = with_controls(page, monkeypatch)
    opened: list[object] = []
    monkeypatch.setattr(controls_module.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(controls_module.subprocess, "Popen", lambda command, **_: opened.append(command[0]))
    script = (STATIC / "page.js").read_text(encoding="utf-8")
    stages = re.search(r"^const OPEN_STAGES = (\[[^\]]+\]);$", script, re.MULTILINE)
    assert stages and set(json.loads(stages.group(1))) == controls_module.PACKAGE_OPEN
    for stage in sorted(controls_module.PACKAGE_OPEN):
        monkeypatch.setattr(page.service, "live_help", Desk(stage))
        for path in ("/api/app/open-folder", "/api/app/settings/open-file"):
            answer = page.json("POST", path, {}, expect=409)
            assert answer["error"] == controls_module.BESIDE_A_PACKAGE and not opened
    # No package, or live help switched off: both open as before.
    for desk in (Desk("pick"), None):
        monkeypatch.setattr(page.service, "live_help", desk)
        assert page.json("POST", "/api/app/open-folder", {})["opened"] == (os.name == "nt")
        assert page.json("POST", "/api/app/settings/open-file", {})["opened"] == (os.name == "nt")
    assert opened == ([page.root, "notepad.exe"] * 2 if os.name == "nt" else [])
    # No package starts between the look at the desk and the window: the desk is held.
    monkeypatch.setattr(page.service, "live_help", desk := Desk("pick"))
    with made._no_package():
        assert not desk.free()
    assert desk.free()


def test_no_step_of_the_setup_shows_while_a_package_is_open_or_unknown() -> None:
    style = (STATIC / "setup.css").read_text(encoding="utf-8")
    assert ("body.package-on #first-start, body.package-unknown #first-start "
            "{ display: none !important; }") in style
    # The setup hides the page below only when no package is open: the search stays in reach.
    assert "body.in-setup #" not in style
    assert style.count("body.in-setup:not(.package-on, .package-unknown) #") == 5
    script = (STATIC / "setup.js").read_text(encoding="utf-8")
    assert 'document.body.matches(".package-on, .package-unknown")' in script
    text = (STATIC / "page.html").read_text(encoding="utf-8")
    assert '<span class="waits"> End the package for the call first, then set them up.</span>' in text
    assert "body.package-on #setup-note .waits { display: inline; }" in style


# What the summary shows for the smallest model without a graphics card, on a fresh bench.
START_TINY = {"model": "tiny", "graphics_card": False, "megabytes": 92 + 75}


def _until_done(setup: first_start.FirstStart) -> None:
    deadline = time.monotonic() + 30
    while setup.running() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not setup.running()


def test_the_first_start_holds_back_until_everything_is_there(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(page.service.worker, "add", sent.append)
    setup = bench.setup(card=None)
    made, ends = with_controls(page, monkeypatch, desktop=True, setup=setup)
    first = page.json("GET", "/api/app/setup")
    assert first["needed"] and first["held"] and first["reason"] == first_start.MISSING
    assert first["ends_with_window"] is False and first["card"] is None
    before = page.json("GET", "/api/app/settings")
    assert before["where"]["parts"] == str(setup.parts) and before["from_setup"] == {}
    # No recording is sent to be transcribed before the speech parts are there.
    page.service.worker.add(NO_JOB)
    assert sent == []
    page.json("POST", "/api/app/setup/finish", expect=409)
    page.json("POST", "/api/app/setup/start", {"model": "tiny"}, expect=400)
    # A yes counts for the download the page showed: without that number nothing starts,
    # and with another number than the program works out, nothing starts either.
    page.json("POST", "/api/app/setup/start", {"model": "tiny", "graphics_card": False}, expect=400)
    page.json("POST", "/api/app/setup/start",
              {"model": "tiny", "graphics_card": False, "megabytes": True}, expect=400)
    shown = first["plans"]["tiny"]["no_card"]
    assert shown == {"parts": True, "gpu": False, "model": True, "megabytes": 92 + 75,
                     "disk": 330 + 75, "program_disk": 330}
    refused = page.json("POST", "/api/app/setup/start",
                        {"model": "tiny", "graphics_card": False, "megabytes": 75}, expect=409)
    assert "changed since this page showed it" in refused["problem"]["what"]
    refused = page.json("POST", "/api/app/setup/start",
                        {"model": "enormous", "graphics_card": False, "megabytes": 0}, expect=409)
    assert refused["error"] == refused["problem"]["what"] and refused["problem"]["kept"]
    page.json("POST", "/api/app/setup/start", {"again": True}, expect=400)  # again of which run?
    page.json("POST", "/api/app/setup/start", {"again": True, "run": True}, expect=400)
    again = page.json("POST", "/api/app/setup/start", {"again": True, "run": first["run"]}, expect=409)
    assert again["problem"]["what"] == "There is nothing to try again."
    assert not setup.running() and not bench.calls()
    assert page.json("POST", "/api/app/setup/start",
                     {"model": "tiny", "graphics_card": False, "megabytes": shown["megabytes"]}) == {"run": 1}
    _until_done(setup)
    done = page.json("GET", "/api/app/setup")
    assert not done["needed"] and done["problem"] is None and done["result"]["model"] == "tiny"
    assert done["held"]  # decided when the program started; it starts again to use the parts
    assert made.outcome is None
    # Settings start from what the setup chose.
    assert page.json("GET", "/api/app/settings")["from_setup"] == {"model": "tiny", "transcription": True}
    assert page.json("POST", "/api/app/setup/finish") == {"restart": "now"}
    assert ends.happened.wait(5) and made.outcome == RESTART


def test_saving_settings_leaves_what_the_setup_chose(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    setup = bench.setup(card=None)
    with_controls(page, monkeypatch, desktop=True, setup=setup)
    megabytes = page.json("GET", "/api/app/setup")["plans"]["tiny"]["no_card"]["megabytes"]
    page.json("POST", "/api/app/setup/start",
              {"model": "tiny", "graphics_card": False, "megabytes": megabytes})
    _until_done(setup)
    chosen = {"model": "tiny", "transcription": True}
    assert page.json("GET", "/api/app/settings")["from_setup"] == chosen
    install_model("base", 145_217_532)
    page.json("POST", "/api/app/settings", {"values": {"model": "base", "transcription": False}})
    after = page.json("GET", "/api/app/settings")
    assert after["values"]["model"] == "base" and after["values"]["transcription"] is False
    assert after["from_setup"] == chosen  # only the next setup replaces it


def test_started_from_a_command_the_first_start_says_to_start_again_by_hand(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    setup = bench.setup(card=None)
    made, _ = with_controls(page, monkeypatch, setup=setup)
    page.json("POST", "/api/app/setup/start", START_TINY)
    _until_done(setup)
    assert page.json("POST", "/api/app/setup/finish") == {"restart": "by hand"}
    assert made.outcome is None


def test_a_program_that_worked_before_has_nothing_to_start_again(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    first = bench.setup(card=None)
    first.begin("tiny", False)
    _until_done(first)
    setup = bench.setup(card=None)  # the next start of the program: nothing is held back
    made, _ = with_controls(page, monkeypatch, desktop=True, setup=setup)
    shown = page.json("GET", "/api/app/setup")
    assert not shown["held"] and not shown["needed"]
    assert shown["plans"]["tiny"]["no_card"]["megabytes"] == 75  # only the model, from the stand-in's view
    page.json("POST", "/api/app/setup/start", {"model": "tiny", "graphics_card": False, "megabytes": 75})
    _until_done(setup)
    assert page.json("POST", "/api/app/setup/finish") == {"restart": None}
    assert made.outcome is None


def test_trying_again_from_any_window_takes_the_choice_that_was_confirmed(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    bench.say({"parts": "error sending request"})
    setup = bench.setup()  # with a graphics card, which this choice leaves out
    with_controls(page, monkeypatch, setup=setup)
    page.json("POST", "/api/app/setup/start", START_TINY)
    _until_done(setup)
    failed = page.json("GET", "/api/app/setup")
    assert failed["problem"]["action"] == "retry"
    assert failed["choice"] == {"model": "tiny", "graphics_card": False}
    assert failed["suggested"] == "large-v3"  # what another window would have ticked
    bench.say({})
    stale = page.json("POST", "/api/app/setup/start", {"again": True, "run": failed["run"] - 1}, expect=409)
    assert "started again since this window showed it" in stale["problem"]["what"]
    assert page.json("POST", "/api/app/setup/start",
                     {"again": True, "run": failed["run"]}) == {"run": failed["run"] + 1}
    _until_done(setup)
    done = page.json("GET", "/api/app/setup")
    assert done["problem"] is None and done["result"]["model"] == "tiny"
    assert [step["id"] for step in done["steps"]] == ["parts", "model", "check"]
    assert not any("gpu" in " ".join(call) for call in bench.calls() if call[:1] == ["pip"])
    assert "--no-graphics-card" in bench.calls()[-1]


def test_the_setup_is_only_cut_off_after_asking(
        page: Page, bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    bench.say({"parts": "slow"})
    setup = bench.setup(card=None)
    made, _ = with_controls(page, monkeypatch, desktop=True, setup=setup)
    page.json("POST", "/api/app/setup/start", START_TINY)
    assert page.json("GET", "/api/app")["busy"] == controls_module.SETTING_UP
    refused = page.json("POST", "/api/app/quit", expect=409)
    assert refused["reason"] == controls_module.WORKING and "downloaded" in refused["error"]
    assert made.outcome is None and setup.running()
    again = page.json("POST", "/api/app/setup/start", START_TINY, expect=409)
    assert again["problem"]["what"] == "The setup is running already."
    page.json("POST", "/api/app/setup/stop", expect=400)  # stop which run?
    stale = page.json("POST", "/api/app/setup/stop", {"run": 7}, expect=409)
    assert "started again since this window showed it" in stale["problem"]["what"] and setup.running()
    assert page.json("POST", "/api/app/setup/stop", {"run": 1}) == {"stopped": True}
    assert not setup.running()
    stopped = page.json("GET", "/api/app/setup")
    assert stopped["problem"]["what"] == "The setup was stopped." and stopped["needed"]
    assert page.json("GET", "/api/app")["busy"] is None


def test_a_page_started_without_them_has_no_such_routes(page: Page) -> None:
    assert page.json("GET", "/api/app", expect=404)["error"] == "there is no such page"
    page.json("POST", "/api/app/quit", {"anyway": True}, expect=404)
    assert page.call("GET", "/static/controls.js")[0] == 200  # the page itself always loads


def test_quit_ends_the_program(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = with_controls(page, monkeypatch, desktop=True, notice="Port 1 is used.")
    assert page.json("GET", "/api/app") == {"desktop": True, "notice": "Port 1 is used.",
                                            "busy": None, "ends_with_window": False,
                                            "started": made.started,
                                            "version": version.in_words()}
    # Another program each time: a window sees that the one it waited for is the new one.
    assert Controls(page.server, page.service, page.server.gate).started != made.started
    page.server.controls = made
    page.json("POST", "/api/app/quit", {"anyway": "yes"}, expect=400)
    assert made.outcome is None
    assert page.json("POST", "/api/app/quit") == {}
    assert ends.happened.wait(5) and made.outcome == QUIT


def test_nothing_ends_the_program_while_it_records(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = with_controls(page, monkeypatch, desktop=True)
    page.service.recorder = recorder = Recording()
    for state in ("recording", "paused", "saving"):
        recorder.state = state
        for body in ({}, {"anyway": True}):
            answer = page.json("POST", "/api/app/quit", body, expect=409)
            assert answer["reason"] == "recording" and "Stop and save it first" in answer["error"]
        answer = page.json("POST", "/api/app/settings", {"values": {"language": "de"}, "anyway": True},
                           expect=409)
        assert answer["reason"] == "recording"
    assert made.outcome is None and not (page.root / "config.toml").exists()
    recorder.state = "idle"
    page.json("POST", "/api/app/quit")
    assert ends.happened.wait(5)


def test_no_recording_starts_once_the_program_is_on_its_way_out(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple] = []
    page.service.start_recording = lambda *chosen, shown: started.append(chosen) or "a-job"
    with_controls(page, monkeypatch)
    start = {"state": "only-me", "remark": "", "summary": False, "destinations": page.service.overview_destinations()}
    assert page.json("POST", "/api/recorder/start", start) == {"job_id": "a-job"}
    page.json("POST", "/api/app/quit", {})  # nothing runs, so it ends: decided
    refused = page.json("POST", "/api/recorder/start", start, expect=409)
    assert refused["error"] == controls_module.CLOSING and len(started) == 1


def test_no_work_on_a_transcript_starts_once_the_program_is_on_its_way_out(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    added: list[str] = []
    page.service.worker.add = added.append
    with_controls(page, monkeypatch)
    page.service.worker.add("before")
    with page.server.streams.one() as may_stay:
        page.json("POST", "/api/app/quit", {})
        page.service.worker.add("after")  # the next start takes it up, nothing is cut off
        assert added == ["before"]
        assert may_stay()
        page.server.streams.end_all()  # what the shutdown does first
        assert not may_stay()  # the open page is let go ...
    with page.server.streams.one() as late:
        assert not late() and page.server.streams.count() == 0  # ... and none comes after


def test_work_on_a_transcript_is_only_cut_off_after_asking(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = with_controls(page, monkeypatch, desktop=True)
    (page.root / "slow").touch()
    job_id = page.upload()["job_id"]
    page.wait_for(job_id, lambda job: job["activity"] == "working")
    assert page.json("GET", "/api/app")["busy"] == "working"
    answer = page.json("POST", "/api/app/quit", expect=409)
    assert answer["reason"] == "working" and "is cut off" in answer["error"]
    assert page.json("POST", "/api/app/settings", {"values": {"language": "de"}},
                     expect=409)["reason"] == "working"
    assert made.outcome is None
    page.json("POST", "/api/app/quit", {"anyway": True})
    assert ends.happened.wait(5) and made.outcome == QUIT


def test_a_code_from_the_running_program_signs_one_window_in(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch)
    code = page.json("POST", "/api/app/code")["code"]
    status, headers, _ = page.call("POST", "/api/sign-in", {"code": code}, cookie="")
    assert status == 200 and headers["set-cookie"].startswith("lca_session=")
    assert page.call("POST", "/api/sign-in", {"code": code}, cookie="")[0] == 403  # only once


def test_settings_are_shown_saved_and_take_effect_by_starting_again(
        page: Page, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    made, ends = with_controls(page, monkeypatch, desktop=True)
    shown = page.json("GET", "/api/app/settings")
    assert shown["values"] == {"speakers": False, "mark_speakers": False, "terms": "", "transcription": True,
                               "model": "small", "language": "",
                               "device": "auto", "live": False, "summaries": False,
                               "remove_names": True, "web_remove_names": True,
                               "live_help": False, "inbox": "", "call_start": "off", "call_end": "auto"}
    assert shown["file"] == str(page.root / "config.toml") and len(shown["only_in_file"]) == 9
    assert page.json("POST", "/api/app/settings", {"values": shown["values"]}) == {"restart": None}
    assert made.outcome is None and not (page.root / "config.toml").exists()
    for body in ({}, {"values": []}, {"values": {}, "anyway": 1}):
        page.json("POST", "/api/app/settings", body, expect=400)
    for values in ({"port": 1}, {"model": "../x"}, {"inbox": str(tmp_path / "missing")}):
        assert "error" in page.json("POST", "/api/app/settings", {"values": values}, expect=409)
    page.json("POST", "/api/app/settings", {"values": {"model": "large-v3"}}, expect=409)
    install_model("large-v3", 3_087_284_237)
    assert page.json("POST", "/api/app/settings", {"values": {
        "model": "large-v3", "language": "de", "inbox": str(tmp_path)}}) == {"restart": "now"}
    assert ends.happened.wait(5) and made.outcome == RESTART
    config = load_config(page.root)
    assert (config.transcription.model, config.transcription.language) == ("large-v3", "de")
    assert config.obsidian.inbox == tmp_path


def test_the_live_switches_take_effect_with_a_new_start(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _ends = with_controls(page, monkeypatch, desktop=True)
    assert page.service.live_help is None  # off until it is switched on
    assert page.json("POST", "/api/app/settings", {
        "values": {"live": True, "live_help": True}}) == {"restart": "now"}
    assert made.outcome == RESTART
    saved = load_config(page.root)
    assert saved.live.enabled and saved.live_help.enabled and not saved.claude.enabled


def test_settings_say_where_the_sound_goes_as_the_file_says_now(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch, desktop=True)
    assert page.json("GET", "/api/app/settings")["transcription_elsewhere"] is False
    # Changed in an editor while the program runs: work on the next recording reads the
    # file, so the page must not go on saying that the sound stays on this computer.
    (page.root / "config.toml").write_text(
        '[transcription]\nenabled = true\nmodel = "tiny"\n'
        '[homeserver]\nenabled = true\nhost = "server"\nremote_command = "/usr/bin/lca"\n',
        encoding="utf-8")
    assert load_config(page.root).homeserver.enabled  # the file is one the program accepts
    shown = page.json("GET", "/api/app/settings")
    assert shown["transcription_elsewhere"] is True and shown["values"]["model"] == "tiny"
    # What the page showed can be taken back from the page: the change is measured
    # against the file, not against the settings the program started with.
    made = page.server.controls
    assert page.json("POST", "/api/app/settings", {"values": {"model": "small"}}) == {"restart": "now"}
    assert load_config(page.root).transcription.model == "small" and made.outcome == RESTART
    for mistake in ("[page]\nport = 80\n", 'obsidian = "C:/Notes"\n'):
        (page.root / "config.toml").write_text(mistake, encoding="utf-8")
        assert page.json("GET", "/api/app/settings")["values"]["model"] == "small"  # as it runs


def test_only_what_was_asked_for_is_written(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _ends = with_controls(page, monkeypatch, desktop=True)
    path = page.root / "config.toml"
    # A section written as a value: saving says so and writes nothing.
    path.write_text('obsidian = "C:/Notes"\n', encoding="utf-8")
    refused = page.json("POST", "/api/app/settings", {"values": {"language": "de"}}, expect=409)
    assert "mistake" in refused["error"] and path.read_text(encoding="utf-8") == 'obsidian = "C:/Notes"\n'
    # Summaries were switched on in an editor while the page was open. The page sends
    # the one choice the user changed; nothing else is put back as it was before.
    path.write_text("[claude]\nenabled = true\n", encoding="utf-8")
    assert page.json("GET", "/api/app/settings")["values"]["summaries"] is True
    assert page.json("POST", "/api/app/settings", {"values": {"language": "de"}}) == {"restart": "now"}
    saved = load_config(page.root)
    assert saved.claude.enabled and saved.transcription.language == "de" and made.outcome == RESTART


def test_settings_report_when_the_running_program_needs_a_restart(tmp_path: Path) -> None:
    service = Mock(calls=None, config=load_config(tmp_path))
    controls = Controls(Mock(), service, Mock())
    assert controls.settings()["needs_restart"] is False
    # A file-only choice can require a restart even when both switches still match.
    config_path(tmp_path).write_text('[live_help]\nrule_file = "other.toml"\n', encoding="utf-8")
    assert controls.settings()["needs_restart"] is True
    service.config = load_config(tmp_path)
    assert controls.settings()["needs_restart"] is False


def test_saving_starts_again_when_the_file_says_more_than_the_program_knows(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _ends = with_controls(page, monkeypatch, desktop=True)
    assert page.json("POST", "/api/app/settings", {"values": {}}) == {"restart": None}
    assert made.outcome is None  # nothing to write, nothing new in the file
    # Who writes the summaries was changed in an editor. The program still asks for
    # consent with the old name, so Save starts it again, with nothing left to write.
    text = "[claude]\nenabled = true\n"
    (page.root / "config.toml").write_text(text, encoding="utf-8")
    assert page.json("POST", "/api/app/settings", {"values": {}}) == {"restart": "now"}
    assert made.outcome == RESTART
    assert (page.root / "config.toml").read_text(encoding="utf-8") == text


@pytest.mark.parametrize("text", ['[live_help]\nrule_file = "other.toml"\n', '[live]\nmodel = "tiny"\n'])
def test_saving_starts_again_for_what_only_the_file_says_about_the_live_settings(
        page: Page, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    with_controls(page, monkeypatch, desktop=True)
    (page.root / "config.toml").write_text(text, encoding="utf-8")
    assert page.json("POST", "/api/app/settings", {"values": {}}) == {"restart": "now"}


def test_the_two_icons_are_switched_from_the_page(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch, desktop=True)
    off_and_on = {"desktop": False, "start_menu": True}
    assert page.json("GET", "/api/app/settings")["shortcuts"] is None  # no launcher set this up
    refused = page.json("POST", "/api/app/shortcuts", off_and_on, expect=409)
    assert "not started from it" in refused["error"]
    for body in ({}, {"desktop": "no", "start_menu": True}, {"desktop": False}):
        page.json("POST", "/api/app/shortcuts", body, expect=400)
    asked: list[dict] = []
    monkeypatch.setattr(controls_module.shortcuts, "state", lambda: {"desktop": True, "start_menu": True})
    monkeypatch.setattr(controls_module.shortcuts, "change", lambda wanted: asked.append(wanted) or wanted)
    assert page.json("GET", "/api/app/settings")["shortcuts"] == {"desktop": True, "start_menu": True}
    assert page.json("POST", "/api/app/shortcuts", off_and_on) == {"shortcuts": off_and_on}
    assert asked == [off_and_on]


def test_started_from_a_command_it_says_to_start_again_by_hand(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _ = with_controls(page, monkeypatch, desktop=False)
    page.service.recorder = Recording()
    page.json("POST", "/api/app/settings", {"values": {"summaries": True}}, expect=409)
    page.service.recorder = None
    assert page.json("POST", "/api/app/settings",
                     {"values": {"summaries": True}}) == {"restart": "by hand"}
    assert made.outcome is None and load_config(page.root).claude.enabled


@pytest.mark.skipif(sys.platform != "win32", reason="opens the Windows editor")
def test_the_settings_file_is_made_before_it_is_shown(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with_controls(page, monkeypatch)
    started = []
    monkeypatch.setattr(controls_module.subprocess, "Popen", lambda command, **_: started.append(command))
    monkeypatch.setattr(controls_module.os, "name", "nt")
    answer = page.json("POST", "/api/app/settings/open-file")
    file = page.root / "config.toml"
    assert answer == {"file": str(file), "opened": True} and started == [["notepad.exe", str(file)]]
    assert file.read_text(encoding="utf-8").startswith("# Settings of") and load_config(page.root)
    file.write_text("max_attempts = 4\n", encoding="utf-8")
    page.json("POST", "/api/app/settings/open-file")
    assert file.read_text(encoding="utf-8") == "max_attempts = 4\n"  # never written over


def _watching(page: Page, monkeypatch: pytest.MonkeyPatch, first_page: float = 60.0):
    monkeypatch.setattr(controls_module, "WATCH_SECONDS", 0.02)
    monkeypatch.setattr(controls_module, "CLOSED_SECONDS", 0.3)
    monkeypatch.setattr(controls_module, "FIRST_PAGE_SECONDS", first_page)
    made, ends = with_controls(page, monkeypatch, desktop=True)
    made.watch()
    assert page.json("GET", "/api/app")["ends_with_window"]
    return made, ends


def test_the_program_ends_with_its_last_window(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = _watching(page, monkeypatch)
    assert not ends.happened.wait(0.8)  # no window yet: it is still on its way
    with page.server.streams.one(), page.server.streams.one():
        assert not ends.happened.wait(0.8)  # open
    assert ends.happened.wait(5) and made.outcome == CLOSED


def test_it_does_not_end_while_there_is_work_or_a_recording(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = _watching(page, monkeypatch)
    page.service.recorder = recorder = Recording()
    with page.server.streams.one():
        time.sleep(0.2)
    assert not ends.happened.wait(0.8)  # the window is gone, the recording is not
    (page.root / "slow").touch()
    job_id = page.upload()["job_id"]
    # Until the stand-in for the work has started all of itself, as in test_page.
    page.wait_for(job_id, lambda job: job["activity"] == "working"
                  and (page.root / "pids").exists() and (page.root / "pids").read_text())
    recorder.state = "idle"
    assert not ends.happened.wait(0.8)  # the recording is over, the work on a transcript is not
    page.json("POST", f"/api/jobs/{job_id}/delete")
    assert ends.happened.wait(5) and made.outcome == CLOSED


def test_a_window_that_never_appears_does_not_keep_it_running(
        page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = _watching(page, monkeypatch, first_page=0.2)
    assert ends.happened.wait(5) and made.outcome == CLOSED


def test_ending_twice_ends_once(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    made, ends = with_controls(page, monkeypatch, desktop=True)
    page.json("POST", "/api/app/quit")
    assert ends.happened.wait(5)
    ends.happened.clear()
    page.json("POST", "/api/app/settings", {"values": {"language": "de"}})
    time.sleep(0.2)
    assert made.outcome == QUIT and not ends.happened.is_set()
    assert NO_JOB  # (imported for the examples above)


@pytest.fixture
def speech_controls(tmp_path, monkeypatch):
    service = Mock(calls=None, config=load_config(tmp_path), recorder=None, live_help=None)
    service.recorder_status.return_value = {"state": "idle"}
    service.worker.busy_with.return_value = (None, [])
    made = Controls(Mock(), service, Mock(), desktop=True)
    Ends(made, monkeypatch)
    assert made.speech.command[0] == sys.executable
    assert "--no-settings" in made.speech.command
    yield made
    made.speech.cancel()
    made.download.cancel()


@pytest.mark.parametrize("desktop", [True, False])
def test_name_settings_wait_for_the_call_and_restart(speech_controls, desktop):
    controls = speech_controls
    controls.desktop = desktop
    controls.service.recorder = recorder = Recording()
    root = controls.service.config.runtime_root
    body = {"values": {"remove_names": False, "web_remove_names": False}, "anyway": True}
    for recorder.state in ("recording", "paused", "saving"):
        with pytest.raises(controls_module.Busy) as refused:
            controls.save_settings(body)
        assert refused.value.reason == "recording" and not config_path(root).exists()
    recorder.state = "idle"
    assert controls.save_settings(body) == {"restart": "now" if desktop else "by hand"}
    saved = load_config(root).privacy
    assert not saved.remove_names and not saved.web_remove_names


def speech_state(controls, condition):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        state = controls.speech.state()
        assert "private" not in str(state) and "example.org" not in str(state)
        if condition(state):
            return state
        time.sleep(0.01)
    pytest.fail(str(state))


# Run the real child and its pipe with the network and hardware replaced.
SPEECH_CHILD = """
import os, sys, time
from pathlib import Path
from local_call_assistant.desktop import prepare
from local_call_assistant import settings
def fetch(name, progress, may_download):
    print("private https://example.org", flush=True)
    print("25", flush=True)
    folder = settings.model_folder(name) / "snapshots" / "example"
    while not (settings.model_cache() / "continue").exists():
        time.sleep(.02)
    return str(folder), True

def attempt(folder, device):
    (settings.model_cache() / device).touch()
    if device == "cuda" or os.getenv("FAIL_TRIAL"):
        return "private error"

prepare.fetch_model = fetch
prepare.try_out = attempt
sys.exit(prepare.main())
"""


def fake_speech(controls):
    job = controls.speech
    job.command = [sys.executable, "-c", SPEECH_CHILD, "--no-settings", "--wait-for-check"]
    assert controls.start_speech("tiny")["running"]
    state = speech_state(controls, lambda s: s["have"] == 25)
    assert state["percent"] == 33 and state["model"] == "tiny"
    return state["run"]


def test_speech_waits_for_the_call_and_its_transcript(speech_controls, tmp_path):
    c = speech_controls
    run = fake_speech(c)
    assert c.settings()["speech"]["run"] == run and c.busy() == "download"
    with pytest.raises(controls_module.updates.Refused, match="model download"):
        c.admit_update(final=True)
    with pytest.raises(controls_module.Busy):
        c.save_settings({"values": {"language": "en"}})
    c.service.start_recording()
    c.service.recorder_status.return_value = {"state": "recording"}
    install_model("tiny")
    cache = settings.model_cache()
    (cache / "continue").touch()
    speech_state(c, lambda s: "Waiting" in s["message"])
    assert not (cache / "cuda").exists()
    c.service.worker.busy_with.return_value = ("transcript", [])
    c.service.recorder_status.return_value = {"state": "idle"}
    with pytest.raises(controls_module.RequestError, match="try-out"):
        c.save_settings({"values": {"model": "tiny"}, "anyway": True})
    time.sleep(0.5)
    assert not (cache / "cuda").exists()
    c.service.worker.busy_with.return_value = (None, [])
    state = speech_state(c, lambda s: not s["running"])
    assert state["ok"] and state["percent"] == 100
    assert state["message"] == "tiny is installed and works on this computer. Choose Save to use it."
    assert (cache / "cuda").exists() and (cache / "cpu").exists()
    assert c.busy() is None and not config_path(tmp_path).exists()
    assert c.save_settings({"values": {"model": "tiny"}}) == {"restart": "now"}


@pytest.mark.parametrize("quit_program", [True, False])
def test_one_download_across_both_jobs_until_cancel_or_quit(speech_controls, quit_program):
    c = speech_controls
    run = fake_speech(c)
    assert c.speech.cancel(run + 1)["running"]
    with pytest.raises(controls_module.RequestError):
        c.start_download()
    with pytest.raises(controls_module.RequestError):
        c.start_speech("base")
    with pytest.raises(controls_module.Busy):
        c.quit(False)
    child = c.speech._child
    if quit_program:
        c.quit(True)
    else:
        c.speech.cancel(run)
    assert child.poll() is not None
    assert c.busy() is None and "unfinished" in c.speech.state()["message"]
    if not quit_program:
        c.download.command = [sys.executable, "-c", "import time; time.sleep(30)"]
        assert c.start_download()["running"]
        with pytest.raises(controls_module.RequestError):
            c.start_speech("tiny")


def test_speech_routes_and_refusals(speech_controls, monkeypatch):
    c = speech_controls
    routes = [(verb, local) for verb, path, _, local in controls_module.ROUTE_SPECS
              if path == "/api/app/settings/speech"]
    assert routes == [("GET", True), ("POST", True)]
    handler = Mock()
    handler.server.controls = c
    for body in ({}, {"model": "tiny.en"}, {"model": "../path"}, {"model": []},
                 {"cancel": True}, {"model": "small", "path": "example"}):
        handler._body.return_value = body
        with pytest.raises(controls_module.RequestError):
            controls_module.post_speech(handler)
    for state in ("recording", "paused", "saving", "setup"):
        c.service.recorder_status.return_value = {"state": state}
        c.setup = Mock()
        c.setup.running.return_value = state == "setup"
        with pytest.raises(controls_module.RequestError, match="recording or setup"):
            c.start_speech("tiny")
    c.setup = None
    monkeypatch.setattr(controls_module.download.shutil, "disk_usage", lambda path: Mock(free=80 * 2**20))
    assert "Make room" in c.start_speech("tiny")["message"] and c.busy() is None


@pytest.mark.parametrize(("marker", "reason"), [("offline", "online"), ("disk", "room"),
                                                ("other", "failed"), ("ready", "failed")])
def test_download_failures_are_fixed_words(speech_controls, marker, reason):
    c = speech_controls
    c.speech.command = [sys.executable, "-c", f"print('private'); print('{marker}'); exit(1)"]
    c.start_speech("tiny")
    assert reason in speech_state(c, lambda s: not s["running"])["message"]


def test_speech_that_does_not_run_is_reported(speech_controls, monkeypatch):
    monkeypatch.setenv("FAIL_TRIAL", "1")
    fake_speech(speech_controls)
    (settings.model_cache() / "continue").touch()
    state = speech_state(speech_controls, lambda s: not s["running"])
    assert not state["ok"] and "did not run" in state["message"]
    install_model("tiny")
    with pytest.raises(controls_module.RequestError, match="again"):
        speech_controls.save_settings({"values": {"model": "tiny"}})
    monkeypatch.delenv("FAIL_TRIAL")
    speech_controls.start_speech("tiny", try_only=True)
    assert "--no-download" in speech_controls.speech._command()
    assert speech_state(speech_controls, lambda s: not s["running"])["ok"]


def test_check_says_where_to_get_the_live_model(speech_controls, monkeypatch):
    def local(config):
        return {"lines": ["The live speech model is not here yet. The first live text downloads it."]}

    monkeypatch.setattr(controls_module.checks, "local", local)
    assert "Settings can download it under Live text" in str(speech_controls.check("check"))


def test_slow_disk_does_not_hold_up_a_call_or_cancel(speech_controls, monkeypatch):
    c = speech_controls
    entered, finish = threading.Event(), threading.Event()

    def slow(path):
        entered.set()
        finish.wait(5)
        return Mock(free=100 * 2**20)

    monkeypatch.setattr(controls_module.download.shutil, "disk_usage", slow)
    launch = threading.Thread(target=c.start_speech, args=("tiny",))
    launch.start()
    try:
        assert entered.wait(2)
        assert c.busy() == "download"
        recording = threading.Thread(target=c.service.start_recording)
        recording.start()
        recording.join(1)
        assert not recording.is_alive()
        c.speech.cancel()
    finally:
        finish.set()
        launch.join(3)
    assert "cancelled" in c.speech.state()["message"] and c.busy() is None


def test_a_call_during_the_try_out_releases_the_card_and_retries_from_disk(speech_controls):
    c = speech_controls
    c.speech.command = [sys.executable, "-c", """
import os, sys, time
print('check', flush=True)
if os.read(0, 1) != b'1':
    sys.exit(1)
if '--no-download' not in sys.argv:
    time.sleep(20)
print('ready')
"""]
    c.start_speech("tiny")
    run = speech_state(c, lambda s: "Trying out" in s["message"])["run"]
    first = c.speech._child
    c.service.start_recording()
    c.service.recorder_status.return_value = {"state": "recording"}
    speech_state(c, lambda s: "Waiting" in s["message"])
    assert first.poll() is not None
    c.service.recorder_status.return_value = {"state": "idle"}
    state = speech_state(c, lambda s: not s["running"])
    assert state["run"] == run and state["ok"]


def test_closing_the_last_window_waits_for_a_speech_download(speech_controls, monkeypatch):
    c = speech_controls
    fake_speech(c)
    monkeypatch.setattr(controls_module, "WATCH_SECONDS", 0.01)
    monkeypatch.setattr(controls_module, "FIRST_PAGE_SECONDS", 0)
    monkeypatch.setattr(controls_module, "CLOSED_SECONDS", 0.05)
    c.server.streams.count.return_value = 0
    c.watch()
    time.sleep(0.2)
    assert c.outcome is None
    c.speech.cancel()
    deadline = time.monotonic() + 3
    while c.outcome is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert c.outcome == CLOSED


def test_speaker_download_requires_a_local_click_and_shares_the_download_slot(speech_controls, monkeypatch):
    controls = speech_controls
    routes = [(verb, local) for verb, path, _, local in controls_module.ROUTE_SPECS
              if re.fullmatch(path, "/api/app/settings/speakers")]
    assert routes == [("GET", True), ("POST", True)]
    handler = Mock()
    handler.server.controls = controls
    launch = Mock(return_value={})
    monkeypatch.setattr(controls.speakers, "launch", launch)
    controls_module.get_download(handler, "speakers")
    handler._body.return_value = {"url": "other"}
    with pytest.raises(controls_module.RequestError):
        controls_module.post_download(handler, "speakers")
    launch.assert_not_called()
    handler._body.return_value = {}
    controls_module.post_download(handler, "speakers")
    launch.assert_called_once()
    assert controls.busy() == "download"
    with pytest.raises(controls_module.RequestError):
        controls.start_speech("small")
    handler._body.return_value = {"cancel": 1}
    controls_module.post_download(handler, "speakers")
    assert controls.speakers.stop.is_set()
