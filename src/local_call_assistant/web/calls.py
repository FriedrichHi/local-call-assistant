"""Private bridge between Windows session observations and the guarded recorder."""

from __future__ import annotations

import json
import queue
import re
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from local_call_assistant import call_programs
from local_call_assistant.capture import CaptureError
from local_call_assistant.capture.session_watch import Sample, Watcher
from local_call_assistant.desktop import recording_notice
from local_call_assistant.recording.call_start import CallStart, Question
from local_call_assistant.storage.atomic import atomic_write_text

if TYPE_CHECKING:
    from local_call_assistant.web.service import Service


class Feed:
    """The writer never waits for a pipe or a Windows operation."""

    def __init__(self, release: Callable[[], None]) -> None:
        self.cancel = threading.Event()
        self.samples: queue.Queue[Sample] = queue.Queue(maxsize=2)
        self.release = release

    def poll(self) -> Sample | None:
        try:
            return self.samples.get_nowait()
        except queue.Empty:
            return None

    def close(self) -> None:
        self.cancel.set()
        self.release()


def _valid_choice(side: str, device: object) -> bool:
    return (side in ("microphone", "computer") and isinstance(device, str)
            and re.fullmatch("[0-9a-f]{64}", device) is not None)


class Calls:
    def __init__(self, service: Service, show_page: Callable[[], None]) -> None:
        self.service, self.show_page = service, show_page
        config = service.config
        self.choices = call_programs.Choices(config.call_start, config.call_end, config.programs)
        self.start = CallStart(self.choices)
        self.seen: dict[str, str] = {}
        self.feed: Feed | None = None
        self.changed = threading.Condition()
        self.background = self.choices.watches()
        self.watcher: Watcher | None = None
        self.preferences = config.runtime_root / "sound-devices.json"
        self.device_lock = threading.Lock()
        try:
            saved = json.loads(self.preferences.read_text(encoding="utf-8"))
            self.last = ({side: device for side, device in saved.items() if _valid_choice(side, device)}
                         if isinstance(saved, dict) else {})
        except (OSError, ValueError):
            self.last = {}
        self.window_failed = False

    def remember(self, side: str, device: str) -> None:
        if not _valid_choice(side, device):
            raise ValueError
        with self.device_lock:
            if self.last.get(side) != device:
                updated = {**self.last, side: device}
                atomic_write_text(self.preferences, json.dumps(updated))
                self.last = updated

    def run(self) -> None:
        self.watcher = Watcher(self.receive, lambda: self.feed is not None,
                               lambda: self.start.question is not None, self.background)

    def close(self) -> None:
        if self.watcher:
            self.watcher.close()
        with self.changed:
            self.start.close()
            self.changed.notify_all()

    def subscribe(self) -> Feed:
        with self.changed:
            self.start.recording()
            self.feed = Feed(self._release)
            if self.watcher:
                self.watcher.wake.set()
            return self.feed

    def _release(self) -> None:
        with self.changed:
            self.feed = None
            if self.watcher and not self.background:
                self.watcher.wake.set()

    def receive(self, sample: Sample) -> None:
        with self.changed:
            for file in sample.owners.values():
                if file and file not in call_programs.SELF:
                    self.seen[file] = sample.products.get(file, "")
            question = self.start.observe(sample, self.feed is not None)
            self.changed.notify_all()
            if self.feed:
                try:
                    self.feed.samples.put_nowait(sample)
                except queue.Full:
                    # Never act on a backlog after a stall.
                    self.feed.poll()
                    self.feed.samples.put_nowait(Sample(sample.at, frozenset(), frozenset(), False))
        if question:
            threading.Thread(target=self._ask, args=(question,), daemon=True).start()

    def asking(self) -> bool:
        with self.changed:
            question = self.start.question
            return bool(question and not question.claimed and not question.closed.is_set()
                        and time.perf_counter() < question.deadline)

    def _ask(self, question: Question) -> None:
        try:
            status = self.service.recorder_status()
            if status["state"] != "idle":
                return
            chosen, names = {}, {}
            try:
                devices = self.service.devices()  # enumerate, never open a stream
            except (CaptureError, OSError):
                devices = {"microphone": [], "computer": []}
            for side in ("microphone", "computer"):
                options = devices[side]
                selected = next((d for d in options if d["id"] == self.last.get(side)), None)
                if selected is None:
                    selected = next((d for d in options if d["default"]), None)
                if selected:
                    chosen[side] = selected["id"]
                names[side] = selected["name"] if selected else "No device found"
            if question.closed.is_set():
                return

            def answer(token: str, state: str) -> str:
                return self._answer(question, token, state, status["sequence"], chosen)

            recording_notice.ask(question, names, answer)
        except Exception:
            # No device, process or pipe details in the log.
            if not question.closed.is_set():
                self.window_failed = True
        finally:
            question.closed.set()

    def _answer(self, question: Question, token: str, state: str, sequence: str,
                chosen: dict[str, str]) -> str:
        expired = "That question is no longer open."
        if state not in recording_notice.YES:
            return expired
        with self.changed:
            pressed = time.perf_counter()
            if not self.start.claim(question, token, pressed):
                return expired
            # One fresh look after the click closes the gap between polls.
            if not self.changed.wait_for(lambda: self.start.last >= pressed or question.closed.is_set(), 2.5):
                return expired

        def valid() -> bool:
            with self.changed:
                return self.feed is None and self.start.valid(question, time.perf_counter())

        if not valid():
            return expired
        if len(chosen) != 2:
            return "Choose a microphone and speakers on the page first."
        try:
            self.service.start_recording(state, "", False, chosen, sequence=sequence, question=valid)
        except (CaptureError, ValueError) as error:
            return str(error)
        except OSError:
            return "The recording file could not be opened. Check your disk and folder."
        except Exception:
            return "Could not start. Check the sound devices on the page."
        self.show_page()
        return ""
