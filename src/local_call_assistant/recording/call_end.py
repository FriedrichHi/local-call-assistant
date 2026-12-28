"""One recording's end notices. All times use the recorder's steady clock."""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass, field

from local_call_assistant.call_programs import Choices
from local_call_assistant.capture.session_watch import MAX_AGE, Sample

QUALIFY = 10
ABSENT = 20
CALL_NOTICE = 30
PLAYBACK_ONLY = 180
QUIET = 600
QUIET_NOTICE = 120
PAUSED = 1800
TAIL = 5


@dataclass(frozen=True)
class Notice:
    kind: str
    deadline: float | None
    token: str = field(default_factory=lambda: secrets.token_hex(16))

    def status(self, now: float) -> dict[str, object]:
        seconds = None if self.deadline is None else max(0, math.ceil(self.deadline - now))
        return {"kind": self.kind, "token": self.token, "seconds": seconds}


class CallEnd:
    def __init__(self, mode: str, now: float, choices: Choices | None = None) -> None:
        self.choices = choices
        self.mode = self.default = mode
        self.listed: set[int] = set()
        self.modes: set[str] = set()
        self.reset(now)

    def reset(self, now: float) -> None:
        self.since = now
        self.notice: Notice | None = None
        self.cut: float | None = None
        self.due = False
        self.unknown()

    def unknown(self) -> None:
        """A missing observation breaks continuity. Silence is independent."""
        self.wait_for_mic = False
        self.last: float | None = None
        self.started: dict[int, float] = {}
        self.qualified: set[int] = set()
        self.absent: float | None = None
        self.playback_since: float | None = None
        self.dismissed = False
        self.ask_only = False
        if self.notice is None or self.notice.kind in ("call", "playback"):
            self.notice = self.cut = None
            self.due = False

    def keep(self, now: float) -> None:
        if self.notice and self.notice.kind == "playback":
            # Dismiss just this stretch. Losing playback must still start the normal clocks.
            self.dismissed = True
            self.notice = None
            return
        # A returning member already earned its ten seconds. Require a fresh
        # microphone observation before letting playback count again.
        qualified = self.qualified
        self.reset(now)
        self.qualified = qualified
        self.wait_for_mic = True

    def _filter(self, sample: Sample) -> Sample:
        # Remember only decisions and temporary numbers for this recording.
        # Discard earlier unlisted evidence at the first positive match.
        if self.choices is None or not sample.mic:
            return sample
        matched = {n: self.choices.resolve(sample.owners.get(n, "")) for n in sample.mic}
        current = {n for n, rule in matched.items() if rule.enabled}
        if current and not self.listed:
            self.unknown()
            self.since = sample.at
        self.listed.update(current)
        self.modes.update(matched[n].end for n in current)
        if not self.listed:
            self.mode = "off" if self.default == "off" else "ask"
            return sample
        self.mode = next(mode for mode in ("off", "ask", "auto") if mode in self.modes)
        return Sample(sample.at, frozenset(current), sample.playing, nearby=sample.nearby)

    def _observe(self, sample: Sample) -> None:
        at = sample.at
        self.last = at
        self.started = {family: self.started.get(family, at) for family in sample.mic}
        self.qualified.update(f for f, start in self.started.items() if at - start >= QUALIFY)
        if sample.mic:
            self.wait_for_mic = False
        playing = bool(self.qualified.intersection(sample.playing))
        if playing and not sample.mic and not self.wait_for_mic:
            if self.playback_since is None:
                self.playback_since = at
        else:
            self.playback_since = None
            self.dismissed = False
        doubtful = bool(self.qualified.intersection(sample.nearby))
        if self.ask_only and not doubtful:
            self.absent = None  # need a fresh grace period after an ambiguous look
        self.ask_only = doubtful
        if self.wait_for_mic or not self.qualified or sample.mic or playing:
            # Even a new, as yet unqualified microphone could be a handover.
            if self.absent is not None:
                self.since = at  # don't replace a cancelled notice with one for earlier silence
            self.absent = None
        elif self.absent is None:
            self.absent = at

    def tick(self, now: float, sample: Sample | None, *, heard: float, paused: bool = False) -> None:
        if self.mode == "off" and not self.choices:
            return
        if paused:
            if self.mode == "off":
                return
            if now - self.since >= PAUSED and not self.notice:
                self.notice = Notice("pause", None)
            return
        if self.last is not None and now - self.last >= MAX_AGE:
            self.unknown()
        if sample is not None and sample.at >= self.since:
            if (not sample.complete or not 0 <= now - sample.at < MAX_AGE
                    or self.last is not None and sample.at <= self.last):
                self.unknown()
            else:
                self._observe(self._filter(sample))
        if self.mode == "off":
            self.notice = self.cut = None
            self.due = False
        else:
            self._decide(now, heard)

    def _decide(self, now: float, heard: float) -> None:
        automatic = self.mode == "auto" and not self.ask_only
        silent = now - max(self.since, heard) >= QUIET
        # A program can hold its speakers open for hours without a sound. Ten minutes of
        # silence on both sides count all the same.
        if self.playback_since is not None and self.last is not None and not silent:
            # Even silent playback may be a muted call. Never reserve a tail here.
            self.cut = None
            self.due = False
            if self.dismissed or self.last - self.playback_since < PLAYBACK_ONLY:
                self.notice = None
            elif not self.notice or self.notice.kind != "playback":
                self.notice = Notice("playback", None)
        elif self.absent is not None and self.last is not None:
            self.cut = self.absent + TAIL if automatic else None
            if self.last - self.absent >= ABSENT:
                self._offer("call", now, CALL_NOTICE, self.last)
                return
            # Don't let an older silence countdown preempt the new grace period.
            self.notice = None
            self.due = False
        elif silent:
            if not automatic:
                self.cut = None
            elif self.cut is None or not self.notice or self.notice.kind != "quiet":
                self.cut = now + TAIL
            self._offer("quiet", now, QUIET_NOTICE, now)
        else:
            self.notice = self.cut = None
            self.due = False

    def _offer(self, kind: str, now: float, duration: int, confirmed: float) -> None:
        automatic = self.cut is not None
        if (not self.notice or self.notice.kind != kind
                or (self.notice.deadline is not None) != automatic):
            self.notice = Notice(kind, now + duration if automatic else None)
        deadline = self.notice.deadline
        self.due = deadline is not None and confirmed >= deadline
