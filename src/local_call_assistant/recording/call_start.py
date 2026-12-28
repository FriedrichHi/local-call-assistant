"""One question per stretch of microphone use, on the watcher's steady clock."""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from local_call_assistant.call_programs import BY_FILE, Choices
from local_call_assistant.capture.session_watch import IDLE, Sample

QUALIFY = 5
REARM = 20
TIMEOUT = 60


@dataclass
class Question:
    program: str
    deadline: float
    token: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)
    closed: threading.Event = field(default_factory=threading.Event)
    claimed: bool = False
    alive: Callable[[], bool] = field(default=lambda: False, repr=False)


class CallStart:
    def __init__(self, choices: Choices) -> None:
        self.choices = choices
        self.started: dict[str, float] = {}
        self.dismissed: dict[str, float | None] = {}
        self.last = float("-inf")
        self.question: Question | None = None

    def close(self) -> None:
        if self.question:
            self.question.closed.set()
            self.question = None

    def recording(self) -> None:
        self.close()
        self.dismissed.update(dict.fromkeys(self.started))

    def observe(self, sample: Sample, recording: bool) -> Question | None:
        at = sample.at
        if not sample.complete or not 0 < at - self.last < IDLE + 1.5:
            self.close()
            self.started.clear()
            self.dismissed = dict.fromkeys(self.dismissed)
        self.last = at
        if not sample.complete:
            return None
        active = set()
        for file in sample.owners.values():
            rule = self.choices.resolve(file)
            if rule.enabled and rule.start == "ask":
                active.add(BY_FILE[file].name if file in BY_FILE else file)
        self.started = {name: self.started.get(name, at) for name in sorted(active)}
        for name, released in list(self.dismissed.items()):
            if released is not None and at - released >= REARM:
                del self.dismissed[name]
            elif name in active:
                self.dismissed[name] = None
            elif released is None:
                self.dismissed[name] = at
        if recording:
            self.recording()
            return None
        if self.question and (self.question.closed.is_set() or self.question.program not in active
                              or at >= self.question.deadline):
            self.close()
        eligible = [name for name, since in self.started.items()
                    if at - since >= QUALIFY and name not in self.dismissed]
        if not eligible:
            return None
        self.dismissed.update(dict.fromkeys(eligible))
        if self.question:
            return None
        self.question = Question(eligible[0], at + TIMEOUT)
        return self.question

    def valid(self, question: Question, now: float) -> bool:
        return (question is self.question and not question.closed.is_set() and question.alive()
                and now < question.deadline and question.program in self.started
                and 0 <= now - self.last < 2.5)

    def claim(self, question: Question, token: str, now: float) -> bool:
        if (self.valid(question, now) and not question.claimed
                and secrets.compare_digest(question.token, token)):
            question.claimed = True
            return True
        return False
