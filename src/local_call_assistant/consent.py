"""Consent: may this recording be kept and processed?

Each job has its own small file, ``consent/<job id>.json``, separate from the
manifest. A process working on a job holds its manifest in memory and writes it
back later, so a withdrawal stored there would be lost. No file, or a file that
cannot be read, means consent is not confirmed.

``withdrawn`` and ``deleted`` are marks: they are written first and the clean-up
follows (see storage/consent_store.py and storage/cleanup.py). ``deleted`` is
final and keeps the checksums of the removed audio, so the same file is not
imported again by accident. ``summary: false`` on a confirmed job works the same
way for its summary alone.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from local_call_assistant.config import Config, current_privacy
from local_call_assistant.models import utc_now

MAX_REMARK_CHARS = 200


class ConsentState(StrEnum):
    EVERYONE_AGREED = "everyone-agreed"  # everyone who can be heard agreed
    ONLY_ME = "only-me"                  # nobody else can be heard
    WITHDRAWN = "withdrawn"
    DELETED = "deleted"


CONFIRMED_STATES = frozenset({ConsentState.EVERYONE_AGREED, ConsentState.ONLY_ME})


class LiveHelp(StrEnum):
    """May live help send text of this call to Claude? Off for every new call."""

    OFF = "off"
    ASKED = "asked"      # everyone agreed when asked during this call
    ALREADY = "already"  # the user already has everyone's consent, by email or said before


LIVE_HELP_ON = frozenset({LiveHelp.ASKED, LiveHelp.ALREADY})


class ConsentError(ValueError):
    """Something was asked for that the recorded consent does not allow."""


@dataclass(frozen=True)
class Consent:
    state: ConsentState
    at: str
    remark: str = ""
    audio_sha256: tuple[str, ...] = ()  # only for DELETED
    # May the cleaned text of this recording go to the analysis service? Off unless
    # the user was asked, so a service that is switched on later gets nothing old.
    summary: bool = False
    # Live help is its own answer, for this call only. Off unless the user picked a yes.
    live_help: LiveHelp = LiveHelp.OFF
    live_help_note: str = ""
    live_help_at: str = ""
    audio_destination: str = ""
    summary_destination: str = ""
    note_destination: str = ""
    # Only a literal false permits keeping names. Never persist the package identity.
    call_remove_names: bool = True
    summary_remove_names: bool = True
    live_help_remove_names: bool = True
    web_remove_names: bool = True
    call_follows_default: bool = True

    revision: str = field(default="", compare=False)

    def call_filter(self, default: bool) -> bool:
        return self.call_remove_names or (self.call_follows_default and default)

    def summary_filter(self, default: bool) -> bool:
        return self.call_filter(default) or (self.summary and self.summary_remove_names)

    def needs_confirmation(self, config: Config, stage: str) -> bool:
        if stage == "transcription":
            return config.homeserver.enabled and self.audio_destination != config.audio_destination
        if stage == "analysis":
            return bool(self.summary and config.summaries_by
                        and self.summary_destination != config.summary_recipient)
        return bool(config.obsidian.inbox and self.note_destination != config.note_destination)


    @property
    def confirmed(self) -> bool:
        return self.state in CONFIRMED_STATES

    @property
    def live_help_allowed(self) -> bool:
        return self.confirmed and self.live_help in LIVE_HELP_ON

    def to_dict(self) -> dict[str, Any]:
        return {"revision": self.revision, "destinations_checked": True,
                "state": str(self.state), "at": self.at, "remark": self.remark,
                "audio_sha256": list(self.audio_sha256), "summary": self.summary,
                "live_help": str(self.live_help), "live_help_note": self.live_help_note,
                "live_help_at": self.live_help_at, "audio_destination": self.audio_destination,
                "summary_destination": self.summary_destination,
                "note_destination": self.note_destination,
                "call_remove_names": self.call_remove_names,
                "call_follows_default": self.call_follows_default,
                "summary_remove_names": self.summary_remove_names,
                "live_help_remove_names": self.live_help_remove_names,
                "web_remove_names": self.web_remove_names}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Consent:
        # Earlier small-window recordings saved configured destinations without asking.
        checked = data.get("destinations_checked") is True
        revision = data.get("revision")
        if not isinstance(revision, str) or not revision:
            revision = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return cls(revision=revision, state=ConsentState(data["state"]), at=str(data["at"]),
                   remark=str(data.get("remark", "")),
                   audio_sha256=tuple(str(s) for s in data.get("audio_sha256", [])),
                   summary=data.get("summary") is True,
                   live_help=_live_help(data.get("live_help")),
                   live_help_note=str(data.get("live_help_note", "")),
                   live_help_at=str(data.get("live_help_at", "")),
                   audio_destination=data.get("audio_destination", "") if checked else "",
                   summary_destination=data.get("summary_destination", ""),
                   note_destination=data.get("note_destination", "") if checked else "",
                   call_remove_names=data.get("call_remove_names") is not False,
                   call_follows_default=data.get("call_follows_default") is not False,
                   summary_remove_names=data.get("summary_remove_names") is not False,
                   live_help_remove_names=data.get("live_help_remove_names") is not False,
                   web_remove_names=data.get("web_remove_names") is not False)


def _live_help(value: Any) -> LiveHelp:
    """Anything but a known yes reads as off."""
    try:
        return LiveHelp(value)
    except ValueError:
        return LiveHelp.OFF


def confirmed_now(state: ConsentState, remark: str = "", *, summary: bool = False,
                  config: Config | None = None, call_remove_names: bool | None = None,
                  summary_remove_names: bool = False) -> Consent:
    """A fresh confirmation. Only pass call_remove_names for a client's own choice."""
    if state not in CONFIRMED_STATES:
        raise ConsentError(f"{state} is not a confirmation")
    follows_default = call_remove_names is None
    if follows_default:
        call = config is None or current_privacy(config).remove_names
    else:
        call = call_remove_names is not False
    return Consent(state=state, call_remove_names=call, call_follows_default=follows_default,
                   summary_remove_names=not summary or call or summary_remove_names is not False,
                   at=utc_now(), remark=clean_remark(remark), summary=summary,
                   audio_destination=config.audio_destination if config else "",
                   summary_destination=config.summary_recipient if config and summary else "",
                   note_destination=config.note_destination if config else "")


def clean_remark(remark: str) -> str:
    return " ".join(remark.split())[:MAX_REMARK_CHARS]
