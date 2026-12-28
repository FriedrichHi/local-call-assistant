"""Direct HTTPS only. The reader never touches files or program state."""
from __future__ import annotations

import http.client
import queue
import ssl
import threading
import time
from collections.abc import Iterator
from urllib.parse import urljoin, urlsplit

HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"})
CHUNK = 64 * 1024
POLL = 0.05


def remaining(deadline: float, stop: threading.Event) -> float:
    left = deadline - time.monotonic()
    if left <= 0 or stop.is_set():
        raise TimeoutError
    return left


class Transport:
    def __init__(self, hosts: frozenset[str] = HOSTS):
        self.hosts = hosts

    def _read(self, url: str, limit: int, deadline: float, stop: threading.Event,
              tags: set[str]) -> Iterator[bytes]:
        # A fresh context, including no TLS key log from SSLKEYLOGFILE.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        original = urlsplit(url).path
        for hop in range(6):
            parts = urlsplit(url)
            if (parts.scheme != "https" or parts.hostname not in self.hosts
                    or parts.netloc.lower() not in (parts.hostname, f"{parts.hostname}:443")
                    or "\\" in url or not url.isprintable()):
                raise ValueError
            if parts.hostname == "github.com" and "/releases/download/" in parts.path:
                tag, _, file = parts.path.partition("/releases/download/")[2].partition("/")
                if file != original.rsplit("/", 1)[-1] or (
                        "/releases/download/" in original and parts.path != original):
                    raise ValueError
                tags.add(tag)
            connection = http.client.HTTPSConnection(parts.hostname, 443, context=context,
                                                     timeout=remaining(deadline, stop))
            try:
                connection.connect()
                remaining(deadline, stop)
                target = parts.path or "/"
                if parts.query:
                    target += "?" + parts.query
                connection.request("GET", target, headers={"User-Agent": "LocalCallAssistant"})
                with connection.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308):
                        locations = response.headers.get_all("Location", [])
                        if len(locations) != 1 or not locations[0] or hop == 5:
                            raise ValueError
                        url = urljoin(url, locations[0])
                        continue
                    if response.status != 200 or response.length is not None and response.length > limit:
                        raise ValueError
                    while True:
                        remaining(deadline, stop)
                        block = response.read1(min(CHUNK, limit + 1))
                        if not block:
                            if response.length:
                                raise ValueError
                            return
                        limit -= len(block)
                        if limit < 0:
                            raise ValueError
                        yield block
            finally:
                connection.close()

    def stream(self, url: str, limit: int, deadline: float, stop: threading.Event,
               tags: set[str] | None = None) -> Iterator[bytes]:
        # Socket timeouts alone cannot bound DNS or a slow drip of header bytes.
        blocks: queue.Queue[bytes | None] = queue.Queue(2)
        abandoned = threading.Event()

        def put(block: bytes | None) -> None:
            while True:
                remaining(deadline, stop)
                if abandoned.is_set():
                    raise TimeoutError
                try:
                    blocks.put(block, timeout=POLL)
                    return
                except queue.Full:
                    continue

        def read() -> None:
            try:
                for block in self._read(url, limit, deadline, stop, tags if tags is not None else set()):
                    put(block)
                put(b"")
            except Exception:
                # Neither the redirect address nor exception details may escape.
                try:
                    put(None)
                except TimeoutError:
                    return

        threading.Thread(target=read, daemon=True).start()
        try:
            while True:
                try:
                    block = blocks.get(timeout=min(POLL, remaining(deadline, stop)))
                except queue.Empty:
                    continue
                remaining(deadline, stop)
                if block is None:
                    raise ValueError
                if not block:
                    return
                yield block
        finally:
            abandoned.set()
