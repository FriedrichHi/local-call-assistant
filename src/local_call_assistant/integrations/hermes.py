"""Send a finished transcript to Hermes for analysis.

Uses the OpenAI-compatible ``POST /v1/chat/completions`` endpoint of the
Hermes API server. Only transcript text is sent, never audio. Analysis filters
contact details and, by default, surnames (see analysis.py). Disabled by default:
enabling it sends call content to Hermes and therefore to whichever model
provider Hermes is configured to use.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
from collections.abc import Callable
from contextlib import AbstractContextManager, closing, nullcontext
from typing import Any
from urllib.parse import SplitResult, urlsplit

from local_call_assistant.config import HermesConfig
from local_call_assistant.integrations.analysis import (
    local_names, prepare, summary_start, system_prompt, user_message, write_analysis,
)
from local_call_assistant.privacy.deidentify import NameFinder
from local_call_assistant.processing import StageContext, StageSkipped

PROVIDER = "hermes"
COMPLETIONS_PATH = "/v1/chat/completions"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class HermesError(RuntimeError):
    pass


def check_endpoint(base_url: str) -> str:
    """Require HTTPS, except plain HTTP to a loopback address. Returns the URL."""
    parts = urlsplit(base_url)
    if parts.scheme == "https" and parts.hostname:
        return base_url.rstrip("/") + COMPLETIONS_PATH
    if parts.scheme == "http" and _is_loopback(parts.hostname):
        return base_url.rstrip("/") + COMPLETIONS_PATH
    raise HermesError("Hermes base_url must use https (plain http only to localhost)")


def build_payload(config: HermesConfig, job_id: str, text: str, remove_names: bool = True) -> dict[str, Any]:
    return {
        "model": config.model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt(remove_names)},
            {"role": "user", "content": user_message(job_id, text)},
        ],
    }


def analyse(config: HermesConfig, job_id: str, text: str, *, remove_names: bool = True,
            guard: AbstractContextManager = nullcontext()) -> str:
    """Error messages are fixed texts: nothing from the server, the key or the
    transcript is ever copied into them, because they are stored in the manifest."""
    url = check_endpoint(config.base_url)
    key = _api_key(config.api_key_env)
    body = json.dumps(build_payload(config, job_id, text, remove_names)).encode("utf-8")
    target = urlsplit(url)
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}",
               "Content-Length": str(len(body)), "Connection": "close"}
    try:
        # DNS, connection and TLS may block. Prepare the headers in memory.
        with closing(_connection(target, config.timeout_seconds)) as connection:
            connection.putrequest("POST", target.path + ("?" + target.query if target.query else ""))
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.connect()
            sock = connection.sock
            if sock is None:
                raise HermesError("Hermes connection closed")
            # Only nonblocking writes under the lock. Back pressure here fails
            # the attempt without delaying a withdrawal behind network I/O.
            sock.setblocking(False)
            with guard:
                connection.endheaders()
                sent = sock.send(body[:1])
            if not sent:
                raise HermesError("Hermes connection closed")
            sock.settimeout(config.timeout_seconds)
            sock.sendall(body[sent:])
            with connection.getresponse() as response:
                if 300 <= response.status < 400:
                    raise HermesError("Hermes answered with a redirect; refusing to follow it")
                if not 200 <= response.status < 300:
                    raise HermesError(f"Hermes returned HTTP {response.status}")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
    except (http.client.HTTPException, OSError):
        raise HermesError("Hermes request failed (connection or protocol error)") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise HermesError("Hermes response too large")
    return _content_of(raw)


def analysis_handler(config: HermesConfig, names: Callable[[], NameFinder] = local_names):
    def handle(context: StageContext) -> dict[str, Any]:
        if not config.enabled:
            raise StageSkipped("Hermes analysis is disabled in the configuration")
        outgoing = prepare(context, names)
        markdown = analyse(config, context.manifest.job_id, outgoing.text,
                           remove_names=outgoing.remove_names, guard=summary_start(context, outgoing))
        return write_analysis(context, markdown, outgoing, PROVIDER, config.model)
    return handle


def _connection(target: SplitResult, timeout: float) -> http.client.HTTPConnection:
    # Direct connection, independent of system and environment proxy settings.
    kind = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
    return kind(target.hostname, target.port, timeout=timeout)


def _api_key(variable: str) -> str:
    key = os.environ.get(variable, "")
    if not key:
        raise HermesError(f"environment variable {variable} is not set")
    if any(ch in key for ch in "\r\n") or not key.isprintable():
        raise HermesError(f"environment variable {variable} contains invalid characters")
    return key


def _content_of(raw: bytes) -> str:
    try:
        content = json.loads(raw)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise HermesError("Hermes response was not a chat completion") from None
    if not isinstance(content, str) or not content.strip():
        raise HermesError("Hermes returned an empty analysis")
    return content


def _is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
