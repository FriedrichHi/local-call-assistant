"""The settings the page can change, written into config.toml without disturbing the rest.

The file stays the one place where settings live, and stays yours: comments, order and
every setting the page does not know are kept as they are. A change is applied to the
text line by line, and the result is loaded exactly as the program loads it before
anything is written. If the result would not load, or would not say what was asked for,
nothing is written.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from local_call_assistant import call_programs, speaker_model
from local_call_assistant.config import (
    CALL_END_MODES, LANGUAGE_PATTERN, LIVE_HELP_RULE_FILE, WHISPER_MODEL_PATTERN, ClaudeConfig, Config,
    LiveConfig, LiveHelpConfig, TranscriptionConfig, _from_dict, checked_terms, config_path,
)
from local_call_assistant.storage.atomic import atomic_write_text, create_new_text

DEVICES = ("auto", "cuda", "cpu")
MODEL_REPOSITORY = "Systran/faster-whisper-{name}"
NEW_FILE_HEADER = ("# Settings of Local Call Assistant. The page has a Settings button for the common\n"
                   "# ones; docs/architecture.md lists all of them.\n")
HEADER = re.compile(r"\s*\[\s*([^\[\]]+?)\s*\]\s*(#.*)?")
ANY_HEADER = re.compile(r"\s*\[")
MAX_PATH_CHARS = 1000


@dataclass(frozen=True)
class Model:
    name: str
    megabytes: int  # download size, zero for models we never offer to download
    about: str
    weight_bytes: int
    # Seconds the measured call took with a graphics card and on the processor.
    # None: not measured, and the page says so. Never a number that was worked out.
    card_seconds: int | None = None
    processor_seconds: int | None = None


# The times are measured, not estimated: one invented call of this length, on the
# computer named below, on 2026-12-27. With the card: one run each, the model already on
# the disk (large-v3: the slower of two runs, 171 and 167 seconds, with nothing else on
# the card; with another program on the card it took 48 minutes, which is not counted).
# On the processor: the slower of two runs (large-v3: one run).
MEASURED_CALL_SECONDS = 939
MEASURED_ON = "one laptop with an NVIDIA RTX 4060 (8 GB) and a 14-core processor"

# Sizes read from huggingface.co on 2026-12-26.
MODELS = (
    Model("tiny", 75, "smallest, many mistakes", 75_538_270, 30, 68),
    Model("base", 141, "fast, rough", 145_217_532, 23, 137),
    Model("small", 464, "good without a graphics card", 483_546_902, 45, 371),
    Model("medium", 1460, "better, wants a graphics card", 1_527_906_378, 145, 973),
    Model("large-v3", 2948, "most accurate, needs a graphics card to be quick", 3_087_284_237, 171, 2614),
)

# Recognise these in the shared folder, but never offer to fetch them.
EXTRA = (
    Model("tiny.en", 0, "English only", 75_537_502),
    Model("base.en", 0, "English only", 145_216_508),
    Model("small.en", 0, "English only", 483_545_366),
    Model("medium.en", 0, "English only", 1_527_904_330),
    Model("large-v2", 0, "earlier large model", 3_086_912_962),
    Model("large-v3-turbo", 0, "Not recommended. In our test it was fast but repeated "
          "whole sentences", 1_617_884_929),
)
KNOWN = {m.name: m for m in (*MODELS, *EXTRA)}
DOWNLOADABLE = {m.name: m for m in MODELS}

# What only the file can change, in the words the page shows.
ONLY_IN_FILE = (
    "the speech model of the live text, and how often it is written ([live])",
    "the location of the clients and sources file, the Plane connection and the Claude "
    "model for its cards ([live_help])",
    "the port of the page, and its address for a phone ([page])",
    "transcription on another computer ([homeserver])",
    "summaries through a Hermes server ([hermes])",
    "a custom Claude command, the summary model and its time limit ([claude])",
    "how exactly the speech model calculates (compute_type under [transcription])",
    "how often a failed step is tried again (max_attempts)",
    "how old a file must be before a folder import takes it (ingest_min_age_seconds)",
)


# What the program does when the file says nothing, for the "Default" marks of the page.
DEFAULTS = {"terms": "", "mark_speakers": TranscriptionConfig().mark_speakers,
            "speakers": TranscriptionConfig().speakers,
            "call_start": Config.call_start, "call_end": Config.call_end,
            "transcription": TranscriptionConfig().enabled, "model": TranscriptionConfig().model,
            "language": TranscriptionConfig().language or "", "device": TranscriptionConfig().device,
            "live": LiveConfig().enabled, "summaries": ClaudeConfig().enabled,
            "remove_names": True, "web_remove_names": True,
            "live_help": LiveHelpConfig().enabled, "inbox": ""}
# The settings that are a plain yes or no, and the section of the file each one switches.
SWITCHES = {"transcription": "transcription", "live": "live", "summaries": "claude",
            "live_help": "live_help"}
READY, MISSING, UNUSABLE = "ready", "missing", "unusable"


class SettingsError(ValueError):
    """A change that cannot be made; the text is shown to the user."""


@dataclass(frozen=True)
class Change:
    section: str
    key: str
    value: bool | int | str | list[str] | None  # None takes the setting out of the file


# ----- what the page shows -------------------------------------------------------------

def describe(config: Config) -> dict[str, Any]:
    transcription = config.transcription
    return {
        "file": str(config_path(config.runtime_root)),
        "session_watch": os.name == "nt",
        "values": {
            "call_start": config.call_start, "call_end": config.call_end,
            "terms": "\n".join(transcription.terms),
            "mark_speakers": transcription.mark_speakers, "speakers": transcription.speakers,
            "transcription": transcription.enabled, "model": str(transcription.model),
            "language": transcription.language or "", "device": str(transcription.device),
            "live": config.live.enabled, "summaries": config.claude.enabled,
            "live_help": config.live_help.enabled,
            "remove_names": config.privacy.remove_names,
            "web_remove_names": config.privacy.web_remove_names,
            "inbox": str(config.obsidian.inbox) if config.obsidian.inbox else "",
        },
        "models": [{"name": m.name, "megabytes": m.megabytes, "about": m.about,
                    "here": here} for m, here in model_choices()],
        "live_model": _live_model(config.live.model),
        "live_help_file": live_help_file(config),
        "defaults": dict(DEFAULTS),
        "devices": list(DEVICES),
        # With [homeserver] switched on, the sound goes there: the other computer uses the
        # model and the language from here, and its processor.
        "transcription_elsewhere": config.homeserver.enabled,
        "other_summaries": "Hermes" if config.hermes.enabled else None,
        "only_in_file": list(ONLY_IN_FILE),
    }


def _live_model(name: str) -> dict[str, Any]:
    """The live text has a speech model of its own, chosen in the file."""
    model = DOWNLOADABLE.get(name)
    return {"name": name, "here": model_is_here(name),
            "megabytes": model.megabytes if model else None}


def live_help_file(config: Config) -> dict[str, Any]:
    """Whether live help can use its list of clients and sources. Neither its path nor
    anything in it is told: both can name a client."""
    from local_call_assistant.live_help.rule import RuleError, load_rule

    path = config.live_help.rule_file or config.runtime_root / LIVE_HELP_RULE_FILE
    try:
        load_rule(path, config.obsidian.inbox)
        state = READY
    except RuleError:
        # lexists also returns False for impossible paths, such as an embedded null.
        try:
            path.lstat()
        except FileNotFoundError:
            state = MISSING
        except (OSError, ValueError):
            state = UNUSABLE
        else:
            state = UNUSABLE
    except OSError:  # the notes folder it is checked against cannot be reached
        state = UNUSABLE
    return {"state": state, "usual_place": path == config.runtime_root / LIVE_HELP_RULE_FILE}


def model_cache() -> Path:
    """Where Hugging Face keeps downloaded models, by its own rules."""
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    home = os.environ.get("HF_HOME")
    return (Path(home) if home else Path.home() / ".cache" / "huggingface") / "hub"


def model_folder(name: str) -> Path:
    repository = ("mobiuslabsgmbh/faster-whisper-large-v3-turbo" if name == "large-v3-turbo"
                  else MODEL_REPOSITORY.format(name=name))
    return model_cache() / ("models--" + repository.replace("/", "--"))


def _readable_size(path: Path) -> int:
    try:
        if path.is_file() and os.access(path, os.R_OK):
            return path.stat().st_size
    except OSError:
        return 0
    return 0


def model_snapshot(name: str) -> Path | None:
    """One complete copy, even if a newer download was interrupted."""
    model = KNOWN[name]
    try:
        for folder in (model_folder(name) / "snapshots").iterdir():
            if (os.access(folder, os.R_OK)
                    and _readable_size(folder / "model.bin") * 100 >= model.weight_bytes * 95
                    and _readable_size(folder / "config.json")
                    and _readable_size(folder / "tokenizer.json")
                    and (_readable_size(folder / "vocabulary.txt")
                         or _readable_size(folder / "vocabulary.json"))):
                return folder
    except OSError:
        return None
    return None


def model_is_here(name: str) -> bool:
    if name in KNOWN:
        return model_snapshot(name) is not None
    try:
        return any(model_folder(name).glob("snapshots/*/model.bin"))
    except OSError:
        return False


def model_choices() -> list[tuple[Model, bool]]:
    choices = [(m, model_is_here(m.name)) for m in MODELS]
    choices.extend((m, True) for m in EXTRA if model_is_here(m.name))
    return sorted(choices, key=lambda pair: (not pair[1], pair[0].weight_bytes))


# ----- what the page asks for ----------------------------------------------------------

def changes_from(body: dict[str, Any], current: Config) -> list[Change]:
    """The changes a request asks for. Only what differs from now is touched."""
    now = describe(current)["values"]
    changes: list[Change] = []
    for name, value in body.items():
        if name not in now:
            raise SettingsError("the page cannot change this setting")
        if name in ("remove_names", "web_remove_names", "mark_speakers", "speakers") and type(value) is not bool:
            raise SettingsError("say yes or no")
        if value != now[name]:
            change = _change(name, value, current.runtime_root)
            if name == "model" and not current.homeserver.enabled:
                model = str(change.value)
                if model not in KNOWN or not model_is_here(model):
                    raise SettingsError("Choose an installed speech model or download one before saving.")
            changes.append(change)
    return changes


def _require_speaker_model(root: Path) -> None:
    if not speaker_model.valid(speaker_model.path(root)):
        raise SettingsError("Download the speaker model before turning this on.")


def _change(name: str, value: Any, root: Path) -> Change:
    if name in ("remove_names", "web_remove_names"):
        return Change("privacy", name, value)
    if name in ("mark_speakers", "speakers"):
        if name == "speakers" and value:
            _require_speaker_model(root)
        return Change("transcription", name, value)
    if name in SWITCHES:
        if not isinstance(value, bool):
            raise SettingsError("say yes or no")
        return Change(SWITCHES[name], "enabled", value)
    if not isinstance(value, str):
        raise SettingsError(f"'{name}' must be text")
    value = value.strip()
    if name == "terms":
        try:
            entries = checked_terms([line.strip() for line in value.splitlines() if line.strip()])
        except ValueError as error:
            raise SettingsError(str(error)) from None
        return Change("transcription", name, list(entries) or None)
    if name == "call_start":
        if value not in call_programs.START:
            raise SettingsError("Choose what happens when a call starts.")
        return Change("recording", name, value)
    if name == "call_end":
        if value not in CALL_END_MODES:
            raise SettingsError("Choose what happens when a call ends.")
        return Change("recording", "call_end", value)
    if name == "model":
        if not WHISPER_MODEL_PATTERN.fullmatch(value):
            raise SettingsError("the speech model must be a plain name such as \"small\"")
        return Change("transcription", "model", value)
    if name == "language":
        if value and not LANGUAGE_PATTERN.fullmatch(value):
            raise SettingsError("the language must be a code such as \"de\", or empty to detect it")
        return Change("transcription", "language", value or None)
    if name == "device":
        if value not in DEVICES:
            raise SettingsError("choose the graphics card, the processor, or automatic")
        return Change("transcription", "device", value)
    return Change("obsidian", "inbox", _folder(value, root))


def _folder(text: str, root: Path) -> str | None:
    if not text:
        return None
    path = Path(text).expanduser()
    if len(text) > MAX_PATH_CHARS or not path.is_absolute() or not path.is_dir():
        raise SettingsError("the folder for notes does not exist; give its full path")
    for name in ("window", "page-window"):
        folder = root / name
        if path.is_relative_to(folder.absolute()) or path.resolve().is_relative_to(folder.resolve()):
            raise SettingsError("choose a notes folder outside the program's window and page-window folders")
    return str(path)


# ----- writing the file ----------------------------------------------------------------

def save(runtime_root: Path, changes: list[Change]) -> Config:
    """Write the changes into the settings file and return the settings as they now load."""
    path = config_path(runtime_root)
    try:
        before = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        before = NEW_FILE_HEADER
    after = apply(before, changes)
    config = _checked(runtime_root, after, changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, after)
    return config


def create(runtime_root: Path, changes: list[Change]) -> bool:
    """Write a new settings file with these changes. False, and nothing is written, if
    there is a settings file already, also one that appeared a moment ago."""
    path = config_path(runtime_root)
    text = apply(NEW_FILE_HEADER, changes)
    _checked(runtime_root, text, changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_new_text(path, text)


def _checked(runtime_root: Path, text: str, changes: list[Change]) -> Config:
    try:
        data = tomllib.loads(text)
        config = _from_dict(runtime_root, data)
    except (tomllib.TOMLDecodeError, ValueError, TypeError) as error:
        raise SettingsError(f"these settings do not fit together: {error}") from None
    except AttributeError:  # a section that is a value, such as: obsidian = "C:/Notes"
        raise SettingsError("the settings file has a mistake: a name that should be a "
                            "section in square brackets is written as a value. Open the "
                            "file and correct it.") from None
    for change in changes:
        section = data.get(change.section, {})
        found = section.get(change.key) if isinstance(section, dict) else object()
        if found != change.value:
            raise SettingsError(_BY_HAND)
        if change.section == "transcription" and change.key == "speakers" and found:
            _require_speaker_model(runtime_root)
        if change.section == "obsidian" and change.key == "inbox" and found:
            _folder(found, runtime_root)
    return config


def apply(text: str, changes: list[Change]) -> str:
    """The text of a settings file with the changes made, everything else untouched."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    for change in changes:
        lines = _apply_one(lines, change)
    return newline.join(lines) + newline


def _apply_one(lines: list[str], change: Change) -> list[str]:
    start, end = _section(lines, change.section)
    if start is None:
        if change.value is None:
            return lines
        gap = [""] if lines and lines[-1].strip() else []
        return [*lines, *gap, f"[{change.section}]", _line(change)]
    for index in range(start, end):
        if _is_key(lines[index], change.key):
            return _replace(lines, index, change)
    if change.value is None:
        return lines
    last = max((i for i in range(start, end) if lines[i].strip()), default=start - 1)
    return [*lines[:last + 1], _line(change), *lines[last + 1:]]


def _section(lines: list[str], name: str) -> tuple[int | None, int]:
    """The lines between a section's header and the next header."""
    start = None
    for index, line in enumerate(lines):
        if not ANY_HEADER.match(line):
            continue
        if start is not None:
            return start, index
        match = HEADER.fullmatch(line)
        if match and match[1].strip("\"'") == name:
            start = index + 1
    return start, len(lines)


def _is_key(line: str, key: str) -> bool:
    return re.match(rf"\s*(?:{re.escape(key)}|\"{re.escape(key)}\"|'{re.escape(key)}')\s*=", line) is not None


def _replace(lines: list[str], index: int, change: Change) -> list[str]:
    old = lines[index]
    comment = _comment_of(old, change.key)
    if comment is None:  # a value over several lines, or something this cannot read
        raise SettingsError(_BY_HAND)
    if change.value is None:
        return [*lines[:index], *lines[index + 1:]]
    indent = old[:len(old) - len(old.lstrip())]
    new = indent + _line(change) + (f"  {comment}" if comment else "")
    return [*lines[:index], new, *lines[index + 1:]]


def _comment_of(line: str, key: str) -> str | None:
    """The comment at the end of a one-line setting, "" without one, None if it is not one line."""
    if not _parses_alone(line, key):
        return None
    for position, character in enumerate(line):
        # A # inside a text value leaves the part before it unfinished, so it does not parse.
        if character == "#" and _parses_alone(line[:position], key):
            return line[position:].rstrip()
    return ""


def _parses_alone(text: str, key: str) -> bool:
    try:
        return list(tomllib.loads(text)) == [key]
    except tomllib.TOMLDecodeError:
        return False


def _line(change: Change) -> str:
    value = change.value
    if isinstance(value, bool):
        written = "true" if value else "false"
    elif isinstance(value, int):
        written = str(value)
    else:
        written = json.dumps(value, ensure_ascii=False)  # also a valid TOML basic string
    return f"{change.key} = {written}"


_BY_HAND = ("this setting is written in the settings file in a way the page cannot change; "
            "open the file and change it there")
