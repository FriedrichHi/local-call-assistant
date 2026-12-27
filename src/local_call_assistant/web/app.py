"""Starts and stops the page (``lca serve``)."""

from __future__ import annotations

import errno
import signal
import sys
import webbrowser
from collections.abc import Callable
from types import FrameType

from local_call_assistant.capture import CaptureError, system_backend
from local_call_assistant.config import Config
from local_call_assistant.processing import Pipeline
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.web.auth import Gate, load_or_create_key
from local_call_assistant.web.server import LOOPBACK, PageServer
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker

PAGE_LOCK_NAME = "page.lock"


def serve(config: Config, pipeline: Pipeline, *, open_browser: bool) -> int:
    """Run the page until it is interrupted. Only one per runtime folder."""
    lock = JobLock(pipeline.spool.locks / PAGE_LOCK_NAME)
    if not lock.acquire():
        print("the page is already running for this folder", file=sys.stderr)
        return 2
    worker = Worker(config.runtime_root)
    service = Service(config, pipeline, worker)
    # A service manager stops programs with SIGTERM. Treated like Ctrl+C, so that
    # the work in progress is ended too and not left running on its own.
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        gate = Gate(load_or_create_key(config.runtime_root))
        with PageServer(config.page.port, service, gate, config.page.public_origin) as server:
            port = server.server_address[1]
            service.prepare()
            _add_recorder(service, lambda: _open_page(gate, port))
            worker.start()
            _announce(config, port)
            if open_browser:
                _open_page(gate, port)
            server.serve_forever()
        return 0
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        print(f"port {config.page.port} is used by another program; choose another one with "
              "port = ... under [page] in config.toml", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("stopped")
        return 0
    finally:
        if service.recorder is not None:
            service.recorder.close()
        worker.close()
        lock.release()


def _interrupt(signal_number: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def _add_recorder(service: Service, show_page: Callable[[], None]) -> None:
    try:
        backend = system_backend()
        # Imported here: it needs numpy and PyAV, which only recording installs.
        from local_call_assistant.recording.recorder import Recorder
    except CaptureError as error:
        service.no_recorder_reason = str(error)
        return
    except ImportError as error:
        service.no_recorder_reason = (f"The recording part is incomplete ({error.name} is missing). "
                                      'Run: pip install -e ".[recording]"')
        return
    service.recorder = Recorder(service.spool, backend, service.recording_saved, show_page,
                                live=_live_factory(service.config),
                                on_ended=service.recording_ended)


def _live_factory(config: Config) -> Callable[[], object] | None:
    """Makes a draft transcript for each recording, if [live] is switched on.

    One model serves every recording. It is loaded at the first pass, on the draft's own
    thread, so starting a recording never waits for it.
    """
    if not config.live.enabled:
        return None
    try:
        from local_call_assistant.live_help.transcript import LiveTranscript, whisper_transcriber

        t = config.transcription
        transcribe = whisper_transcriber(config.live.model, t.device, t.compute_type,
                                         t.cpu_compute_type, t.language)
    except Exception as error:  # noqa: BLE001 - not installed, or a native part is broken
        # The recorder must come up without it; the reason is shown when a recording starts.
        reason = f"the transcription part could not be loaded ({type(error).__name__})"

        def missing() -> object:
            raise RuntimeError(reason)  # the recorder shows that the live text could not start

        return missing

    def make() -> LiveTranscript:
        return LiveTranscript(transcribe, config.live.window_seconds, config.live.step_seconds)

    return make


def _announce(config: Config, port: int) -> None:
    print(f"The page is running at http://{LOOPBACK}:{port}/ (stop it with Ctrl+C).")
    if config.page.public_origin:
        print(f"For other devices: {config.page.public_origin}/")
    print("'lca page-key' shows the key to sign in with.")


def _open_page(gate: Gate, port: int) -> None:
    # The part after # is not sent to any server, and the code works once.
    webbrowser.open(f"http://{LOOPBACK}:{port}/sign-in#{gate.new_code()}")
