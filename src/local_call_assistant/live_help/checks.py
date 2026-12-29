"""Pre-call checks. Only the separate trial can start Claude."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from local_call_assistant import settings
from local_call_assistant.config import LIVE_HELP_RULE_FILE, Config
from local_call_assistant.integrations import claude_cli
from local_call_assistant.live_help import cards, reader, rule
from local_call_assistant.privacy import names

MISSING = "Download the name model in Settings."
FAILED = "The name model failed its self test. Check the installation."
TRIAL_FAILED = "Claude could not answer. Check the installation and connection."
SENTENCE = "Mr. Okonkwo will call you back on Thursday."


def _local(path: Path) -> bool:
    """False on a network or in cloud storage: looking there could contact it.

    Ancestors are inspected in order before a child is touched. A link can lead anywhere,
    so it raises Unsafe before anything behind it is looked at; the reader refuses it too.
    """
    if str(path).startswith(("//", "\\")):
        return False
    if os.name == "nt":
        import ctypes
        import stat

        path = path.absolute()
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:  # DRIVE_FIXED
            return False
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if reader.is_link(info):
                raise reader.Unsafe(part)
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
    return True


def _readable(source: rule.Source) -> bool:
    try:
        root = reader._open_root(source)
        try:
            with os.scandir(root.fd if root.fd is not None else root.path) as entries:
                next(entries, None)
            return True
        finally:
            root.close()
    except (OSError, ValueError, reader.Unsafe):
        return False


def _folder(source: rule.Source) -> tuple[str, bool]:
    """What to say about a folder, and whether it counts as ready."""
    path = Path(source.path)
    try:
        near = _local(path)  # first, because it does not touch a network path at all
        for part in (*reversed(path.absolute().parents), path) if near else ():
            if reader.is_link(part.lstat()):
                raise reader.Unsafe(part)
    except (OSError, ValueError, reader.Unsafe):  # when in doubt it is not opened
        return "folder, cannot read it. Check the location and access.", False
    if not near:
        return ("folder in cloud storage or on a network, not opened, because that could "
                "contact it. Packing a call reads it."), True
    if _readable(source):
        return "folder, readable.", True
    return "folder, cannot read it. Check the location and access.", False


def _mistake(error: rule.RuleError) -> str:
    # Unknown keys include the actual text from the file. Never echo a parser message.
    text = str(error)
    for prefix, advice in (
        ("cannot read the live-help settings: FileNotFoundError", "is missing. Create it for Web and packages."),
        ("cannot read the live-help settings: TOMLDecodeError", "has a syntax error. Check the TOML."),
        ("cannot read", "cannot be read. Check the file and its encoding."),
        ("unknown", "has an unknown setting. Check the field names."),
        ("each", "has a repeated or malformed entry. Check the lists and IDs."),
        ("a source names", "refers to an unknown client. Check the client IDs."),
        ("a folder", "has an invalid folder. Check the local folder names."),
        ("source 'kind'", "needs a kind for each source. Use folder or tracker."),
        ("client 'send'", "needs true or false for send."),
        ("every client", "needs a name of at least three letters for each client."),
        ("ids", "needs IDs with lowercase letters, digits or dashes."),
    ):
        if text.startswith(prefix):
            return advice
    return "has an invalid entry. Check the lists, IDs and source fields."


def _sources(config: Config) -> tuple[list[str], bool]:
    path = config.live_help.rule_file or config.runtime_root / LIVE_HELP_RULE_FILE
    try:
        if not _local(path):
            return ["Use a local copy of live-help.toml to check it here."], False
        # Checking the list does not require resolving the user's notes destination.
        parsed = rule.load_rule(path)
    except FileNotFoundError:
        return ["live-help.toml is missing. Create it for Web and packages."], False
    except rule.RuleError as error:
        return ["live-help.toml " + _mistake(error)], False
    except (OSError, ValueError, RuntimeError, reader.Unsafe):
        return ["Could not check live-help.toml. Check the file and notes folder."], False
    lines = ["live-help.toml is valid."]
    ready = True
    allowed = 0
    for index, source in enumerate(parsed.sources, 1):
        if source.kind is rule.Kind.TRACKER:
            detail = "Plane, not asked, because that would contact Plane."
            if source.project.casefold() in parsed.never_trackers:
                lines.append(f"Source {index}, {detail} This project is always held back.")
                continue
        else:
            detail, readable = _folder(source)
            ready = ready and readable
        lines.append(f"Source {index}, {detail}")
        allowed += rule.may_send(parsed, source)
    lines.append(f"Passages from {allowed} of {len(parsed.sources)} sources may go to Claude.")
    return lines, ready


def _program(config: Config) -> claude_cli.Program:
    return claude_cli.discover(config.claude.command[0])[0]


def needs_attention(config: Config) -> bool:
    if not config.live_help.enabled:
        return False
    try:
        _program(config)
    except claude_cli.ClaudeError:
        return True
    return (not config.live.enabled or not settings.model_is_here(config.live.model)
            or not names.model_is_here() or not _sources(config)[1])


def local(config: Config) -> dict[str, Any]:
    lines = ["Live text is on." if config.live.enabled else "Turn on live text for Ask."]
    lines.append("The speech model for live text is here." if settings.model_is_here(config.live.model)
                 else "The live speech model is not here yet. The first live text downloads it.")
    try:
        program = _program(config)
        lines.append(f"Claude found ({program.kind}). It was not run.")
        found = True
    except claude_cli.ClaudeError as error:
        lines.append(str(error))
        found = False
    try:
        names.LocalNameFinder(local_only=True)
        lines.append("The name model is here and passed its self test.")
    except names.MissingModel:
        lines.append(MISSING)
        found = False
    except Exception:
        lines.append(FAILED)
        found = False
    lines.extend(_sources(config)[0])
    return {"lines": lines, "can_try": found}


def trial(config: Config) -> str:
    try:
        from local_call_assistant.live_help.transcript import Line

        finder = names.LocalNameFinder(local_only=True)
        message, _ = cards.card_message([Line("computer", 0, 3, SENTENCE)], [], finder)
        if "okonkwo" in message.casefold():
            return FAILED
    except names.MissingModel:
        return MISSING
    except Exception:
        return FAILED
    try:
        command = claude_cli.isolated_command(config.claude, cards.CARD_PROMPT,
                                               config.live_help.card_model)
        claude_cli.run(command, message, config.live_help.card_timeout_seconds)
        return "Claude answered. It works."
    except claude_cli.NotSignedIn:
        return "Claude seems to be signed out. Sign in to Claude Code and try again."
    except claude_cli.TimedOut:
        return "Claude timed out. Try again."
    except Exception:
        return TRIAL_FAILED
