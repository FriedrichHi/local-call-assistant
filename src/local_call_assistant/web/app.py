"""Starts and stops the page (``lca serve``)."""

from __future__ import annotations

import errno
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import FrameType

from local_call_assistant.capture import CaptureError, system_backend
from local_call_assistant.config import Config
from local_call_assistant.desktop import call_background, first_start, installed, window
from local_call_assistant.processing import Pipeline
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.web.auth import Gate, load_or_create_key
from local_call_assistant.web.controls import Controls
from local_call_assistant.web.server import LOOPBACK, PageServer
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker

PAGE_LOCK_NAME = "page.lock"
ALREADY_RUNNING = 2
BEING_MAINTAINED = 6
# Windows reports a port that it keeps for something else as "access denied".
PORT_TAKEN = frozenset({errno.EADDRINUSE, errno.EACCES, getattr(errno, "WSAEACCES", errno.EACCES)})
# Starting again in place: how long the port of the round before may take to become
# free. The connections of the page that is open end a moment after that round.
SAME_PORT_SECONDS = 6.0
SAME_PORT_RETRY_SECONDS = 0.3


@dataclass
class Desktop:
    """What starting from the desktop icon changes (see desktop/starter.py).

    The page gets its own window instead of a browser tab. A port that another program
    uses is no reason to give up: any free one does, because nobody types the address.
    And the program ends by itself: with its window, with Quit, or to start again with
    new settings.
    """
    open_url: Callable[[window.Address], None]
    started: Callable[[int], None] = lambda port: None  # the page is up, on this port
    port: int | None = None  # the port of the round before, when it starts again in place
    outcome: str | None = None  # why the page ended, set when serve returns
    background: bool = False  # first launch from the Windows Run entry


def serve(config: Config, pipeline: Pipeline, *, open_browser: bool,
          desktop: Desktop | None = None) -> int:
    """Run the page until it is interrupted. Only one per runtime folder."""
    if installed.being_maintained():
        # Whoever starts it: no page comes up while the installer replaces the program.
        print("the program is being installed, updated or removed right now; start it "
              "again when that is finished", file=sys.stderr)
        return BEING_MAINTAINED
    lock = JobLock(pipeline.spool.locks / PAGE_LOCK_NAME)
    if not lock.acquire():
        print("the page is already running for this folder", file=sys.stderr)
        return ALREADY_RUNNING
    worker = Worker(config.runtime_root)
    service = Service(config, pipeline, worker)
    # The installed program before its speech parts are there (desktop/first_start.py):
    # the page asks first, and until then nothing is recorded or transcribed.
    controls = None
    setup = first_start.FirstStart.here(config)
    # A service manager stops programs with SIGTERM. Treated like Ctrl+C, so that
    # the work in progress is ended too and not left running on its own.
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        if desktop and desktop.background and setup and setup.held:
            return 0
        gate = Gate(load_or_create_key(config.runtime_root))
        with _page_server(config, service, gate, desktop) as server:
            port = server.server_address[1]
            moved = desktop is not None and desktop.port not in (None, port)
            restore = moved and window.is_open(config.runtime_root)

            def show() -> None:
                def address(*, sign_in: bool = True) -> str:
                    if not sign_in:
                        return f"http://{LOOPBACK}:{port}/"
                    return sign_in_address(port, gate.new_code())

                if desktop:
                    desktop.open_url(address)
                elif open_browser:
                    if sys.platform == "linux" and os.getenv("LCA_PAGE_WINDOW") == "1":
                        window.open_page(address, config.runtime_root)
                    else:
                        # Keep Ctrl+C and the server loop on the main thread.
                        threading.Thread(target=window.terminal, args=(address(sign_in=False), address),
                                         daemon=True).start()

            server.controls = controls = Controls(server, service, gate,
                                                  desktop=desktop is not None,
                                                  notice=_port_notice(config, port),
                                                  setup=setup)
            if desktop:
                controls.show_page = show
            service.prepare()
            if setup is not None and setup.held:
                service.no_recorder_reason = first_start.NOT_SET_UP
            else:
                _add_recorder(service, show)
            if desktop and desktop.background and not (service.calls and service.calls.watcher):
                return 0  # no recording backend, so nothing can watch for calls
            worker.start()
            controls.updates.schedule()
            _announce(config, port)
            if desktop is not None:
                desktop.started(port)
                if service.calls and service.calls.background and service.calls.watcher:
                    call_background.tray(service.calls.show_page, service.calls.watcher.cancel)
                elif config.page.public_origin is None:  # other devices use it without a window
                    controls.watch()
            if open_browser or restore:
                show()
            server.serve_forever()
        if desktop is not None:
            desktop.outcome = controls.outcome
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
        if desktop is None:
            window.close(config.runtime_root)
        if controls is not None:
            controls.updates.close()
            controls.download.cancel()
            controls.speakers.cancel()
            controls.speech.cancel()
        if service.live_help is not None:
            service.live_help.dispose("The page closed.")
        if setup is not None:
            setup.stop()  # a download in progress ends with the program
        if service.calls:
            service.calls.close()
        if service.recorder is not None:
            service.recorder.close()
        worker.close()
        lock.release()


def _interrupt(signal_number: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def _page_server(config: Config, service: Service, gate: Gate,
                 desktop: Desktop | None) -> PageServer:
    """The page on its port; from the desktop icon on another one if that port is taken.

    Starting again in place, the port of the round before comes first, and gets a moment
    to become free: the window that is open knows only that one.
    """
    ports = [config.page.port] if desktop is None else [desktop.port, config.page.port, 0]
    wanted = [port for port in dict.fromkeys(ports) if port is not None]
    for port in wanted:
        same = desktop is not None and port == desktop.port
        patient_until = time.monotonic() + (SAME_PORT_SECONDS if same else 0)
        while True:
            try:
                return PageServer(port, service, gate, config.page.public_origin)
            except OSError as error:
                if port == wanted[-1] or error.errno not in PORT_TAKEN:
                    raise
            if time.monotonic() >= patient_until:
                break
            time.sleep(SAME_PORT_RETRY_SECONDS)
    raise AssertionError("unreachable: the last port either works or raises")


def _port_notice(config: Config, port: int) -> str:
    if port == config.page.port:
        return ""
    notice = (f"Port {config.page.port} is used by another program, so this time the page "
              f"runs on port {port}.")
    if config.page.public_origin:
        notice += (" Other devices cannot reach it until that program is closed and this "
                   "one is started again.")
    return notice


def _add_recorder(service: Service, show_page: Callable[[], None]) -> None:
    try:
        backend = system_backend()
        # OpenBLAS reserves buffers per thread when numpy loads. Restore the
        # environment before starting any children, especially transcription.
        limit = "OPENBLAS_NUM_THREADS"
        temporary = limit not in os.environ
        if temporary:
            os.environ[limit] = "1"
        try:
            from local_call_assistant.recording.recorder import Recorder
        finally:
            if temporary:
                del os.environ[limit]
    except CaptureError as error:
        service.no_recorder_reason = str(error)
        return
    except ImportError as error:
        service.no_recorder_reason = (f"The recording part is incomplete ({error.name} is missing). "
                                      'Run: pip install -e ".[recording]"')
        return
    if sys.platform == "win32":
        from local_call_assistant.web.calls import Calls
        service.calls = Calls(service, show_page)
    service.recorder = Recorder(service.spool, backend, service.recording_saved, show_page,
                                watcher=service.calls.subscribe if service.calls else None,
                                choices=service.calls.choices if service.calls else None,
                                live=_live_factory(service.config),
                                on_ended=service.recording_ended, call_end=service.config.call_end)
    if service.calls:
        service.calls.run()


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


def sign_in_address(port: int, code: str) -> str:
    return f"http://{LOOPBACK}:{port}/sign-in#{code}"
