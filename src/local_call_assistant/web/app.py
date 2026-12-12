"""Starts and stops the page (``lca serve``)."""

from __future__ import annotations

import errno
import signal
import sys
import webbrowser
from types import FrameType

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
    # A service manager stops programs with SIGTERM. Treated like Ctrl+C, so that
    # the work in progress is ended too and not left running on its own.
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        gate = Gate(load_or_create_key(config.runtime_root))
        service = Service(config, pipeline, worker)
        with PageServer(config.page.port, service, gate, config.page.public_origin) as server:
            service.prepare()
            worker.start()
            _announce(config, gate, server.server_address[1], open_browser)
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
        worker.close()
        lock.release()


def _interrupt(signal_number: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def _announce(config: Config, gate: Gate, port: int, open_browser: bool) -> None:
    address = f"http://{LOOPBACK}:{port}/"
    print(f"The page is running at {address} (stop it with Ctrl+C).")
    if config.page.public_origin:
        print(f"For other devices: {config.page.public_origin}/")
    print("'lca page-key' shows the key to sign in with.")
    if open_browser:
        # The part after # is not sent to any server, and the code works once.
        webbrowser.open(f"{address}sign-in#{gate.new_code()}")
