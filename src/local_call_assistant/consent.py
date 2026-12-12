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

from local_call_assistant.models import utc_now

MAX_REMARK_CHARS = 200


class ConsentState(StrEnum):
    EVERYONE_AGREED = "everyone-agreed"  # everyone who can be heard agreed
    ONLY_ME = "only-me"                  # nobody else can be heard
    WITHDRAWN = "withdrawn"
    DELETED = "deleted"


CONFIRMED_STATES = frozenset({ConsentState.EVERYONE_AGREED, ConsentState.ONLY_ME})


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

    @property
    def confirmed(self) -> bool:
        return self.state in CONFIRMED_STATES

    def to_dict(self) -> dict[str, Any]:
        return {"state": str(self.state), "at": self.at, "remark": self.remark,
                "audio_sha256": list(self.audio_sha256), "summary": self.summary}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Consent:
        return cls(state=ConsentState(data["state"]), at=str(data["at"]),
                   remark=str(data.get("remark", "")),
                   audio_sha256=tuple(str(s) for s in data.get("audio_sha256", [])),
                   summary=data.get("summary") is True)


def confirmed_now(state: ConsentState, remark: str = "", *, summary: bool = False) -> Consent:
    """A fresh confirmation. Callers must have asked the user for it just now."""
    if state not in CONFIRMED_STATES:
        raise ConsentError(f"{state} is not a confirmation")
    return Consent(state=state, at=utc_now(), remark=clean_remark(remark), summary=summary)


def clean_remark(remark: str) -> str:
    return " ".join(remark.split())[:MAX_REMARK_CHARS]
