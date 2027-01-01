"""Configuration: an optional TOML file in the runtime root, with safe defaults.

Everything that sends data off the machine is disabled until configured.
Secrets are never stored in the file: the Hermes key is read from the
environment variable the file names.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from local_call_assistant import call_programs

if TYPE_CHECKING:
    from local_call_assistant.consent import Consent

APP_DIR_NAME = "local-call-assistant"
CONFIG_FILE_NAME = "config.toml"
HOME_ENV = "LCA_HOME"
CONFIG_ENV = "LCA_CONFIG"
MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,99}")
WHISPER_MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
LANGUAGE_PATTERN = re.compile(r"[a-z]{2,3}")
SSH_HOST_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,252}")
REMOTE_EXECUTABLE_PATTERN = re.compile(r"/[A-Za-z0-9_./+-]{1,500}")
MAX_HOMESERVER_TIMEOUT_SECONDS = 24 * 3600
COMPUTE_TYPES = frozenset({"default", "auto", "int8", "int8_float32", "int8_float16",
                           "int8_bfloat16", "int16", "float16", "bfloat16", "float32"})


MAX_TERMS = 40
MAX_TERM_CHARS = 60


def checked_terms(entries: object) -> tuple[str, ...]:
    if not isinstance(entries, (tuple, list)) or len(entries) > MAX_TERMS:
        raise ValueError(f"Enter up to {MAX_TERMS} names and terms.")
    if any(not isinstance(word, str) or not word.strip() or not word.isprintable()
           or len(word) > MAX_TERM_CHARS for word in entries):
        raise ValueError(f"Use one name or term per line, up to {MAX_TERM_CHARS} characters.")
    return tuple(entries)


@dataclass(frozen=True)
class TranscriptionConfig:
    enabled: bool = False
    model: str = "small"
    device: str = "auto"  # "auto" tries CUDA, then falls back to CPU
    compute_type: str = "default"
    cpu_compute_type: str = "int8"
    language: str | None = None
    mark_speakers: bool = False
    terms: tuple[str, ...] = field(default=(), repr=False)
    speakers: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "terms", checked_terms(self.terms))
        if type(self.speakers) is not bool:
            raise ValueError("[transcription] speakers must be true or false")
        if type(self.mark_speakers) is not bool:
            raise ValueError("[transcription] mark_speakers must be true or false")


@dataclass(frozen=True)
class HermesConfig:
    enabled: bool = False
    base_url: str = ""
    api_key_env: str = "LCA_HERMES_API_KEY"
    model: str = "hermes-agent"
    timeout_seconds: float = 300.0


@dataclass(frozen=True)
class ClaudeConfig:
    enabled: bool = False
    command: tuple[str, ...] = ("claude",)
    model: str | None = None  # None = the CLI's default model
    timeout_seconds: float = 600.0


@dataclass(frozen=True)
class HomeserverConfig:
    """Transcribe on another machine over SSH instead of locally (off by default)."""
    enabled: bool = False
    host: str = ""             # an SSH host or alias from the user's ssh config
    ssh_command: str = "ssh"   # one executable name or path, no arguments
    remote_command: str = ""   # absolute path of lca on the server
    timeout_seconds: float = 3600.0


@dataclass(frozen=True)
class PageConfig:
    """The local page (``lca serve``). It always listens on this machine only."""
    port: int = 8377
    # The https address of a private-network proxy in front of it, for a phone.
    public_origin: str | None = None


@dataclass(frozen=True)
class LiveConfig:
    """A draft transcript on the page while recording (off by default). Nothing leaves the
    computer and nothing is stored: the recording is still transcribed properly afterwards."""
    enabled: bool = False
    model: str = "small"
    window_seconds: float = 20.0
    step_seconds: float = 3.0


@dataclass(frozen=True)
class LiveHelpConfig:
    """The package for a call: searchable pages and tickets, read through the never-list.

    Off by default. The rule's settings file is on this computer only (format in
    docs/live-help-rule.md). The Plane key is read from an environment variable, never from
    a file in the runtime folder.
    """
    enabled: bool = False
    rule_file: Path | None = None  # default: live-help.toml in the runtime folder
    plane_origin: str | None = None  # for example "https://api.plane.so"
    plane_workspace: str | None = None  # the workspace slug
    plane_key_env: str = "PLANE_API_KEY"
    plane_comments: bool = True
    # Each Plane project key with its id, so the workspace's list of projects is never read.
    plane_projects: dict[str, str] = field(default_factory=dict)
    # Cards and web search through the Claude program of [claude] command, signed in with the
    # user's plan (decided 25 December 2026). Only while the call's live-help answer is a yes.
    card_model: str = "sonnet"
    card_timeout_seconds: float = 30.0
    web_timeout_seconds: float = 60.0


@dataclass(frozen=True)
class ObsidianConfig:
    inbox: Path | None = None


CALL_END_MODES = call_programs.END


@dataclass(frozen=True)
class PrivacyConfig:
    remove_names: bool = True
    web_remove_names: bool = True


def _privacy_from(section: dict[str, Any]) -> PrivacyConfig:
    if (not isinstance(section, dict) or set(section) - {"remove_names", "web_remove_names"}
            or any(type(value) is not bool for value in section.values())):
        raise ValueError("[privacy] remove_names and web_remove_names must be true or false")
    return PrivacyConfig(**section)


@dataclass(frozen=True)
class Config:
    runtime_root: Path
    max_attempts: int = 3
    ingest_min_age_seconds: float = 60.0
    transcription: TranscriptionConfig = field(default_factory=TranscriptionConfig)
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    hermes: HermesConfig = field(default_factory=HermesConfig)
    homeserver: HomeserverConfig = field(default_factory=HomeserverConfig)
    obsidian: ObsidianConfig = field(default_factory=ObsidianConfig)
    page: PageConfig = field(default_factory=PageConfig)
    live: LiveConfig = field(default_factory=LiveConfig)
    live_help: LiveHelpConfig = field(default_factory=LiveHelpConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    _from_file: bool = field(default=False, compare=False, repr=False)
    call_end: str = "auto"
    call_start: str = "off"
    programs: dict[str, call_programs.Rule] = field(default_factory=dict)

    @property
    def audio_destination(self) -> str:
        return f"SSH {self.homeserver.host}" if self.homeserver.enabled else "local"

    @property
    def summary_destination(self) -> str:
        if self.hermes.enabled:
            return f"Hermes at {urlsplit(self.hermes.base_url).hostname}"
        return self.summaries_by or ""

    @property
    def summary_recipient(self) -> str:
        # Bind the endpoint or command without copying private arguments into consent files.
        if not self.summaries_by:
            return ""
        target = self.hermes.base_url if self.hermes.enabled else repr(self.claude.command)
        return self.summaries_by + ":" + hashlib.sha256(target.encode()).hexdigest()

    @property
    def note_destination(self) -> str:
        return str(self.obsidian.inbox.resolve()) if self.obsidian.inbox else ""

    @property
    def summaries_by(self) -> str | None:
        """The service that writes summaries, if one is switched on."""
        if self.claude.enabled:
            return "Claude"
        return "Hermes" if self.hermes.enabled else None


def destinations_id(job_id: str, audio: str, note: str, summary: str, consent: Consent | None) -> str:
    """Lets a yes on the page name what it was given for, without the folder's path."""
    fields = (job_id, audio, note, summary, consent.revision if consent else "")
    return hashlib.sha256("\0".join(fields).encode()).hexdigest()


def _require_bool(section: dict[str, Any], name: str) -> None:
    # Fail closed: "false" (a string) must not count as enabled.
    if "enabled" in section and not isinstance(section["enabled"], bool):
        raise ValueError(f"[{name}] enabled must be true or false")


def _claude_from(section: dict[str, Any]) -> ClaudeConfig:
    unknown = set(section) - {"enabled", "command", "model", "timeout_seconds"}
    if unknown:
        raise ValueError(f"unknown [claude] settings: {', '.join(sorted(unknown))}")
    command = section.get("command", ["claude"])
    if (not isinstance(command, list) or not command
            or not all(isinstance(part, str) and part for part in command)):
        raise ValueError("[claude] command must be a non-empty list of strings")
    if any(part.startswith("-") for part in command):
        raise ValueError("[claude] command must not contain options; they could undo the isolation")
    model = section.get("model")
    if model is not None and (not isinstance(model, str) or not MODEL_PATTERN.fullmatch(model)):
        raise ValueError("[claude] model must be a model name such as \"sonnet\"")
    timeout = _positive_number(section.get("timeout_seconds", ClaudeConfig.timeout_seconds),
                               "[claude] timeout_seconds")
    return ClaudeConfig(enabled=section.get("enabled", False), command=tuple(command),
                        model=model, timeout_seconds=timeout)


def _positive_number(value: Any, label: str) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0):
        raise ValueError(f"{label} must be a positive number")
    return float(value)


def _homeserver_from(section: dict[str, Any], transcription: TranscriptionConfig) -> HomeserverConfig:
    unknown = set(section) - {"enabled", "host", "ssh_command", "remote_command", "timeout_seconds"}
    if unknown:
        raise ValueError(f"unknown [homeserver] settings: {', '.join(sorted(unknown))}")
    config = HomeserverConfig(
        enabled=section.get("enabled", False), host=section.get("host", ""),
        ssh_command=section.get("ssh_command", "ssh"),
        remote_command=section.get("remote_command", ""),
        timeout_seconds=_positive_number(section.get("timeout_seconds", 3600.0),
                                         "[homeserver] timeout_seconds"))
    if config.timeout_seconds > MAX_HOMESERVER_TIMEOUT_SECONDS:
        raise ValueError("[homeserver] timeout_seconds must be at most one day")
    if not config.enabled:
        return config
    if not isinstance(config.host, str) or not SSH_HOST_PATTERN.fullmatch(config.host):
        raise ValueError("[homeserver] host must be an SSH host name or alias")
    ssh = config.ssh_command
    # One executable: a bare name, or an absolute path (which may contain spaces).
    if (not isinstance(ssh, str) or not ssh or ssh.startswith("-")
            or (any(c.isspace() for c in ssh) and not Path(ssh).is_absolute())):
        raise ValueError("[homeserver] ssh_command must be one executable, without arguments")
    remote = config.remote_command
    if (not isinstance(remote, str) or not REMOTE_EXECUTABLE_PATTERN.fullmatch(remote)
            or ".." in remote.split("/")):
        raise ValueError("[homeserver] remote_command must be the absolute path of lca on the server")
    if not transcription.enabled:
        raise ValueError("[homeserver] needs [transcription] enabled = true")
    _check_remote_transcription(transcription)
    return config


def _live_from(section: dict[str, Any]) -> LiveConfig:
    unknown = set(section) - {"enabled", "model", "window_seconds", "step_seconds"}
    if unknown:
        raise ValueError(f"unknown [live] settings: {', '.join(sorted(unknown))}")
    _require_bool(section, "live")
    model = section.get("model", LiveConfig.model)
    if not isinstance(model, str) or not WHISPER_MODEL_PATTERN.fullmatch(model):
        raise ValueError("[live] model must be a plain model name such as \"small\"")
    window = _positive_number(section.get("window_seconds", LiveConfig.window_seconds),
                              "[live] window_seconds")
    step = _positive_number(section.get("step_seconds", LiveConfig.step_seconds),
                            "[live] step_seconds")
    if not 5 <= window <= 60 or not 1 <= step <= window:
        raise ValueError("[live] window_seconds must be 5 to 60, step_seconds 1 to the window")
    return LiveConfig(enabled=section.get("enabled", False), model=model,
                      window_seconds=window, step_seconds=step)


LIVE_HELP_RULE_FILE = "live-help.toml"
ENV_NAME_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
WORKSPACE_SLUG_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
PROJECT_KEY_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]{0,9}")
PROJECT_ID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _live_help_from(root: Path, section: dict[str, Any]) -> LiveHelpConfig:
    unknown = set(section) - {"enabled", "rule_file", "plane_origin", "plane_workspace",
                              "plane_key_env", "plane_comments", "plane_projects",
                              "card_model", "card_timeout_seconds", "web_timeout_seconds"}
    if unknown:
        raise ValueError(f"unknown [live_help] settings: {', '.join(sorted(unknown))}")
    _require_bool(section, "live_help")
    rule_file = section.get("rule_file")
    if rule_file is not None and (not isinstance(rule_file, str) or not rule_file.strip()):
        raise ValueError("[live_help] rule_file must be a path")
    origin, workspace = section.get("plane_origin"), section.get("plane_workspace")
    if (origin is None) != (workspace is None):
        raise ValueError("[live_help] needs both plane_origin and plane_workspace, or neither")
    if origin is not None and (not isinstance(origin, str) or not _is_https_origin(origin)):
        raise ValueError("[live_help] plane_origin must look like \"https://api.plane.so\"")
    if workspace is not None and (not isinstance(workspace, str)
                                  or not WORKSPACE_SLUG_PATTERN.fullmatch(workspace)):
        raise ValueError("[live_help] plane_workspace must be the workspace slug, such as \"my-workspace\"")
    key_env = section.get("plane_key_env", LiveHelpConfig.plane_key_env)
    if not isinstance(key_env, str) or not ENV_NAME_PATTERN.fullmatch(key_env):
        raise ValueError("[live_help] plane_key_env must be the name of an environment variable")
    comments = section.get("plane_comments", True)
    if not isinstance(comments, bool):
        raise ValueError("[live_help] plane_comments must be true or false")
    projects = section.get("plane_projects", {})
    if not isinstance(projects, dict) or not all(
            isinstance(k, str) and PROJECT_KEY_PATTERN.fullmatch(k)
            and isinstance(v, str) and PROJECT_ID_PATTERN.fullmatch(v)
            for k, v in projects.items()):
        raise ValueError("[live_help] plane_projects maps project keys such as NOR to their "
                         "Plane ids (lower-case UUIDs)")
    return LiveHelpConfig(
        enabled=section.get("enabled", False),
        rule_file=Path(rule_file).expanduser() if rule_file else root / LIVE_HELP_RULE_FILE,
        plane_origin=origin, plane_workspace=workspace, plane_key_env=key_env,
        plane_comments=comments, plane_projects=dict(projects),
        card_model=_card_model(section.get("card_model", LiveHelpConfig.card_model)),
        card_timeout_seconds=_short_timeout(section.get("card_timeout_seconds", 30.0),
                                            "card_timeout_seconds"),
        web_timeout_seconds=_short_timeout(section.get("web_timeout_seconds", 60.0),
                                           "web_timeout_seconds"))


def _card_model(value: Any) -> str:
    if not isinstance(value, str) or not MODEL_PATTERN.fullmatch(value):
        raise ValueError("[live_help] card_model must be a model name such as \"sonnet\"")
    return value


def _short_timeout(value: Any, name: str) -> float:
    seconds = _positive_number(value, f"[live_help] {name}")
    if seconds > 300:
        raise ValueError(f"[live_help] {name} must be at most 300 seconds")
    return seconds


def _page_from(section: dict[str, Any]) -> PageConfig:
    unknown = set(section) - {"port", "public_origin"}
    if unknown:
        raise ValueError(f"unknown [page] settings: {', '.join(sorted(unknown))}")
    port = section.get("port", PageConfig.port)
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("[page] port must be a number from 1024 to 65535")
    origin = section.get("public_origin")
    if origin is not None and (not isinstance(origin, str) or not _is_https_origin(origin)):
        raise ValueError("[page] public_origin must look like \"https://name.example\", "
                         "in lower case and without a path")
    return PageConfig(port=port, public_origin=origin)


def _is_https_origin(text: str) -> bool:
    return (re.fullmatch(r"https://[a-z0-9.-]+(:[0-9]{1,5})?", text) is not None
            and not text.endswith(":443") and bool(urlsplit(text).hostname))


def _check_remote_transcription(transcription: TranscriptionConfig) -> None:
    # The server accepts plain model names only: no local paths or repository IDs.
    if not WHISPER_MODEL_PATTERN.fullmatch(str(transcription.model)):
        raise ValueError("with [homeserver], [transcription] model must be a plain name such as \"small\"")
    if transcription.language is not None and not LANGUAGE_PATTERN.fullmatch(str(transcription.language)):
        raise ValueError("[transcription] language must be a code such as \"de\"")
    if transcription.cpu_compute_type not in COMPUTE_TYPES:
        raise ValueError("[transcription] cpu_compute_type is not a known compute type")


def default_runtime_root() -> Path:
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME


def config_path(runtime_root: Path) -> Path:
    override = os.environ.get(CONFIG_ENV)
    return Path(override) if override else runtime_root / CONFIG_FILE_NAME


def load_config(runtime_root: Path | None = None) -> Config:
    root = runtime_root or default_runtime_root()
    path = config_path(root)
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as stream:
            data = tomllib.load(stream)
        return replace(_from_dict(root, data), _from_file=True)
    return _from_dict(root, data)


def current_privacy(config: Config) -> PrivacyConfig:
    """File edits can tighten the running settings before the next restart."""
    if config.privacy.remove_names and config.privacy.web_remove_names:
        return config.privacy
    try:
        if not config._from_file and not config_path(config.runtime_root).exists():
            return config.privacy
        with config_path(config.runtime_root).open("rb") as stream:
            saved = _privacy_from(tomllib.load(stream).get("privacy", {}))
    except (OSError, ValueError, TypeError, AttributeError):
        return PrivacyConfig()
    return PrivacyConfig(config.privacy.remove_names or saved.remove_names,
                         config.privacy.web_remove_names or saved.web_remove_names)


def _from_dict(root: Path, data: dict[str, Any]) -> Config:
    recording = data.get("recording", {})
    if not isinstance(recording, dict) or recording.get("call_end", Config.call_end) not in CALL_END_MODES:
        raise ValueError("[recording] call_end must be auto, ask or off")
    if recording.get("call_start", Config.call_start) not in call_programs.START:
        raise ValueError("[recording] call_start must be off or ask")
    obsidian = data.get("obsidian", {})
    inbox = obsidian.get("inbox")
    max_attempts = int(data.get("max_attempts", 3))
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    for section in ("transcription", "claude", "hermes", "homeserver"):
        _require_bool(data.get(section, {}), section)
    claude, hermes = _claude_from(data.get("claude", {})), HermesConfig(**data.get("hermes", {}))
    if claude.enabled and hermes.enabled:
        raise ValueError("enable either [claude] or [hermes] for analysis, not both")
    transcription = TranscriptionConfig(**data.get("transcription", {}))
    homeserver = _homeserver_from(data.get("homeserver", {}), transcription)
    return Config(
        runtime_root=root,
        privacy=_privacy_from(data.get("privacy", {})),
        call_start=recording.get("call_start", Config.call_start),
        programs=call_programs.parse(recording.get("programs", [])),
        call_end=recording.get("call_end", Config.call_end),
        max_attempts=max_attempts,
        ingest_min_age_seconds=float(data.get("ingest_min_age_seconds", 60.0)),
        transcription=transcription,
        claude=claude,
        hermes=hermes,
        homeserver=homeserver,
        obsidian=ObsidianConfig(inbox=Path(inbox).expanduser() if inbox else None),
        page=_page_from(data.get("page", {})),
        live=_live_from(data.get("live", {})),
        live_help=_live_help_from(root, data.get("live_help", {})),
    )
