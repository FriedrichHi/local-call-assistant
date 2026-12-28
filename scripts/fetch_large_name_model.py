"""Download the larger model that finds names (about 1.1 GB), on the laptop, and check it.

The owner said yes on 25 December 2026. Run once from the checkout, with the checkout's Python:

    .venv\\Scripts\\python scripts\\fetch_large_name_model.py

It downloads three files of a third-party ONNX conversion of Davlan/xlm-roberta-large-ner-hrl
(weights AFL-3.0, conversion Apache-2.0) at one fixed revision into the Hugging Face cache,
where privacy/names.py looks for its model today, and checks each against the SHA-256 written
below. A file that does not match is reported and not used. Nothing else is installed or
changed; the summaries keep the present model until a later pull request switches them.

The sums: the two model files' from the repository's own records at this revision; the small
files' measured on 25 December after downloading them at this revision.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

REPOSITORY = "benederbabo/xlm-roberta-large-ner-hrl-onnx"
REVISION = "c9c9e856db6b6f0873eaa7915fd962fd696d7264"
FILES = {
    "onnx/model_fp16.onnx": ("ef607b915b33f470be1c03c6822ae2ea41c06f125b0d376e0a3576599260c54f",
                             1_117_902_806),
    "tokenizer.json": ("b74659c780d49afad7a7b9799868f75cbd3014fb6c34956e85a793028d38094a",
                       17_098_251),
    "config.json": ("fd62af2e07916d98a1c1880d88daf15d120a1686b31e9558d441800d48b2e6df", 1_124),
}
SPARE_BYTES = 300 * 1024 * 1024  # room left over after the download


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def cache_folder() -> Path:
    from huggingface_hub import constants

    return Path(constants.HF_HUB_CACHE)


def fetch(download=None, free_bytes=None) -> list[str]:
    """Download and check every file; returns the problems, empty when all is well."""
    if download is None:
        from huggingface_hub import hf_hub_download as download
    folder = cache_folder()
    folder.mkdir(parents=True, exist_ok=True)
    needed = sum(size for _, size in FILES.values()) + SPARE_BYTES
    free = free_bytes(folder) if free_bytes else shutil.disk_usage(folder).free
    if free < needed:
        return [f"not enough free disk space: {needed / 1e9:.1f} GB needed, "
                f"{free / 1e9:.1f} GB free in {folder}"]
    problems = []
    for name, (checksum, size) in FILES.items():
        print(f"{name} ({size / 1e6:,.0f} MB) ...", flush=True)
        try:
            path = Path(download(REPOSITORY, name, revision=REVISION))
        except Exception as error:  # noqa: BLE001 - many kinds, depending on the network
            problems.append(f"{name}: could not be downloaded ({type(error).__name__})")
            continue
        if path.stat().st_size != size or sha256(path) != checksum:
            problems.append(f"{name}: not the expected file; it is not used")
    return problems


def main() -> int:
    try:
        problems = fetch()
    except ImportError:
        print('huggingface_hub is missing: run .venv\\Scripts\\pip install -e ".[summaries]"')
        return 2
    for problem in problems:
        print(f"Problem: {problem}")
    if problems:
        return 1
    print(f"All three files are there and checked, revision {REVISION[:8]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
