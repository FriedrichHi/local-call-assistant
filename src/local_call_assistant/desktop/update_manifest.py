"""The release format. Also copied beside the maintainer's offline signing tool."""
from __future__ import annotations

import ctypes as c
import json
import re
import sys
from pathlib import Path
from typing import Any

REPOSITORY = "FriedrichHi/local-call-assistant"
APP_ID = "6A591081-EB5E-4ACE-BDFA-9BA4D87F3440"
PUBLIC_KEY = bytes.fromhex("")
# RFC 8032 examples have published private keys. Never enable discovery with one.
EXAMPLES = {
    bytes.fromhex(key) for key in (
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
    )
}
PREFIX = b"local-call-assistant update v1\0"
MAX_MANIFEST = 16 * 1024
DIGEST = r"[0-9a-f]{64}"
FIELDS = set("format program version windows_version commit file size sha256 changes "
             "requirements_sha256 gpu_requirements_sha256 parts_megabytes gpu_megabytes".split())


def number(version: str, *, stable: bool = True) -> tuple[int, ...]:
    match = re.fullmatch(r"(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})"
                         r"(?:(a|b|rc)([1-9][0-9]?))?", version)
    if not match or stable and match[4]:
        raise ValueError
    parts = tuple(map(int, match.groups()[:3]))
    if max(parts) > 65535:
        raise ValueError
    last = 100
    if match[4]:
        if int(match[5]) > 30:
            raise ValueError
        last = {"a": 0, "b": 30, "rc": 60}[match[4]] + int(match[5])
    return (*parts, last)


def windows(version: str) -> str:
    return ".".join(map(str, number(version, stable=False)))


def filename(version: str) -> str:
    return f"LocalCallAssistant-{version}-Setup.exe"


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def parse(raw: bytes) -> dict[str, Any]:
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if type(data) is not dict or data.keys() != FIELDS:
        raise ValueError
    for field, limit in (("format", 1), ("size", 2**31 - 1),
                         ("parts_megabytes", 100_000), ("gpu_megabytes", 100_000)):
        if type(data[field]) is not int or not 1 <= data[field] <= limit:
            raise ValueError
    for field in FIELDS - {"format", "size", "parts_megabytes", "gpu_megabytes", "changes"}:
        if type(data[field]) is not str:
            raise ValueError
    version = data["version"]
    number(version)
    if (data["program"] != APP_ID or data["windows_version"] != windows(version)
            or data["file"] != filename(version) or not re.fullmatch("[0-9a-fA-F]{40}", data["commit"])
            or any(not re.fullmatch(DIGEST, data[k]) for k in FIELDS if k.endswith("sha256"))):
        raise ValueError
    lines = data["changes"]
    if type(lines) is not list or not 1 <= len(lines) <= 3:
        raise ValueError
    for line in lines:
        if type(line) is not str or not line.isprintable() or not line.strip() or len(line) > 160:
            raise ValueError
    return data


def _library() -> c.CDLL:
    if sys.platform == "win32":
        # CPython embeddable distribution, beside python.exe. No PATH search.
        library = Path(sys.executable).resolve().with_name("libcrypto-3.dll")
        if not library.exists() and library.parent.name.lower() != "python":
            # The full CPython distribution used by the signing tool and tests.
            # The installed program always requires the DLL beside its Python.
            library = Path(sys.base_prefix).resolve() / "DLLs" / library.name
        return c.CDLL(str(library))
    return c.CDLL("libcrypto.so.3")


def verify(key: bytes, message: bytes, signature: bytes) -> bool:
    if len(key) != 32 or len(signature) != 64:
        return False
    try:
        lib = _library()
        ptr, size = c.c_void_p, c.c_size_t

        def bind(name: str, result: Any, *args: Any) -> Any:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            return fn

        new = bind("EVP_PKEY_new_raw_public_key_ex", ptr, ptr, c.c_char_p, ptr, ptr, size)
        free = bind("EVP_PKEY_free", None, ptr)
        context = bind("EVP_MD_CTX_new", ptr)
        release = bind("EVP_MD_CTX_free", None, ptr)
        init = bind("EVP_DigestVerifyInit", c.c_int, ptr, ptr, ptr, ptr, ptr)
        check = bind("EVP_DigestVerify", c.c_int, ptr, ptr, size, ptr, size)
        public = new(None, b"ED25519", None, key, len(key))
        if not public:
            return False
        try:
            ctx = context()
            if not ctx:
                return False
            try:
                return (init(ctx, None, None, None, public) == 1
                        and check(ctx, signature, len(signature), message, len(message)) == 1)
            finally:
                release(ctx)
        finally:
            free(public)
    except (OSError, AttributeError, c.ArgumentError):
        return False


def authenticate(key: bytes, raw: bytes, signature: bytes) -> dict[str, Any]:
    if len(raw) > MAX_MANIFEST or not verify(key, PREFIX + raw, signature):
        raise ValueError
    return parse(raw)
