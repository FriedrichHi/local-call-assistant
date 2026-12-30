"""The first start of the installed program: what is missing, and getting it after a yes.

The installer brings the program, its own Python and uv, and no speech parts. They are
downloaded here, after the page asked: files with fixed versions and checksums from
pypi.org into the folder "parts" next to the program, and the speech model from
huggingface.co. Everything this module runs is the program's own Python or uv, with the
arguments as a list, never a shell.

Until that is done the program holds back: nothing of an older or half-made "parts"
folder is loaded, and no recording is sent to be transcribed. The folder with recordings
is not touched, except for a settings file when there is none yet (desktop/prepare.py).
"""

from __future__ import annotations

import builtins
import csv
import errno
import hashlib
import importlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from local_call_assistant import settings
from local_call_assistant.config import Config, _from_dict, config_path, load_config
from local_call_assistant.desktop import gpu_parts, installed
from local_call_assistant.desktop.prepare import NOT_HERE
from local_call_assistant.storage.atomic import atomic_write_text

PARTS_FOLDER, CACHE_FOLDER = "parts", "cache"
PART, OLD = ".part", ".old"
RECORD_FILE, RECORD_VERSION = "installed.json", 1
# What a tool said when it failed, for the person's own eyes: it stays on this computer.
PROBLEM_FILE = "setup-problem.txt"
REQUIREMENTS, GPU_REQUIREMENTS = "requirements.txt", "requirements-gpu.txt"
# Megabytes to download and on the disk, as launcher/windows/Parts.psd1 has them
# (tests/test_first_start.py checks that they agree).
PARTS_MEGABYTES, PARTS_DISK_MEGABYTES = 92, 330
GPU_MEGABYTES, GPU_DISK_MEGABYTES = 553, 772
PARTS_FROM, MODEL_FROM = "pypi.org", "huggingface.co/Systran"
PARTS_LICENSE = "MIT, BSD and Apache-2.0; FFmpeg inside PyAV: LGPL and GPL"
GPU_LICENSE = "NVIDIA, not open source"
MODEL_LICENSE = "MIT"
ISSUES = "https://github.com/FriedrichHi/local-call-assistant/issues"

PARTS, GPU, MODEL, CHECK = "parts", "gpu", "model", "check"
STEP_NAMES = {PARTS: "Speech and recording parts", GPU: "Graphics card parts",
              MODEL: "Speech model", CHECK: "Try it out"}
WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"
MISSING, OUTDATED, UNFINISHED = "missing", "outdated", "unfinished"
OFFLINE, DISK, CHANGED, IN_USE, OTHER = "offline", "disk", "changed", "in use", "other"
RETRY, NONE = "retry", ""
# Memory of a graphics card, in megabytes, from which a larger model is suggested.
LARGE_FROM, MEDIUM_FROM = 7000, 4500
CARD_SECONDS = 10.0
POLL_SECONDS = 0.3
DETAIL_LINES, DETAIL_CHARS = 8, 1500
TRIED_MODULES = "faster_whisper, av, numpy, onnxruntime, pypdf"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORDS = (
    (DISK, re.compile(r"no space left|not enough space|os error 112|disk is full", re.I)),
    (CHANGED, re.compile(r"hash mismatch|hashes do not match|do not match the expected", re.I)),
    (OFFLINE, re.compile(r"error sending request|dns error|failed to lookup|connect|timed out|"
                         r"timeout|tunnel|proxy|network|unreachable|no such host|could not resolve",
                         re.I)),
)
KEPT = "What was already downloaded is kept. Your recordings and settings were not touched."
AGAIN = "What is already complete is used again where that is possible."
# What the page says in place of the recording controls until the setup is done.
NOT_SET_UP = ("Recording is not set up yet. Open the setup: it shows what it would download "
              "and asks first.")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Problem:
    """What went wrong, in the shape every page of these programs shows it."""
    what: str
    kept: str
    do: str
    action: str = RETRY  # the button the page offers
    detail: str = ""     # for a bug report: no name, no address, no private folder


class SetupError(Exception):
    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.what)
        self.problem = problem


class _Stopped(Exception):
    pass


@dataclass
class Step:
    id: str
    name: str
    state: str = WAITING
    text: str = ""
    percent: int | None = None


@dataclass(frozen=True)
class Choice:
    model: str
    graphics_card: bool


@dataclass(frozen=True)
class Plan:
    """What one choice downloads. The page shows these numbers, and the run does this."""
    parts: bool
    gpu: bool
    model: bool
    megabytes: int       # to download
    disk: int            # room it takes in all
    program_disk: int    # of that, next to the program


# ----- what is on this computer --------------------------------------------------------

def graphics_card() -> dict[str, Any] | None:
    """An NVIDIA card with its memory, or None. LCA_SETUP_NO_GPU is for tests."""
    if os.environ.get("LCA_SETUP_NO_GPU") or os.name != "nt":
        return None
    # Only the copy the driver puts into Windows itself, never one found by name.
    tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
    try:
        done = subprocess.run(
            [str(tool), "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=CARD_SECONDS, stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.match(r"^(.+),\s*(\d+)\s*$", (done.stdout.splitlines() or [""])[0])
    if done.returncode != 0 or not found:
        return None
    return {"name": found.group(1).strip(), "megabytes": int(found.group(2))}


def suggested_model(card: dict[str, Any] | None) -> str:
    if card is None:
        return "small"
    if card["megabytes"] >= LARGE_FROM:
        return "large-v3"
    return "medium" if card["megabytes"] >= MEDIUM_FROM else "small"


def kind_of(lines: Sequence[str]) -> str:
    """Why a tool failed, as far as its own words say."""
    text = "\n".join(lines)
    return next((kind for kind, words in WORDS if words.search(text)), OTHER)


def scrub(text: str) -> str:
    """Take the user's folders and name out of what a tool said, as far as they are known.

    Only for the file that stays on this computer (PROBLEM_FILE). What the page offers
    for a report is made of fixed words alone: see report().
    """
    for folder, word in ((Path.home(), "[home]"),):
        text = re.sub(re.escape(str(folder)), lambda _: word, text, flags=re.I)
    text = re.sub(r"(?i)([a-z]:\\users\\)[^\\/\s\"']+", lambda m: m.group(1) + "[you]", text)
    text = re.sub(r"(://)[^/\s:@]+:[^/\s@]+@", lambda m: m.group(1) + "[sign-in]@", text)
    return text[-DETAIL_CHARS:]


def report(kind: str, step: str, tool: str = "", code: int | None = None,
           error: str = "", more: bool = False) -> str:
    """The details the page offers for a bug report.

    Made of this program's own words and numbers only. Nothing a tool wrote is in it,
    because that can name a folder, an address or a proxy with its password.
    """
    lines = [f"Step: {STEP_NAMES.get(step, 'unknown')}",
             f"Kind: {kind if kind in (OFFLINE, DISK, CHANGED, IN_USE) else OTHER}"]
    if tool in ("uv", "python"):
        lines.append(f"Tool: {tool}" + (f", exit code {code}" if isinstance(code, int) else ""))
    if _is_error_name(error):
        lines.append(f"Error: {error}")
    lines.append(f"Python {platform.python_version()}, {platform.system()} {platform.version()}")
    if more:
        lines.append(f"What the tool itself said is in the file {PROBLEM_FILE}, in the folder "
                     f"\"{CACHE_FOLDER}\" next to the program. It can name folders of this "
                     "computer, so read it before you share it.")
    return "\n".join(lines)


def _is_error_name(name: str) -> bool:
    """Only the names of Python's own errors: anything else could be a word from outside."""
    known = getattr(builtins, name, None) if name.isidentifier() else None
    return isinstance(known, type) and issubclass(known, BaseException)


def more_than_shown(kept: str = "Nothing was downloaded or changed.") -> Problem:
    return Problem("What has to be downloaded has changed since this page showed it.", kept,
                   "Go back to the summary. It shows what is needed now.", action=NONE)


def another_run() -> Problem:
    return Problem("The setup was started again since this window showed it.",
                   "This window changed nothing.",
                   "The page now shows what is going on.", action=NONE)


def problem_for(kind: str, step: str, megabytes: int = 0, detail: str = "") -> Problem:
    source = MODEL_FROM.split("/")[0] if step in (MODEL, CHECK) else PARTS_FROM
    if kind == OFFLINE:
        return Problem("The download did not get through.", KEPT,
                       f"Check whether this computer is online and whether something blocks "
                       f"{source}, then try again. " + AGAIN, detail=detail)
    if kind == DISK:
        room = f" It needs about {megabytes} MB." if megabytes else ""
        return Problem("There is not enough room on the disk." + room, KEPT,
                       "Make room on the disk, then try again.", detail=detail)
    if kind == CHANGED:
        return Problem("A downloaded file is not the one this version was made for: its "
                       "checksum is different.",
                       "That file was not used, and nothing was installed from it. Your "
                       "recordings and settings were not touched.",
                       f"Try again once. If it happens again, do not go on, and report it: {ISSUES}",
                       detail=detail)
    if kind == IN_USE:
        return Problem("The speech parts that are on this computer are in use, so they "
                       "cannot be replaced.", KEPT,
                       "Close other windows of the program and anything that uses its "
                       "commands, then try again.", detail=detail)
    return Problem(f"Something unexpected stopped the setup at the step "
                   f"\"{STEP_NAMES.get(step, step)}\".", KEPT,
                   f"Try again. If it happens again, open the details and send that text to {ISSUES}",
                   detail=detail)


def sha256_of(file: Path) -> str | None:
    try:
        return hashlib.sha256(file.read_bytes()).hexdigest()
    except OSError:
        return None


# ----- the setup itself ------------------------------------------------------------------

class FirstStart:
    """What the installed program still needs, and the one run that gets it."""

    def __init__(self, folder: Path, runtime_root: Path, *, uv: Sequence[str] | None = None,
                 python: Sequence[str] | None = None,
                 find_card: Callable[[], dict[str, Any] | None] = graphics_card) -> None:
        self.folder, self.root = folder, runtime_root
        program = folder / installed.PROGRAM_FOLDER
        self.parts = folder / PARTS_FOLDER
        self._requirements = {PARTS: program / REQUIREMENTS, GPU: program / GPU_REQUIREMENTS}
        self._uv = list(uv) if uv else [str(program / "uv" / "uv.exe")]
        self._python = list(python) if python else [
            str(program / installed.PYTHON_FOLDER / "python.exe")]
        self._find_card = find_card
        self._card: dict[str, Any] | None = None
        self._card_known = False
        self._cannot_keep_gpu = False
        self._lock = threading.RLock()
        self._steps: list[Step] = []
        self._problem: Problem | None = None
        self._result: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._child: subprocess.Popen[str] | None = None
        self._stopping = False
        self._choice: Choice | None = None  # what was confirmed for the last run
        self._confirmed: Plan | None = None  # and what that yes allowed to download
        self._run_number = 0  # which run a window means when it says stop or again
        # A crash between the two renames in _swap_in leaves the whole old set here.
        old = self.parts.with_name(PARTS_FOLDER + OLD)
        if not self.parts.exists() and old.is_dir():
            try:
                gpu_parts.ordinary(old, folder=True)
                os.replace(old, self.parts)
            except (OSError, ValueError):
                logger.warning("the previous parts could not be put back")
        # Decided once, when the program starts: while this is set, nothing is loaded
        # from "parts" and no recording is sent to be transcribed.
        self.held = self.reason() is not None
        self._use_parts(not self.held)

    @classmethod
    def here(cls, config: Config) -> FirstStart | None:
        """For the program the Windows installer brought; None started any other way."""
        folder = installed.program_folder()
        return None if folder is None else cls(folder, config.runtime_root)

    # ----- what is there ---------------------------------------------------------------
    def record(self) -> dict[str, Any]:
        try:
            found = json.loads((self.parts / RECORD_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) and found.get("version") == RECORD_VERSION else {}

    def chosen(self) -> dict[str, Any]:
        """What the last setup chose, as where these settings start for this person.

        Settings says "Chosen in the setup" for them and offers the way back to them, not
        to the program's own default. Only for transcripts and the speech model: nothing
        that sends something out or lets somebody in is ever taken from here. A model
        this version no longer knows is left out, so the default counts again.
        """
        found = self.record().get("chosen")
        if not isinstance(found, dict):
            return {}
        known: dict[str, Any] = {}
        if isinstance(found.get("transcription"), bool):
            known["transcription"] = found["transcription"]
        model = found.get("model")
        if isinstance(model, str) and (
                model in settings.DOWNLOADABLE or model in settings.KNOWN and settings.model_is_here(model)):
            known["model"] = model
        return known

    def reason(self, record: dict[str, Any] | None = None) -> str | None:
        """Why a setup is needed, or None when everything is there."""
        record = self.record() if record is None else record
        if not record:
            return MISSING
        if record.get("requirements_sha256") != sha256_of(self._requirements[PARTS]):
            return OUTDATED
        if record.get("gpu_requirements_sha256") not in (None, sha256_of(self._requirements[GPU])):
            return OUTDATED
        return None if record.get("set_up") else UNFINISHED

    def card(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._card_known:
                self._card, self._card_known = self._find_card(), True
            return self._card

    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def _configured_model(self) -> str | None:
        # An omitted model gets a default from load_config. Only an explicit choice counts.
        try:
            with config_path(self.root).open("rb") as stream:
                data = tomllib.load(stream)
            if "model" in data.get("transcription", {}):
                return _from_dict(self.root, data).transcription.model
        except (OSError, ValueError, TypeError, AttributeError, OverflowError, RuntimeError):
            pass  # startup reports invalid settings
        return None

    def state(self) -> dict[str, Any]:
        card = self.card()
        models = settings.model_choices()
        suggested = suggested_model(card)
        available = [m.name for m, here in models if here]
        configured = self._configured_model() if available else None
        with self._lock:  # one moment: the record is written under this lock too (_finish)
            record = self.record()
            reason = self.reason(record)
            fresh = reason in (MISSING, OUTDATED)
            gpu_here = self.gpu_here(record, fresh)
            return {
                "run": self._run_number,
                "needed": reason is not None, "reason": reason,
                "held": self.held, "running": self.running(),
                "card": card, "suggested": suggested,
                "initial_model": configured if configured in available else suggested,
                "models": [{"name": m.name, "megabytes": m.megabytes, "about": m.about,
                            "here": here, "card_seconds": m.card_seconds,
                            "processor_seconds": m.processor_seconds} for m, here in models],
                "measured": {"call_seconds": settings.MEASURED_CALL_SECONDS,
                             "on": settings.MEASURED_ON},
                "parts": {"megabytes": PARTS_MEGABYTES, "disk": PARTS_DISK_MEGABYTES,
                          "from": PARTS_FROM, "license": PARTS_LICENSE, "here": not fresh},
                "gpu": {"megabytes": GPU_MEGABYTES, "disk": GPU_DISK_MEGABYTES,
                        "from": PARTS_FROM, "license": GPU_LICENSE, "here": gpu_here},
                # For every choice the page offers, what it would download: the summary
                # shows these numbers and sends them back with the yes (begin).
                "plans": {m.name: {
                    "card": asdict(self._plan(m, card is not None, fresh, gpu_here, here)),
                    "no_card": asdict(self._plan(m, False, fresh, gpu_here, here)),
                } for m, here in models},
                "choice": asdict(self._choice) if self._choice else None,
                "model_from": MODEL_FROM, "model_license": MODEL_LICENSE,
                "where": {"parts": str(self.parts), "models": str(settings.model_cache()),
                          "recordings": str(self.root),
                          "settings": str(config_path(self.root))},
                "free_megabytes": _free_megabytes(self.folder),
                "steps": [asdict(step) for step in self._steps],
                "problem": asdict(self._problem) if self._problem else None,
                "result": self._result,
            }

    def gpu_here(self, record: dict[str, Any], fresh: bool, *, offered: str | None = None) -> bool:
        wanted = sha256_of(self._requirements[GPU])
        previous = record.get("gpu_requirements_sha256")
        if not previous or not wanted or (offered and offered != wanted):
            return False
        if not fresh:
            return previous == wanted
        # Older lists also included nvrtc. Check just the pins we need now.
        if self._cannot_keep_gpu:
            return False
        try:
            gpu_parts.files(self.parts, self._requirements[GPU])
        except (OSError, ValueError, csv.Error):
            return False
        return True

    @staticmethod
    def _plan(model: settings.Model, graphics_card: bool, fresh: bool, gpu_here: bool,
              model_here: bool) -> Plan:
        gpu = graphics_card and not gpu_here
        program_disk = fresh * PARTS_DISK_MEGABYTES + gpu * GPU_DISK_MEGABYTES
        return Plan(
            parts=fresh, gpu=gpu, model=not model_here,
            megabytes=(fresh * PARTS_MEGABYTES + gpu * GPU_MEGABYTES
                       + (not model_here) * model.megabytes),
            disk=program_disk + (not model_here) * model.megabytes, program_disk=program_disk)

    def plan(self, choice: Choice) -> Plan:
        """What this choice downloads, as things are on this computer right now."""
        record = self.record()
        fresh = self.reason(record) in (MISSING, OUTDATED)
        model = settings.KNOWN.get(choice.model)
        if model is None:
            raise SetupError(Problem("That speech model is not one of the list.",
                                     "Nothing was changed.", "Choose one of the models shown.",
                                     action=NONE))
        here = settings.model_is_here(choice.model)
        if not here and choice.model not in settings.DOWNLOADABLE:
            raise SetupError(more_than_shown())
        gpu_here = choice.graphics_card and self.gpu_here(record, fresh)
        return self._plan(model, choice.graphics_card, fresh, gpu_here, here)

    # ----- starting and stopping ---------------------------------------------------------
    def begin(self, model: str, graphics_card: bool, megabytes: int | None = None) -> int:
        """Start the run for this choice, and return its number.

        megabytes is the download the page showed for it. If that is not what the run
        would download now, nothing starts: a yes counts for what was shown.
        """
        with self._lock:
            choice = Choice(model, graphics_card and self.card() is not None)
            plan = self.plan(choice)
            if megabytes is not None and megabytes != plan.megabytes:
                raise SetupError(more_than_shown())
            return self._start(choice, plan, plan)

    def again(self, run: int) -> int:
        """Once more what was confirmed for this run, whatever a window shows by now.

        Only for the run this window means, only after it failed or was stopped, and only
        while it needs no more than its yes allowed: otherwise the summary comes first.
        """
        with self._lock:
            if run != self._run_number:
                raise SetupError(another_run())
            choice, confirmed = self._choice, self._confirmed
            if choice is None or confirmed is None or self.running() or self._problem is None:
                raise SetupError(Problem("There is nothing to try again.", "Nothing was changed.",
                                         "Go through the setup from its first page.", action=NONE))
            now = self.plan(choice)
            pairs = ((now.parts, confirmed.parts), (now.gpu, confirmed.gpu),
                     (now.model, confirmed.model))
            if any(new and not old for new, old in pairs):
                raise SetupError(more_than_shown())
            return self._start(choice, now, confirmed)

    def _start(self, choice: Choice, plan: Plan, confirmed: Plan) -> int:
        """Start the run (the caller holds the lock). plan is never more than confirmed."""
        if installed.being_maintained():
            raise SetupError(Problem(
                "The installer is working on the program right now.", "Nothing was changed.",
                "Wait until the installer is finished, then start the program again.",
                action=NONE))
        if self.running():
            raise SetupError(Problem("The setup is running already.", "It goes on.",
                                     "Wait until it is done.", action=NONE))
        self._choice, self._confirmed = choice, confirmed
        self._run_number += 1
        self._steps = [Step(step, STEP_NAMES[step]) for step in (PARTS, GPU, MODEL, CHECK)
                       if step != GPU or choice.graphics_card]
        self._problem = self._result = None
        self._stopping = False
        self._thread = threading.Thread(target=self._run, args=(choice, plan),
                                        name="lca-first-start", daemon=True)
        self._thread.start()
        return self._run_number

    def stop(self, run: int | None = None) -> bool:
        """End the run; True once it has ended. What is downloaded stays for the next one.

        A window names the run it means, so that an old window cannot stop a newer run.
        The program itself (when it ends) stops whatever runs.
        """
        from local_call_assistant.web.worker import kill_tree

        with self._lock:
            if run is not None and run != self._run_number:
                raise SetupError(another_run())
            self._stopping = True
            child, thread = self._child, self._thread
        if child is not None:
            kill_tree(child)  # only a program this run started itself
        if thread is not None and thread is not threading.current_thread():
            thread.join(CARD_SECONDS)
        return thread is None or not thread.is_alive()

    def _run(self, choice: Choice, plan: Plan) -> None:
        problem: Problem | None = None
        try:
            self._enough_room(plan)
            self._get_parts(choice, plan)
            answer = self._get_model(choice, plan)
            self._finish(choice, answer)
        except _Stopped:
            problem = Problem("The setup was stopped.", KEPT,
                              "Start it again when you want. " + AGAIN)
        except SetupError as error:
            problem = error.problem
        except Exception as error:  # noqa: BLE001 - shown in plain words, with the details
            logger.exception("the first start failed")
            problem = self._problem_for(OTHER, self._current(), [str(error)],
                                        error=type(error).__name__)
        with self._lock:
            self._problem = problem
            for step in self._steps:
                if step.state == RUNNING:
                    step.state = FAILED if problem else DONE
                    if problem:  # what it was doing is over; the box below it says why
                        step.text, step.percent = "Not finished.", None

    # ----- the steps -------------------------------------------------------------------------
    def _enough_room(self, plan: Plan) -> None:
        free = _free_megabytes(self.folder)
        if free is not None and free < plan.program_disk:
            raise SetupError(problem_for(DISK, PARTS, plan.program_disk,
                                         report(DISK, PARTS)))

    def _get_parts(self, choice: Choice, plan: Plan) -> None:
        record = self.record()
        fresh = plan.parts
        target = self.parts.with_name(PARTS_FOLDER + PART) if fresh else self.parts
        if fresh:
            shutil.rmtree(target, ignore_errors=True)  # what a run before left half done
            target.mkdir()  # never install over anything left behind, including a hard link
            record = {"version": RECORD_VERSION}
            if choice.graphics_card and not plan.gpu:
                self._keep_gpu(target)
            else:
                self._ordinary_parts(target)
            record["requirements_sha256"] = sha256_of(self._requirements[PARTS])
        else:
            self._say(PARTS, DONE, "Already on this computer")
        if plan.gpu:
            self._say(GPU, RUNNING, f"Downloading and installing, {GPU_MEGABYTES} MB from "
                      f"{PARTS_FROM}. This is the longest step.")
            self._install(GPU, target)
            self._say(GPU, DONE, "Installed")
        elif choice.graphics_card:
            self._say(GPU, DONE, "Kept from before" if fresh else "Already on this computer")
        if fresh or plan.gpu:
            if choice.graphics_card:
                record["gpu_requirements_sha256"] = sha256_of(self._requirements[GPU])
            # New parts count as set up only after the last step (_finish). Parts that
            # worked before keep saying so: a later step that fails takes nothing away.
            atomic_write_text(target / RECORD_FILE, json.dumps(record, indent=2))
        if fresh:
            self._try_imports(target)
            with self._lock:
                self._check_stop()
                self._swap_in(target)
        shutil.rmtree(self.folder / CACHE_FOLDER, ignore_errors=True)

    def _ordinary_parts(self, target: Path) -> None:
        self._say(PARTS, RUNNING, f"Downloading and installing, {PARTS_MEGABYTES} MB from "
                  f"{PARTS_FROM}. This can take a few minutes.")
        self._install(PARTS, target)
        self._say(PARTS, DONE, "Installed")

    def _check_stop(self) -> None:
        if self._stopping:
            raise _Stopped

    def _copy_room(self, size: int) -> None:
        needed = PARTS_DISK_MEGABYTES + (size + 2**20 - 1) // 2**20
        free = _free_megabytes(self.folder)
        if free is None or free < needed:
            raise SetupError(problem_for(DISK, GPU, needed, report(DISK, GPU)))

    def _keep_gpu(self, target: Path) -> None:
        self._say(GPU, RUNNING, "Checking the graphics card parts from before.")
        # Keep the links out of uv's way so a clash cannot change the old files.
        with tempfile.TemporaryDirectory(dir=target) as folder:
            staging = Path(folder)
            try:
                listed = gpu_parts.keep(self.parts, self._requirements[GPU], staging,
                                        self._copy_room, self._check_stop)
                self._check_stop()
                if Path(RECORD_FILE) in listed:
                    raise ValueError
                self._say(GPU, WAITING, "Checked")
                self._ordinary_parts(target)
                self._say(GPU, RUNNING, "Keeping the checked files.")
                gpu_parts.put_in_place(staging, target, listed)
            except (OSError, ValueError, csv.Error) as error:
                if isinstance(error, OSError) and error.errno == errno.ENOSPC:
                    raise SetupError(problem_for(DISK, GPU)) from None
                self._cannot_keep_gpu = True
                raise SetupError(more_than_shown("The old parts are still in place.")) from None

    def _install(self, step: str, target: Path) -> None:
        code, lines = self._tool(
            [*self._uv, "pip", "install", "--python", self._python[0], "--target", str(target),
             "--require-hashes", "--only-binary", ":all:", *(["--no-deps"] if step == GPU else []),
             "-r", str(self._requirements[step])],
            {"UV_CACHE_DIR": str(self.folder / CACHE_FOLDER), "UV_NO_PROGRESS": "1",
             "UV_NO_CONFIG": "1", "UV_PYTHON_DOWNLOADS": "never"})
        if code != 0:
            megabytes = PARTS_DISK_MEGABYTES if step == PARTS else GPU_DISK_MEGABYTES
            raise SetupError(self._problem_for(kind_of(lines), step, lines, megabytes, "uv", code))

    def _try_imports(self, target: Path) -> None:
        code, lines = self._tool(
            [*self._python, "-c", f"import sys; sys.path.insert(0, sys.argv[1]); import {TRIED_MODULES}",
             str(target)], {})
        if code != 0:
            raise SetupError(self._problem_for(OTHER, PARTS, lines, tool="python", code=code))

    def _swap_in(self, target: Path) -> None:
        """Put the new parts in the place of the old ones, which go only after that."""
        old = self.parts.with_name(PARTS_FOLDER + OLD)
        try:
            if self.parts.exists():
                shutil.rmtree(old, ignore_errors=True)
                os.replace(self.parts, old)
            os.replace(target, self.parts)
        except OSError as error:
            if old.exists() and not self.parts.exists():
                gpu_parts.ordinary(old, folder=True)
                os.replace(old, self.parts)  # the old ones are whole; back they go
            raise SetupError(problem_for(
                IN_USE, PARTS, detail=report(IN_USE, PARTS, error=type(error).__name__))) from None
        shutil.rmtree(old, ignore_errors=True)

    def _get_model(self, choice: Choice, plan: Plan) -> dict[str, Any]:
        here = not plan.model  # as the yes saw it: then nothing may be downloaded here
        megabytes = settings.KNOWN[choice.model].megabytes
        self._say(MODEL, RUNNING, "Already on this computer" if here else
                  f"Downloading {choice.model}, {megabytes} MB from {MODEL_FROM}",
                  None if here else 0)
        folder = Path(tempfile.mkdtemp(prefix="lca-setup-"))
        try:
            progress = folder / "progress.jsonl"
            command = [*self._python, "-m", "local_call_assistant.desktop.prepare", "--model",
                       choice.model, "--home", str(self.root), "--progress", str(progress)]
            if not choice.graphics_card:
                command.append("--no-graphics-card")
            if here:
                command.append("--no-download")
            code, lines = self._tool(command, {"HF_HUB_DISABLE_PROGRESS_BARS": "1"},
                                     lambda: self._follow(progress))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        answer = _last_json(lines)
        if answer is None:
            raise SetupError(self._problem_for(kind_of(lines), self._current(), lines, megabytes,
                                               "python", code))
        if answer.get("ok") is not True:
            if answer.get("kind") == NOT_HERE:  # it was here when the summary was shown
                raise SetupError(more_than_shown("Nothing more was downloaded. " + KEPT))
            raise SetupError(self._problem_for(
                str(answer.get("kind")), self._current(), [str(answer.get("error", ""))],
                megabytes, "python", code))
        # A yes counts only from a program that also ended well and says what was asked for.
        if code != 0 or answer.get("model") != choice.model \
                or answer.get("device") not in ("cuda", "cpu"):
            raise SetupError(self._problem_for(OTHER, self._current(), lines, megabytes,
                                               "python", code))
        return answer

    def _follow(self, progress: Path) -> None:
        """Show what the other program says about the model and the try-out."""
        try:
            last = json.loads(progress.read_text(encoding="utf-8").splitlines()[-1])
        except (OSError, ValueError, IndexError):
            return
        step = last.get("step")
        if step == CHECK and self._current() == MODEL:
            self._say(MODEL, DONE, "On this computer", 100)
        if step in (MODEL, CHECK):
            percent = last.get("percent")
            self._say(step, RUNNING, str(last.get("text", "")),
                      percent if isinstance(percent, int) else None)

    def _finish(self, choice: Choice, answer: dict[str, Any]) -> None:
        device = "cuda" if answer.get("device") == "cuda" else "cpu"
        record = self.record()
        models = [str(folder) for folder in record.get("models_downloaded", [])]
        folder = str(settings.model_folder(choice.model))
        if answer.get("downloaded") and folder not in models:
            models.append(folder)
        # What the person said yes to, for Settings (chosen): kept apart from the settings
        # file, so saving there changes nothing here. Only the next setup replaces it.
        chosen: dict[str, Any] = {"model": choice.model}
        if answer.get("settings") == "created":  # a settings file from before was left alone
            chosen["transcription"] = True
        record.update({"model": choice.model, "device": device, "models_downloaded": models,
                       "set_up": time.strftime("%Y-%m-%dT%H:%M:%S"), "chosen": chosen})
        problem = answer.get("graphics_card_problem") if choice.graphics_card else None
        if problem:
            self._keep_words(CHECK, [str(problem)])
        with self._lock:
            # The one point from which the run counts as done: a stop before it stops,
            # a stop after it finds everything set up.
            if self._stopping:
                raise _Stopped
            atomic_write_text(self.parts / RECORD_FILE, json.dumps(record, indent=2))
            self._say(MODEL, DONE, "On this computer", 100)
            self._say(CHECK, DONE, "It works on the graphics card" if device == "cuda"
                      else "It works on the processor")
            self._result = {
                "model": choice.model, "device": device, "card_problem": bool(problem),
                "settings": answer.get("settings"), **self._settings_now()}

    def _settings_now(self) -> dict[str, Any]:
        try:
            now = load_config(self.root).transcription
        except Exception:  # noqa: BLE001 - a mistake in the file is said when the program starts
            return {"transcription": None, "configured_model": None}
        return {"transcription": now.enabled, "configured_model": str(now.model)}

    # ----- helpers -------------------------------------------------------------------------------
    def _problem_for(self, kind: str, step: str, lines: Sequence[str], megabytes: int = 0,
                     tool: str = "", code: int | None = None, error: str = "") -> Problem:
        """The problem for the page, and what the tool said into a file on this computer."""
        kept = self._keep_words(step, lines)
        return problem_for(kind, step, megabytes, report(kind, step, tool, code, error, kept))

    def _keep_words(self, step: str, lines: Sequence[str]) -> bool:
        """Write what a tool said next to the program. It is never sent or shown by itself."""
        words = scrub("\n".join([line for line in lines if line.strip()][-DETAIL_LINES:]))
        if not words:
            return False
        try:
            folder = self.folder / CACHE_FOLDER
            folder.mkdir(exist_ok=True)
            atomic_write_text(folder / PROBLEM_FILE,
                              f"{time.strftime('%Y-%m-%d %H:%M')}, step {step}\n{words}\n")
        except OSError as error:
            logger.warning("what the tool said could not be written down: %s", error.strerror)
            return False
        return True

    def _current(self) -> str:
        with self._lock:
            return next((step.id for step in self._steps if step.state == RUNNING), PARTS)

    def _say(self, step_id: str, state: str, text: str, percent: int | None = None) -> None:
        with self._lock:
            for step in self._steps:
                if step.id == step_id:
                    step.state, step.text, step.percent = state, text, percent

    def _tool(self, command: list[str], more: dict[str, str],
              meanwhile: Callable[[], None] | None = None) -> tuple[int, list[str]]:
        """Run one of the program's own tools to its end. Its exit code and what it wrote."""
        with self._lock:
            if self._stopping:
                raise _Stopped
            try:
                child = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                    env={**os.environ, **more}, creationflags=NO_WINDOW,
                    # A group of its own where there are groups: stop() ends it by its
                    # group, with everything it started (kill_tree).
                    start_new_session=os.name != "nt")
            except OSError as error:
                return -1, [f"{type(error).__name__}: {Path(command[0]).name} could not be started"]
            self._child = child
        lines: list[str] = []
        reader = threading.Thread(target=lambda: lines.extend(child.stdout or []), daemon=True)
        reader.start()
        while child.poll() is None:
            if meanwhile is not None:
                meanwhile()
            time.sleep(POLL_SECONDS)
        reader.join(CARD_SECONDS)
        with self._lock:
            self._child = None
            if self._stopping:
                raise _Stopped
        return child.returncode, [line.rstrip() for line in lines]

    def _use_parts(self, use: bool) -> None:
        """Whether this program itself loads from "parts" (recording needs two of them)."""
        entry = str(self.parts)
        listed = [path for path in sys.path if os.path.normcase(path) == os.path.normcase(entry)]
        if use and not listed and self.parts.is_dir():
            sys.path.append(entry)
        for path in ([] if use else listed):
            sys.path.remove(path)
        importlib.invalidate_caches()  # a folder that was not there before is looked at again


def _free_megabytes(folder: Path) -> int | None:
    try:
        return shutil.disk_usage(folder).free // 2**20
    except OSError:
        return None


def _last_json(lines: Sequence[str]) -> dict[str, Any] | None:
    for line in reversed(lines):
        if line.startswith("{"):
            try:
                found = json.loads(line)
            except ValueError:
                return None
            return found if isinstance(found, dict) else None
    return None
