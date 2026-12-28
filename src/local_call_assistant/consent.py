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

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from local_call_assistant.config import Config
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
        return {"state": str(self.state), "at": self.at, "remark": self.remark,
                "audio_sha256": list(self.audio_sha256), "summary": self.summary,
                "live_help": str(self.live_help), "live_help_note": self.live_help_note,
                "live_help_at": self.live_help_at, "audio_destination": self.audio_destination,
                "summary_destination": self.summary_destination,
                "note_destination": self.note_destination}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Consent:
        return cls(state=ConsentState(data["state"]), at=str(data["at"]),
                   remark=str(data.get("remark", "")),
                   audio_sha256=tuple(str(s) for s in data.get("audio_sha256", [])),
                   summary=data.get("summary") is True,
                   live_help=_live_help(data.get("live_help")),
                   live_help_note=str(data.get("live_help_note", "")),
                   live_help_at=str(data.get("live_help_at", "")),
                   audio_destination=data.get("audio_destination", ""),
                   summary_destination=data.get("summary_destination", ""),
                   note_destination=data.get("note_destination", ""))


def _live_help(value: Any) -> LiveHelp:
    """Anything but a known yes reads as off."""
    try:
        return LiveHelp(value)
    except ValueError:
        return LiveHelp.OFF


def confirmed_now(state: ConsentState, remark: str = "", *, summary: bool = False,
                  config: Config | None = None) -> Consent:
    """A fresh confirmation. Callers must have asked the user for it just now."""
    if state not in CONFIRMED_STATES:
        raise ConsentError(f"{state} is not a confirmation")
    return Consent(state=state, at=utc_now(), remark=clean_remark(remark), summary=summary,
                   audio_destination=config.audio_destination if config else "",
                   summary_destination=config.summary_recipient if config and summary else "",
                   note_destination=config.note_destination if config else "")


def clean_remark(remark: str) -> str:
    return " ".join(remark.split())[:MAX_REMARK_CHARS]
