"""The first start of the installed program (desktop/first_start.py).

Nothing is downloaded here: a small stand-in plays uv and the program's own Python, and
says what the test tells it to. The real thing is tried on GitHub's Windows machine.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest
from conftest import install_model

from local_call_assistant import settings
from local_call_assistant.desktop import first_start, installed
from local_call_assistant.desktop.first_start import FirstStart

REPOSITORY = Path(__file__).resolve().parents[1]
CARD = {"name": "Invented RTX", "megabytes": 8000}
STAND_IN = '''
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
plan = json.loads(Path(os.environ["STAND_IN_PLAN"]).read_text())
with open(os.environ["STAND_IN_PLAN"] + ".calls", "a") as calls:
    calls.write(json.dumps(args) + "\\n")
if args[:2] == ["pip", "install"]:
    step = "gpu" if "gpu" in Path(args[args.index("-r") + 1]).name else "parts"
    answer = plan.get(step, "ok")
    if answer == "slow":
        time.sleep(60)
    if answer != "ok":
        print(answer)
        sys.exit(2)
    target = Path(args[args.index("--target") + 1])
    (target / step).mkdir(parents=True, exist_ok=True)
    (target / step / "module.py").write_text("made by the stand-in")
    cache = Path(os.environ["UV_CACHE_DIR"])
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "wheel").write_text("cached")
elif args[0] == "-c":
    sys.exit(0 if plan.get("imports", "ok") == "ok" else 1)
else:
    progress = Path(args[args.index("--progress") + 1])
    with progress.open("a") as lines:
        lines.write(json.dumps({"step": "model", "text": "Speech model tiny: 10 of 75 MB", "percent": 13}) + "\\n")
        lines.write(json.dumps({"step": "check", "text": "Trying the speech model", "percent": None}) + "\\n")
    time.sleep(0.5)
    if plan.get("model", "ok") != "ok":
        print(json.dumps({"ok": False, "kind": "offline", "error": plan["model"]}))
        sys.exit(1)
    if "--no-download" in args and plan.get("model_here", "yes") != "yes":
        print(json.dumps({"ok": False, "kind": "not-here", "error": "the model is not on this computer"}))
        sys.exit(1)
    card = "--no-graphics-card" not in args
    works = card and plan.get("card", "ok") == "ok"
    print(json.dumps({"ok": True, "model": args[args.index("--model") + 1],
                      "device": "cuda" if works else "cpu",
                      "graphics_card_problem": None if works or not card else "RuntimeError: no CUDA",
                      "downloaded": True, "settings": plan.get("settings", "created")}))
    sys.exit(0 if plan.get("ending", "ok") == "ok" else 1)
'''


class Bench:
    """A folder as the installer leaves it, with stand-ins for its tools."""

    def __init__(self, tmp_path: Path) -> None:
        self.folder = tmp_path / "Programs" / "Local Call Assistant"
        program = self.folder / installed.PROGRAM_FOLDER
        program.mkdir(parents=True)
        (program / first_start.REQUIREMENTS).write_text("parts==1 --hash=sha256:aa\n")
        (program / first_start.GPU_REQUIREMENTS).write_text("gpu==1 --hash=sha256:bb\n")
        self.root = tmp_path / "calls"
        self.root.mkdir()
        self.tool = tmp_path / "stand_in.py"
        self.tool.write_text(STAND_IN.replace("\\\\n", "\\n"))
        self.plan = tmp_path / "plan.json"
        self.say({})

    def say(self, plan: dict[str, str]) -> None:
        self.plan.write_text(json.dumps(plan))

    def calls(self) -> list[list[str]]:
        file = Path(str(self.plan) + ".calls")
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def setup(self, card: dict[str, object] | None = CARD) -> FirstStart:
        tool = [sys.executable, str(self.tool)]
        return FirstStart(self.folder, self.root, uv=tool, python=tool, find_card=lambda: card)


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bench:
    made = Bench(tmp_path)
    monkeypatch.setenv("STAND_IN_PLAN", str(made.plan))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "models"))  # never the real folder for models
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)  # it would win over the line above
    monkeypatch.setattr(installed, "being_maintained", lambda: False)
    before = list(sys.path)
    yield made
    sys.path[:] = before


def run(setup: FirstStart, model: str = "tiny", card: bool = True,
        megabytes: int | None = None) -> dict[str, object]:
    setup.begin(model, card, megabytes)
    deadline = time.monotonic() + 30
    while setup.running() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not setup.running()
    return setup.state()


def test_everything_is_fetched_after_a_yes_and_then_nothing_is_missing(bench: Bench) -> None:
    setup = bench.setup()
    first = setup.state()
    assert first["needed"] and first["reason"] == first_start.MISSING and setup.held
    assert (first["gpu"]["megabytes"], first["gpu"]["disk"]) == (553, 772)
    assert first["steps"] == [] and first["suggested"] == "large-v3"
    assert not (bench.folder / "parts").exists()  # looking changes nothing
    state = run(setup)
    assert state["problem"] is None
    assert [(step["id"], step["state"]) for step in state["steps"]] == [
        ("parts", "done"), ("gpu", "done"), ("model", "done"), ("check", "done")]
    assert state["result"]["device"] == "cuda" and state["result"]["card_problem"] is False
    assert not state["needed"] and state["parts"]["here"] and state["gpu"]["here"]
    parts = bench.folder / "parts"
    assert (parts / "parts" / "module.py").exists() and (parts / "gpu" / "module.py").exists()
    assert sorted(entry.name for entry in bench.folder.iterdir()) == ["parts", "program"]  # no cache, nothing half done
    record = json.loads((parts / first_start.RECORD_FILE).read_text())
    assert record["set_up"] and record["model"] == "tiny" and record["device"] == "cuda"
    assert record["chosen"] == setup.chosen() == {"model": "tiny", "transcription": True}
    assert list(bench.root.iterdir()) == []  # the folder with recordings was not touched by this
    again = bench.setup()  # the next start of the program
    assert not again.held and again.reason() is None
    assert str(parts) in sys.path


def test_every_file_is_checked_and_only_the_own_tools_run(bench: Bench) -> None:
    run(bench.setup())
    install, gpu = bench.calls()[:2]
    assert "--no-deps" not in install
    assert "--no-deps" in gpu and "--require-hashes" in gpu
    assert install[:2] == ["pip", "install"]
    for wanted in ("--require-hashes", "--only-binary", ":all:", "--target"):
        assert wanted in install
    assert install[install.index("--python") + 1] == sys.executable
    assert install[install.index("--target") + 1].endswith("parts.part")  # never into the place in use


def test_without_a_graphics_card_nothing_of_nvidia_is_fetched(bench: Bench) -> None:
    state = run(bench.setup(card=None), card=True)  # ticked or not: there is none
    assert [step["id"] for step in state["steps"]] == ["parts", "model", "check"]
    assert state["result"]["device"] == "cpu" and state["result"]["card_problem"] is False
    assert not any("gpu" in " ".join(call) for call in bench.calls() if call[:1] == ["pip"])
    assert "--no-graphics-card" in bench.calls()[-1]
    assert not state["gpu"]["here"] and not state["needed"]


def test_a_card_that_cannot_be_used_is_said_and_the_processor_takes_over(bench: Bench) -> None:
    bench.say({"card": "broken"})
    state = run(bench.setup())
    assert state["problem"] is None and state["result"]["device"] == "cpu"
    assert state["result"]["card_problem"] is True  # said in fixed words; the card's own stay in a file
    assert "CUDA" in (bench.folder / "cache" / first_start.PROBLEM_FILE).read_text()


def test_without_internet_it_says_so_and_goes_on_the_next_time(bench: Bench) -> None:
    bench.say({"parts": "error sending request for url (https://pypi.org/simple/x/)"})
    setup = bench.setup()
    state = run(setup)
    problem = state["problem"]
    assert "recordings and settings were not touched" in problem["kept"]
    assert problem["what"] == "The download did not get through."
    assert problem["do"].startswith("Check whether this computer is online and whether something blocks pypi.org")
    assert problem["action"] == "retry"
    assert state["steps"][0]["state"] == "failed" and state["needed"]
    assert state["steps"][0]["text"] == "Not finished."  # no longer "Downloading ..."
    assert not (bench.folder / "parts").exists()
    bench.say({})
    assert run(setup)["problem"] is None and not setup.state()["needed"]


def test_a_file_with_another_checksum_is_not_used(bench: Bench) -> None:
    bench.say({"parts": "error: Hash mismatch for parts==1"})
    problem = run(bench.setup())["problem"]
    assert "checksum is different" in problem["what"] and "nothing was installed" in problem["kept"]
    assert first_start.ISSUES in problem["do"]
    assert not (bench.folder / "parts").exists()


def test_a_model_that_does_not_arrive_leaves_the_parts_and_asks_again(bench: Bench) -> None:
    bench.say({"model": "ConnectionError: could not resolve huggingface.co"})
    setup = bench.setup()
    state = run(setup)
    assert "something blocks huggingface.co" in state["problem"]["do"]
    assert [step["state"] for step in state["steps"]] == ["done", "done", "done", "failed"]
    assert state["reason"] == first_start.UNFINISHED and state["parts"]["here"]
    bench.say({})
    state = run(setup)
    assert state["problem"] is None and not state["needed"]
    installs = [call for call in bench.calls() if call[:1] == ["pip"]]
    assert len(installs) == 2  # the parts were not fetched a second time


def test_parts_that_do_not_load_are_not_put_in_place(bench: Bench) -> None:
    bench.say({"imports": "fail"})
    state = run(bench.setup())
    assert "Speech and recording parts" in state["problem"]["what"]
    assert not (bench.folder / "parts").exists()


def test_parts_of_an_older_version_are_replaced_whole(bench: Bench) -> None:
    parts = bench.folder / "parts"
    (parts / "older").mkdir(parents=True)
    (parts / first_start.RECORD_FILE).write_text(json.dumps(
        {"version": 1, "requirements_sha256": "other", "set_up": "2026-01-01T00:00:00"}))
    setup = bench.setup()
    assert setup.reason() == first_start.OUTDATED and setup.held
    assert str(parts) not in sys.path  # nothing of the older parts is loaded meanwhile
    bench.say({"parts": "error sending request"})
    run(setup)
    assert (parts / "older").exists()  # a failed try leaves the older ones whole
    bench.say({})
    assert run(setup)["problem"] is None
    assert not (parts / "older").exists() and (parts / "parts" / "module.py").exists()
    assert sorted(entry.name for entry in bench.folder.iterdir()) == ["parts", "program"]


def test_stopping_ends_the_download_and_says_what_stays(bench: Bench) -> None:
    bench.say({"parts": "slow"})
    setup = bench.setup()
    setup.begin("tiny", True)
    deadline = time.monotonic() + 10
    while not bench.calls() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert setup.stop() is True
    assert not setup.running()
    problem = setup.state()["problem"]
    assert problem["what"] == "The setup was stopped." and "used again" in problem["do"]


def test_a_stop_that_comes_at_the_very_end_still_stops(bench: Bench) -> None:
    setup = bench.setup(card=None)
    assert run(setup, card=False)["problem"] is None
    record = (bench.folder / "parts" / first_start.RECORD_FILE).read_text()
    setup._stopping = True  # as stop() sets it, after the last tool has ended
    with pytest.raises(first_start._Stopped):
        setup._finish(first_start.Choice("small", False), {"device": "cpu", "downloaded": True})
    assert (bench.folder / "parts" / first_start.RECORD_FILE).read_text() == record


CARD_FILE = "nvidia/bin/card.dll"
CARD_RECORD = "card_math-1.2.dist-info/RECORD"


def package(parts: Path, record: str, *files: str) -> None:
    rows = []
    for file in files:
        (parts / file).parent.mkdir(parents=True, exist_ok=True)
        data = file.encode()
        (parts / file).write_bytes(data)
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        rows.append(f"{file},sha256={digest},{len(data)}")
    (parts / record).parent.mkdir()
    (parts / record).write_text("\n".join([*rows, f"{record},,", ""]))


@pytest.fixture
def update(bench: Bench) -> FirstStart:
    install_model("tiny")
    wanted = bench.folder / installed.PROGRAM_FOLDER / first_start.GPU_REQUIREMENTS
    wanted.write_text("card-math==1.2 \\\n    --hash=sha256:aa\ncard-tools==2 --hash=sha256:bb\n")
    parts = bench.folder / "parts"
    package(parts, CARD_RECORD, CARD_FILE)
    package(parts, "card_tools-2.dist-info/RECORD", "nvidia/tool.dll")
    (parts / "nvidia/extra").touch()
    (parts / first_start.RECORD_FILE).write_text(json.dumps({
        "version": 1, "requirements_sha256": "other", "set_up": "2026-01-01T00:00:00",
        "gpu_requirements_sha256": first_start.sha256_of(wanted)}))
    return bench.setup()


def installs(bench: Bench) -> list[str]:
    return [Path(call[call.index("-r") + 1]).name for call in bench.calls() if call[:1] == ["pip"]]


def test_an_old_list_keeps_only_the_current_cublas(bench: Bench) -> None:
    from local_call_assistant.desktop.updates import parts_size

    install_model("tiny")
    program = bench.folder / installed.PROGRAM_FOLDER
    wanted = program / first_start.GPU_REQUIREMENTS
    wanted.write_bytes((REPOSITORY / "launcher/windows" / first_start.GPU_REQUIREMENTS).read_bytes())
    parts = bench.folder / "parts"
    cublas = "nvidia_cublas_cu12-12.9.2.10.dist-info/RECORD"
    nvrtc = "nvidia_cuda_nvrtc_cu12-12.9.86.dist-info/RECORD"
    library = "nvidia/cublas/bin/cublasLt64_12.dll"
    package(parts, cublas, "nvidia/cublas/bin/cublas64_12.dll", library)
    package(parts, nvrtc, "nvidia/cuda_nvrtc/bin/nvrtc64_120_0.dll")
    old = {"version": 1, "requirements_sha256": first_start.sha256_of(program / first_start.REQUIREMENTS),
           "gpu_requirements_sha256": "a" * 64, "set_up": True}
    (parts / first_start.RECORD_FILE).write_text(json.dumps(old))
    setup = bench.setup()
    current = first_start.sha256_of(wanted)
    offer = dict(old, gpu_requirements_sha256=current, parts_megabytes=92, gpu_megabytes=553)
    assert parts_size(old, offer, setup) == 92
    assert parts_size(old, dict(offer, gpu_requirements_sha256="b" * 64), setup) == 645
    manifest = parts / cublas
    complete = manifest.read_text()
    manifest.write_text(complete.split("\n", 1)[1])
    assert setup.state()["plans"]["tiny"]["card"]["megabytes"] == 645
    manifest.write_text(complete)
    assert setup.state()["plans"]["tiny"]["card"]["gpu"] is False
    assert run(setup, megabytes=92)["problem"] is None
    assert installs(bench) == [first_start.REQUIREMENTS]
    assert (parts / library).read_text() == library
    assert not (parts / "nvidia/cuda_nvrtc").exists()
    assert not (parts / nvrtc).exists()
    assert setup.record()["gpu_requirements_sha256"] == current and setup.reason() is None


def test_the_summary_counts_exactly_what_the_run_fetches(bench: Bench, update: FirstStart) -> None:
    state = update.state()
    assert state["reason"] == first_start.OUTDATED and state["gpu"]["here"]
    shown = state["plans"]["tiny"]["card"]
    assert shown == {"parts": True, "gpu": False, "model": False, "megabytes": 92,
                     "disk": 330, "program_disk": 330}
    assert update.plan(first_start.Choice("tiny", True)).megabytes == 92
    assert state["plans"]["tiny"]["no_card"]["megabytes"] == 92
    parts = update.parts
    before = (parts / CARD_FILE).stat()
    gpu = update.record()["gpu_requirements_sha256"]
    state = run(update, megabytes=shown["megabytes"])
    assert state["problem"] is None and state["steps"][1]["text"] == "Kept from before"
    assert installs(bench) == [first_start.REQUIREMENTS]
    assert [call[0] for call in bench.calls()] == ["pip", "-c", "-m"]
    assert os.path.samestat(before, (parts / CARD_FILE).stat())
    assert (parts / CARD_RECORD).is_file() and (parts / "nvidia/tool.dll").is_file()
    assert not (parts / "nvidia/extra").exists()
    assert update.record()["gpu_requirements_sha256"] == gpu
    assert state["plans"]["tiny"]["card"]["megabytes"] == 0


@pytest.mark.parametrize("failure", ["stop", "imports"])
def test_until_the_swap_the_old_parts_stay_whole(
        bench: Bench, update: FirstStart, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    before = update.record()
    link = os.link

    def stop_after_link(source: Path, target: Path) -> None:
        link(source, target)
        update.stop()

    if failure == "stop":
        monkeypatch.setattr(os, "link", stop_after_link)
    else:
        bench.say({"imports": "fail"})
    state = run(update)
    expected = "stopped" if failure == "stop" else "Speech and recording parts"
    assert expected in state["problem"]["what"]
    assert installs(bench) == ([] if failure == "stop" else [first_start.REQUIREMENTS])
    assert update.record() == before and (update.parts / CARD_FILE).read_text() == CARD_FILE
    assert (update.parts / "nvidia/extra").exists()


def test_after_a_crash_between_renames_the_old_parts_are_put_back(bench: Bench, update: FirstStart) -> None:
    before = update.record()
    update.parts.rename(bench.folder / "parts.old")
    (bench.folder / "parts.part").mkdir()
    restart = bench.setup()
    assert restart.record() == before and (restart.parts / CARD_FILE).read_text() == CARD_FILE
    assert restart.state()["plans"]["tiny"]["card"]["megabytes"] == 92


def test_damage_asks_again_before_any_download(bench: Bench, update: FirstStart) -> None:
    (update.parts / CARD_FILE).write_bytes(b"x" * len(CARD_FILE))
    assert update.state()["plans"]["tiny"]["card"]["megabytes"] == 92
    state = run(update)
    assert state["problem"]["what"] == first_start.more_than_shown().what
    assert state["problem"]["action"] == first_start.NONE and not bench.calls()
    assert state["plans"]["tiny"]["card"]["megabytes"] == 645
    with pytest.raises(first_start.SetupError):
        update.again(state["run"])
    with pytest.raises(first_start.SetupError):
        update.begin("tiny", True, megabytes=92)
    assert not bench.calls()
    assert run(update, megabytes=645)["problem"] is None
    assert installs(bench) == [first_start.REQUIREMENTS, first_start.GPU_REQUIREMENTS]
    assert update.state()["gpu"]["here"]


@pytest.mark.parametrize("change", ["missing", "size", "version", "list"])
def test_card_parts_that_cannot_be_kept_count_from_the_start(
        bench: Bench, update: FirstStart, change: str) -> None:
    assert update.state()["gpu"]["here"]
    if change == "missing":
        (update.parts / "nvidia/tool.dll").unlink()
    elif change == "size":
        (update.parts / CARD_FILE).write_bytes(b"short")
    elif change == "version":
        wrong = (update.parts / CARD_RECORD).parent.rename(update.parts / "card_math-1.20.dist-info")
        record = wrong / "RECORD"
        record.write_text(record.read_text().replace("1.2", "1.20"))
    else:
        wanted = bench.folder / installed.PROGRAM_FOLDER / first_start.GPU_REQUIREMENTS
        wanted.write_text(wanted.read_text() + "another==1 --hash=sha256:cc\n")
    assert update.state()["plans"]["tiny"]["card"]["megabytes"] == 645
    assert run(update)["problem"] is None
    assert installs(bench) == [first_start.REQUIREMENTS, first_start.GPU_REQUIREMENTS]


def test_without_the_card_the_update_leaves_its_files_out(bench: Bench, update: FirstStart) -> None:
    assert run(update, card=False)["problem"] is None
    assert installs(bench) == [first_start.REQUIREMENTS]
    assert not (update.parts / "nvidia").exists() and "gpu_requirements_sha256" not in update.record()


@pytest.mark.parametrize("path", ["absolute", "C:card.dll", "nvidia/../nvidia/bin/card.dll", "link"])
def test_a_record_cannot_take_a_path_by_another_way(update: FirstStart, path: str) -> None:
    record = update.parts / CARD_RECORD
    assert update.state()["gpu"]["here"]
    if path == "absolute":
        path = str(update.parts / CARD_FILE)
    elif path == "link":
        try:
            (update.parts / "link").symlink_to(update.parts / "nvidia", target_is_directory=True)
        except OSError:
            pytest.skip("this computer cannot make a link")
        path = "link/bin/card.dll"
    record.write_text(record.read_text().replace(CARD_FILE, path))
    assert update.state()["plans"]["tiny"]["card"]["megabytes"] == 645


def test_a_clash_asks_again_and_overwrites_nothing(bench: Bench, update: FirstStart) -> None:
    record = update.parts / CARD_RECORD
    other = "parts/module.py"
    (update.parts / other).parent.mkdir()
    (update.parts / CARD_FILE).rename(update.parts / other)
    record.write_text(record.read_text().replace(CARD_FILE, other))
    state = run(update)
    assert state["problem"]["what"] == first_start.more_than_shown().what
    assert installs(bench) == [first_start.REQUIREMENTS]
    assert state["plans"]["tiny"]["card"]["megabytes"] == 645
    assert (update.parts / other).read_text() == CARD_FILE
    assert (bench.folder / "parts.part" / other).read_text() == "made by the stand-in"


def test_the_file_is_checked_at_its_new_place(
        bench: Bench, update: FirstStart, monkeypatch: pytest.MonkeyPatch) -> None:
    def bad_copy(source: Path, target: Path) -> None:
        target.write_bytes(b"x" * source.stat().st_size)

    monkeypatch.setattr(os, "link", bad_copy)
    state = run(update)
    assert state["problem"]["what"] == first_start.more_than_shown().what
    assert not bench.calls() and (update.parts / CARD_FILE).read_text() == CARD_FILE


@pytest.mark.parametrize("room", [True, False])
def test_where_linking_fails_a_copy_needs_room(
        bench: Bench, update: FirstStart, monkeypatch: pytest.MonkeyPatch, room: bool) -> None:
    def no_link(source: Path, target: Path) -> None:
        raise OSError

    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(first_start, "_free_megabytes", lambda folder: 2000 if room else 330)
    before = (update.parts / CARD_FILE).stat()
    state = run(update)
    if room:
        assert state["problem"] is None and installs(bench) == [first_start.REQUIREMENTS]
        assert not os.path.samestat(before, (update.parts / CARD_FILE).stat())
    else:
        assert "not enough room" in state["problem"]["what"] and state["problem"]["action"] == "retry"
        assert not bench.calls() and state["reason"] == first_start.OUTDATED
    assert (update.parts / CARD_FILE).read_text() == CARD_FILE


def test_trying_again_takes_the_choice_that_was_confirmed(bench: Bench) -> None:
    setup = bench.setup()
    with pytest.raises(first_start.SetupError):
        setup.again(0)  # nothing was confirmed yet
    bench.say({"parts": "error sending request"})
    failed = run(setup, "tiny", card=False)
    assert failed["problem"]["action"] == "retry" and failed["run"] == 1
    assert failed["choice"] == {"model": "tiny", "graphics_card": False}
    bench.say({})
    assert setup.again(failed["run"]) == 2
    while setup.running():
        time.sleep(0.05)
    state = setup.state()
    assert state["problem"] is None and state["result"]["model"] == "tiny"
    assert [step["id"] for step in state["steps"]] == ["parts", "model", "check"]
    assert "--no-graphics-card" in bench.calls()[-1]
    with pytest.raises(first_start.SetupError) as refused:
        setup.again(state["run"])  # it worked, so there is nothing to try again
    assert refused.value.problem.what == "There is nothing to try again."


def test_an_old_window_can_neither_retry_nor_stop_a_newer_run(bench: Bench) -> None:
    bench.say({"parts": "error sending request"})
    setup = bench.setup()
    first = run(setup, "tiny", card=False)["run"]  # window A, and it fails
    second = run(setup, "small", card=True)["run"]  # window B confirms something else; it fails too
    assert second == first + 1
    bench.say({"parts": "slow"})
    calls = len(bench.calls())
    for stale in (lambda: setup.again(first), lambda: setup.stop(first)):
        with pytest.raises(first_start.SetupError) as refused:
            stale()
        assert "started again since this window showed it" in refused.value.problem.what
    assert not setup.running() and len(bench.calls()) == calls  # nothing was started for window A
    third = setup.again(second)  # window B may: it gets its own choice
    deadline = time.monotonic() + 10
    while len(bench.calls()) == calls and time.monotonic() < deadline:
        time.sleep(0.05)
    assert setup.state()["choice"] == {"model": "small", "graphics_card": True}
    with pytest.raises(first_start.SetupError):
        setup.stop(second)  # the run that window showed is over; this one is another
    assert setup.running()
    assert setup.stop(third) is True and not setup.running()


def test_a_retry_never_downloads_more_than_the_yes_allowed(
        bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    here = {"tiny": True}
    monkeypatch.setattr(first_start.settings, "model_is_here", lambda name: here.get(name, False))
    bench.say({"parts": "error sending request"})
    setup = bench.setup(card=None)
    assert setup.state()["plans"]["tiny"]["no_card"]["megabytes"] == 92  # the model is here
    setup.begin("tiny", False, megabytes=92)
    while setup.running():
        time.sleep(0.05)
    failed = setup.state()
    assert failed["problem"]["action"] == "retry"
    here["tiny"] = False  # the folder with the model was cleared meanwhile
    bench.say({})
    calls = len(bench.calls())
    with pytest.raises(first_start.SetupError) as refused:
        setup.again(failed["run"])
    assert "changed since this page showed it" in refused.value.problem.what
    assert not setup.running() and len(bench.calls()) == calls


def test_a_model_that_was_to_be_here_is_not_downloaded_behind_the_yes(
        bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(first_start.settings, "model_is_here", lambda name: True)
    bench.say({"model_here": "no"})  # gone between the summary and the model step
    setup = bench.setup(card=None)
    setup.begin("tiny", False, megabytes=92)
    while setup.running():
        time.sleep(0.05)
    state = setup.state()
    assert "--no-download" in bench.calls()[-1]
    assert "changed since this page showed it" in state["problem"]["what"]
    assert state["problem"]["action"] == first_start.NONE and state["needed"] and state["result"] is None


def test_a_tool_that_says_yes_but_ends_badly_is_not_believed(bench: Bench) -> None:
    bench.say({"ending": "bad"})
    setup = bench.setup(card=None)
    state = run(setup, "tiny", card=False)
    assert state["problem"] is not None and state["result"] is None and state["needed"]
    record = json.loads((bench.folder / "parts" / first_start.RECORD_FILE).read_text())
    assert "set_up" not in record


def test_a_model_that_is_downloaded_is_asked_for_without_that_switch(bench: Bench) -> None:
    run(bench.setup(card=None), "tiny", card=False)
    assert "--no-download" not in bench.calls()[-1]  # the summary counted its 75 MB


@pytest.mark.parametrize("plan", [
    {"model": "ConnectionError: could not resolve huggingface.co"},
    {"gpu": "error sending request"}, {"gpu": "slow"}])
def test_a_later_try_that_fails_or_is_stopped_takes_nothing_away(
        bench: Bench, plan: dict[str, str]) -> None:
    first = bench.setup()
    assert run(first, "tiny", card=False)["problem"] is None
    working = bench.setup()  # the next start of the program
    assert not working.held and working.reason() is None
    bench.say(plan)
    working.begin("tiny", True)  # from Settings: this time with the graphics card
    if plan.get("gpu") == "slow":
        deadline = time.monotonic() + 10
        while len(bench.calls()) < 4 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert working.stop() is True
    while working.running():
        time.sleep(0.05)
    assert working.state()["problem"] is not None
    later = bench.setup()
    assert not later.held and later.reason() is None  # what worked before still counts
    record = json.loads((bench.folder / "parts" / first_start.RECORD_FILE).read_text())
    assert record["set_up"] and record["model"] == "tiny" and record["device"] == "cpu"
    assert later.state()["gpu"]["here"] == ("model" in plan)  # only parts that arrived whole count


def test_what_cannot_be_started_is_refused_in_plain_words(
        bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    setup = bench.setup()
    with pytest.raises(first_start.SetupError) as refused:
        setup.begin("../../elsewhere", True)
    assert refused.value.problem.kept == "Nothing was changed."
    monkeypatch.setattr(installed, "being_maintained", lambda: True)
    with pytest.raises(first_start.SetupError) as refused:
        setup.begin("tiny", True)
    assert "installer" in refused.value.problem.what and not bench.calls()


def test_too_little_room_is_said_before_anything_is_fetched(
        bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(first_start, "_free_megabytes", lambda folder: 100)
    problem = run(bench.setup())["problem"]
    assert "not enough room" in problem["what"] and "1102 MB" in problem["what"]
    assert not bench.calls()


PRIVATE = ("hunter2", "proxy.example", "Alex Example", "alex@example.org", "D:\\Work")
REPORT_LINES = ("Step: ", "Kind: ", "Tool: ", "Error: ", "Python ", "What the tool itself said ")


def only_fixed_words(detail: str) -> bool:
    return bool(detail) and all(line.startswith(REPORT_LINES) for line in detail.splitlines())


@pytest.mark.parametrize("plan", [
    {"parts": "error: no way through https://user:hunter2@proxy.example:8080/simple/ "
              "for D:\\Work\\Alex Example\\thing of alex@example.org"},
    {"parts": "something nobody expected in D:\\Work\\Alex Example by alex@example.org, "
              "hunter2, proxy.example"},
    {"imports": "fail"},
    {"model": "OSError: D:\\Work\\Alex Example\\cache of alex@example.org at "
              "https://user:hunter2@proxy.example:8080"},
])
def test_the_details_for_a_report_are_fixed_words_only(bench: Bench, plan: dict[str, str]) -> None:
    bench.say(plan)
    problem = run(bench.setup())["problem"]
    assert problem["what"] and problem["kept"] and problem["do"]
    assert only_fixed_words(problem["detail"]), problem["detail"]
    for part in ("what", "kept", "do", "detail"):
        assert not any(word in problem[part] for word in PRIVATE), problem[part]
    assert str(bench.folder) not in problem["detail"] and str(Path.home()) not in problem["detail"]


def test_what_a_tool_said_stays_in_a_file_on_this_computer(bench: Bench) -> None:
    home = str(Path.home())
    bench.say({"parts": f"error: could not write {home}\\AppData\\x and C:\\Users\\somebody\\y "
                        "through https://user:hunter2@proxy.example:8080/simple/"})
    problem = run(bench.setup())["problem"]
    assert first_start.PROBLEM_FILE in problem["detail"] and "read it before you share it" in problem["detail"]
    kept = (bench.folder / "cache" / first_start.PROBLEM_FILE).read_text()
    assert "could not write" in kept and "proxy.example" in kept  # useful for the person's own eyes
    assert home not in kept and "somebody" not in kept and "hunter2" not in kept


def test_a_report_takes_only_words_it_knows() -> None:
    made = first_start.report("made up; rm -rf", "no such step", tool="D:\\Work\\tool.exe", code=3,
                              error="Alex Example <alex@example.org>")
    assert only_fixed_words(made) and "unknown" in made and "Kind: other" in made
    assert not any(word in made for word in (*PRIVATE, "rm -rf", "tool.exe"))
    # A name that only looks like an error's is a word from outside, too.
    assert "ExampleName" not in first_start.report(first_start.OFFLINE, first_start.PARTS, error="ExampleName")
    assert first_start.report(first_start.OFFLINE, first_start.PARTS, "uv", 2, "OSError").splitlines()[:4] == [
        "Step: Speech and recording parts", "Kind: offline", "Tool: uv, exit code 2", "Error: OSError"]


def test_the_sizes_are_the_ones_the_launcher_shows() -> None:
    parts = (REPOSITORY / "launcher" / "windows" / "Parts.psd1").read_text(encoding="ascii")

    def numbers(name: str) -> tuple[int, int]:
        block = re.search(rf"{name} = @\{{(.*?)\}}", parts, re.DOTALL).group(1)
        return (int(re.search(r"\bMegabytes\s*=\s*(\d+)", block).group(1)),
                int(re.search(r"DiskMegabytes\s*=\s*(\d+)", block).group(1)))

    assert numbers("Packages") == (first_start.PARTS_MEGABYTES, first_start.PARTS_DISK_MEGABYTES)
    assert numbers("Gpu") == (first_start.GPU_MEGABYTES, first_start.GPU_DISK_MEGABYTES)
    assert first_start.suggested_model(None) == "small"
    assert first_start.suggested_model({"megabytes": 6000}) == "medium"


def test_setup_preselects_only_a_complete_explicit_model(bench: Bench) -> None:
    setup = bench.setup()
    file = bench.root / "config.toml"
    install_model("small", settings.KNOWN["small"].weight_bytes)
    assert setup.state()["initial_model"] == "large-v3"
    for text in ("[transcription]", '[transcription]\nmodel = "unknown"', "[broken",
                 '[transcription]\nmodel = "tiny"', 'max_attempts = 0\n[transcription]\nmodel = "small"'):
        file.write_text(text)
        assert setup.state()["initial_model"] == "large-v3"
    for name in ("tiny", "tiny.en"):
        text = f'[transcription]\nmodel = "{name}"'
        file.write_text(text)
        folder = install_model(name)
        state = setup.state()
        assert state["initial_model"] == name and state["suggested"] == "large-v3"
        assert file.read_text() == text
        (folder / "tokenizer.json").unlink()
        assert setup.state()["initial_model"] == "large-v3"


def test_the_model_choice_only_names_times_that_were_measured(bench: Bench) -> None:
    state = bench.setup().state()
    assert state["measured"] == {"call_seconds": settings.MEASURED_CALL_SECONDS,
                                 "on": settings.MEASURED_ON}
    shown = {one["name"]: (one["card_seconds"], one["processor_seconds"]) for one in state["models"]}
    assert shown == {m.name: (m.card_seconds, m.processor_seconds) for m in settings.MODELS}
    # Every model is measured both ways by now. One that is added later without a time
    # gets "not measured" on the page, which never works a number out.
    assert all(card and processor for card, processor in shown.values())
    page = (REPOSITORY / "src" / "local_call_assistant" / "web" / "static" / "setup.js").read_text(
        encoding="utf-8")
    assert "not measured with a graphics card yet" in page and "not measured without one yet" in page
    assert "The times were measured on " in page and "one invented call" in page


def test_settings_start_from_what_the_setup_chose(bench: Bench) -> None:
    setup = bench.setup()
    assert setup.chosen() == {}  # before any setup, the program's defaults count
    # A settings file from before is left alone, so the setup switched nothing on there.
    bench.say({"settings": "kept"})
    assert run(setup, "small")["problem"] is None
    assert setup.chosen() == {"model": "small"}
    # The next setup replaces what the one before chose.
    bench.say({})
    assert run(setup, "tiny")["problem"] is None
    assert setup.chosen() == {"model": "tiny", "transcription": True}
    # What a later version no longer knows, or what is no yes or no, is not passed on.
    file = bench.folder / "parts" / first_start.RECORD_FILE
    record = json.loads(file.read_text())
    for chosen, known in (({"model": "enormous", "transcription": "yes", "summaries": True}, {}),
                          ({"model": "tiny", "summaries": True}, {"model": "tiny"}), ("tiny", {}),
                          ({"model": []}, {}), ({"model": {}, "transcription": False}, {"transcription": False})):
        file.write_text(json.dumps({**record, "chosen": chosen}))
        assert setup.chosen() == known


def test_an_extra_needs_no_download_and_cannot_be_chosen_after_it_disappears(bench):
    folder = install_model("tiny.en")
    setup = bench.setup(card=None)
    state = setup.state()
    assert state["suggested"] == "small"
    assert state["models"][0]["name"] == "tiny.en"
    plan = state["plans"]["tiny.en"]["no_card"]
    assert plan == {"parts": True, "gpu": False, "model": False, "megabytes": 92,
                    "disk": 330, "program_disk": 330}
    assert run(setup, "tiny.en")["result"]["model"] == "tiny.en"
    assert "--no-download" in bench.calls()[-1]
    assert setup.chosen()["model"] == "tiny.en"
    assert setup.state()["plans"]["tiny.en"]["no_card"]["megabytes"] == 0
    (folder / "config.json").unlink()
    assert "tiny.en" not in setup.state()["plans"]
    with pytest.raises(first_start.SetupError):
        setup.begin("tiny.en", False, 0)
