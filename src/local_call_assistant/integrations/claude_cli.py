"""Analyse a transcript with the Claude Code CLI on this machine.

Runs ``claude -p`` signed in with the user's Claude subscription. The call is
isolated:

- no tools, no MCP servers, no user/project/local settings (so no hooks or
  plugins that could copy the transcript elsewhere), no saved session, no
  slash commands, and a fresh empty working directory;
- the child gets an allowlisted environment only, so nothing inherited can
  switch it to API billing or another provider, redirect its endpoint, add
  headers, or load plugins (for example ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL,
  CLAUDE_CODE_USE_BEDROCK or CLAUDE_CODE_PLUGIN_DIRS never reach it);
- the native executable is run directly. A Windows .cmd/.bat launcher is
  never executed, because cmd.exe would reinterpret the arguments; npm's
  launcher is resolved to the claude.exe it wraps;
- analysis.py filters contact details and, by default, surnames before sending;
- the transcript goes in on standard input, never on the command line, from
  a temporary file for summaries. Live cards use a pipe.

Error messages are fixed texts and never include CLI output.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from local_call_assistant.config import ClaudeConfig
from local_call_assistant.integrations.analysis import (
    local_names, prepare, summary_start, system_prompt, user_message, write_analysis,
)
from local_call_assistant.privacy.deidentify import NameFinder
from local_call_assistant.processing import StageContext, StageSkipped

PROVIDER = "claude-cli"
ISOLATION_FLAGS = (
    "-p", "--output-format", "json",
    "--tools", "",
    "--strict-mcp-config",
    "--setting-sources", "",
    "--no-session-persistence",
    "--disable-slash-commands",
)
# Operating-system basics the CLI needs to run and to find its own sign-in.
ENV_ALLOWLIST = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "TMPDIR", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "USERNAME", "USER",
    "LOGNAME", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "LANG", "TERM",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
    # What someone has switched off in Claude Code stays off here too.
    "DISABLE_TELEMETRY", "DO_NOT_TRACK", "DISABLE_ERROR_REPORTING",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
})
ENV_ALLOWED_PREFIXES = ("LC_",)
BATCH_SUFFIXES = (".cmd", ".bat")
# The installed program has no console, so Windows would open one for Claude at each
# question, over the call.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NPM_NATIVE_EXECUTABLE = Path("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")


class ClaudeError(RuntimeError):
    pass


class TimedOut(ClaudeError):
    pass


class NotSignedIn(ClaudeError):
    pass


WINDOWS = os.name == "nt"
MISSING = ("the claude command was not found. Install Claude Code from Anthropic or name "
           "its program under [claude] command in the settings file.")
UPDATING = ("Claude is here, but its .cmd/.bat launcher has no usable program. "
            "This version may be too old or being updated. Update Claude or try again.")


@dataclass(frozen=True)
class Program:
    path: Path
    kind: str


def _paths(name: str) -> list[tuple[Path, str]]:
    # Never ask Windows to look up a bare name. It can search the current folder
    # even with a carefully rebuilt PATH.
    if Path(name).is_absolute():
        return [(Path(name), "settings file")]
    if Path(name).name != name or name in ("", ".", ".."):
        return []
    return [(Path(part) / name, "PATH") for part in os.get_exec_path()
            if Path(part).is_absolute()]


def _fallbacks() -> list[tuple[Path, str]]:
    if not WINDOWS:
        return [(Path.home() / ".local/bin/claude", "personal installation"),
                (Path("/usr/local/bin/claude"), "system installation")]
    places = [("APPDATA", "npm/claude.cmd", "npm"),
              ("USERPROFILE", ".local/bin/claude.exe", "personal installation"),
              ("LOCALAPPDATA", "Microsoft/WinGet/Links/claude.exe", "WinGet")]
    return [(Path(os.environ[key]) / suffix, kind)
            for key, suffix, kind in places if os.environ.get(key)]


def _candidates(path: Path) -> list[Path]:
    if not path.is_absolute() or str(path).startswith(("//", "\\")):
        return []
    if os.name == "nt":
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:  # DRIVE_REMOTE
            return []
    if WINDOWS and not path.suffix:
        return [path.with_suffix(ext) for ext in (".exe", *BATCH_SUFFIXES)]
    if WINDOWS:
        return [path]
    found = shutil.which(str(path))
    return [Path(found)] if found else []


def _program(candidate: Path, here: Path, kind: str) -> Program | None:
    try:
        if not candidate.is_absolute() or candidate.parent.resolve() == here or not candidate.is_file():
            return None
        if candidate.name.rstrip(" .").lower().endswith(BATCH_SUFFIXES):
            candidate = candidate.parent / NPM_NATIVE_EXECUTABLE
            kind = "npm"
        target = candidate.resolve(strict=True)
        if (target.parent != here and target.is_file()
                and not target.name.rstrip(" .").lower().endswith(BATCH_SUFFIXES)):
            return Program(candidate, kind)
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def discover(name: str = "claude") -> list[Program]:
    programs: list[Program] = []
    launcher = False
    try:
        here = Path.cwd().resolve()
        places = _paths(name)
        for fallback in (False, True):
            if fallback:
                if name != "claude":
                    break
                places = _fallbacks()
            for path, kind in places:
                for candidate in _candidates(path):
                    program = _program(candidate, here, kind)
                    if program and all(p.path != program.path for p in programs):
                        programs.append(program)
                    elif (candidate.is_absolute() and candidate.suffix.lower() in BATCH_SUFFIXES
                          and candidate.is_file() and candidate.parent.resolve() != here):
                        launcher = True
            if programs:
                return programs
    except (OSError, RuntimeError, ValueError):
        raise ClaudeError(MISSING) from None
    raise ClaudeError(UPDATING if launcher else MISSING)


def resolve_executable(name: str) -> str:
    return str(discover(name)[0].path)


def build_command(config: ClaudeConfig, remove_names: bool = True) -> list[str]:
    return isolated_command(config, system_prompt(remove_names), config.model)


def child_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items()
            if k.upper() in ENV_ALLOWLIST or k.upper().startswith(ENV_ALLOWED_PREFIXES)}


def analyse(config: ClaudeConfig, job_id: str, text: str, *, remove_names: bool = True,
            guard: AbstractContextManager = nullcontext()) -> str:
    return run(build_command(config, remove_names), user_message(job_id, text), config.timeout_seconds, guard=guard)


def isolated_command(config: ClaudeConfig, system_prompt: str, model: str | None,
                     tool: str | None = None) -> list[str]:
    """The same isolated call, with another instruction and model, and at most one tool.

    tool: the one built-in tool the call may use (live help's web search), allowed without
    asking; None for no tool at all.
    """
    flags = list(ISOLATION_FLAGS)
    if tool is not None:
        at = flags.index("--tools")
        flags[at + 1] = tool
        flags += ["--allowedTools", tool]
    command = [resolve_executable(config.command[0]), *config.command[1:], *flags,
               "--system-prompt", system_prompt]
    return command + (["--model", model] if model else [])


def run_live(command: list[str], message: str, timeout_seconds: float, *,
             guard: AbstractContextManager = nullcontext()) -> str:
    """Live text must never use a temporary file. Write concurrently so the same
    subprocess timeout covers a child that never reads stdin, including on Windows."""
    deadline = time.monotonic() + timeout_seconds
    data = message.encode("utf-8")
    read_fd, write_fd = os.pipe()
    complete = threading.Event()

    def write() -> None:
        try:
            with os.fdopen(write_fd, "wb") as stream:
                stream.write(data)
        except OSError:
            return  # child exited or timed out
        complete.set()

    with os.fdopen(read_fd, "rb") as reader:
        writer = threading.Thread(target=write, daemon=True)
        try:
            writer.start()
        except RuntimeError:
            os.close(write_fd)
            raise ClaudeError("could not start sending the card") from None
        result = _run(command, reader, timeout_seconds, guard)
    writer.join(max(0.0, deadline - time.monotonic()))
    if writer.is_alive():
        raise TimedOut("claude did not finish within the timeout")
    if not complete.is_set():
        raise ClaudeError("Claude did not read the card")
    return result


def run(command: list[str], message: str, timeout_seconds: float, *,
        guard: AbstractContextManager = nullcontext()) -> str:
    """Run one isolated call with the message on standard input; the result text."""
    if command[0].rstrip(" .").lower().endswith(BATCH_SUFFIXES):
        raise ClaudeError(UPDATING)
    # The message is handed over as a prefilled, self-deleting temporary file
    # rather than through input=: on Windows, subprocess writes input= before
    # its timed wait, so a child that never reads stdin would block us forever.
    # The empty working directory is left behind if a stray descendant still
    # holds it open (Windows), so cleanup never masks the fixed error texts.
    with tempfile.TemporaryFile(prefix="lca-claude-stdin-") as stdin_file:
        stdin_file.write(message.encode("utf-8"))
        stdin_file.seek(0)
        return _run(command, stdin_file, timeout_seconds, guard)


def _run(command: list[str], stdin_file: Any, timeout_seconds: float, guard: AbstractContextManager) -> str:
    if command[0].rstrip(" .").lower().endswith(BATCH_SUFFIXES):
        raise ClaudeError(UPDATING)
    with tempfile.TemporaryDirectory(prefix="lca-claude-",
                                     ignore_cleanup_errors=True) as empty_directory:
        try:
            environment = child_environment()
            with guard:
                child = subprocess.Popen(
                    command, stdin=stdin_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8", errors="replace", cwd=empty_directory,
                    env=environment, creationflags=NO_WINDOW)
            with child:
                try:
                    stdout, stderr = child.communicate(timeout=timeout_seconds)
                except BaseException:
                    child.kill()
                    raise
        except subprocess.TimeoutExpired:
            raise TimedOut("claude did not finish within the timeout") from None
        except OSError:
            raise ClaudeError("claude could not be started") from None
    if child.returncode != 0:
        _check_login(stdout + " " + stderr)
        raise ClaudeError(f"claude exited with code {child.returncode}")
    return _result_of(stdout)


def claude_handler(config: ClaudeConfig, names: Callable[[], NameFinder] = local_names):
    def handle(context: StageContext) -> dict[str, Any]:
        if not config.enabled:
            raise StageSkipped("Claude analysis is disabled in the configuration")
        outgoing = prepare(context, names)
        markdown = analyse(config, context.manifest.job_id, outgoing.text,
                           remove_names=outgoing.remove_names, guard=summary_start(context, outgoing))
        return write_analysis(context, markdown, outgoing, PROVIDER, config.model)
    return handle


def _check_login(text: str) -> None:
    if any(hint in text.lower() for hint in ("not logged in", "not signed in", "please run /login",
                                             "authentication_error", "authentication failed")):
        raise NotSignedIn("Claude seems to be signed out")


def _result_of(stdout: str) -> str:
    try:
        document = json.loads(stdout)
    except ValueError:
        raise ClaudeError("claude output was not the expected JSON") from None
    if not isinstance(document, dict) or document.get("is_error"):
        _check_login(stdout)
        raise ClaudeError("claude reported an error")
    result = document.get("result")
    if not isinstance(result, str) or not result.strip():
        raise ClaudeError("claude returned an empty analysis")
    return result
