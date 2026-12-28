"""Run with python -I, beside a trusted copy of desktop/update_manifest.py."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import tempfile
import tomllib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
release = SimpleNamespace(**runpy.run_path(str(HERE / "update_manifest.py")))
WORKFLOW = ".github/workflows/release.yml"
WORKFLOW_SHA256 = "44d52170af1b67da1a1353f8ecb9bd96fb364fdb2d008652750fbcb48479f85e"
DESKTOP = "src/local_call_assistant/desktop/"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def run(*args: str) -> bytes:
    return subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout


def git(repo: Path, *args: str) -> bytes:
    return run("git", "--no-replace-objects", "-C", str(repo), *args)


def make_key(key: Path) -> None:
    with key.open("xb") as target:
        os.chmod(key, 0o600)
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-aes-256-cbc"],
                       stdout=target, check=True)
    public = run("openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER")
    print("Public verification key (hex)", public[-32:].hex())


def reviewed(repo: Path, version: str) -> str:
    commit = input("Reviewed commit (40 hex digits) > ").strip().lower()
    tag = "refs/tags/v" + version
    if (not re.fullmatch("[0-9a-f]{40}", commit)
            or git(repo, "rev-parse", "--verify", tag + "^{commit}").decode().strip() != commit):
        raise ValueError("Check the reviewed commit and local tag.")
    if digest(git(repo, "show", commit + ":" + WORKFLOW)) != WORKFLOW_SHA256:
        raise ValueError("The workflow changed. Review it separately.")
    project = tomllib.loads(git(repo, "show", commit + ":pyproject.toml").decode())
    if project["project"]["version"] != version:
        raise ValueError("The project version differs.")
    return commit


def attest(installer: Path, version: str, commit: str) -> None:
    run("gh", "attestation", "verify", str(installer), "--repo", release.REPOSITORY,
        "--signer-workflow", release.REPOSITORY + "/" + WORKFLOW, "--signer-digest", commit,
        "--source-digest", commit, "--source-ref", "refs/tags/v" + version,
        "--predicate-type", "https://slsa.dev/provenance/v1", "--deny-self-hosted-runners")


def summary(repo: Path, previous: str, commit: str) -> None:
    paths = ("packaging/", ".github/", "launcher/windows/requirements*.txt",
             DESKTOP + "update_manifest.py", DESKTOP + "first_start.py")
    if previous == "first":
        print("First signed release")
        report = git(repo, "ls-tree", "-r", "--name-only", commit, "--", *paths)
    else:
        if not re.fullmatch("[0-9a-f]{40}", previous):
            raise ValueError("Give the commit of the last signed release.")
        report = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--stat", previous, commit, "--", *paths)
        for ref in (previous, commit):
            module = git(repo, "show", ref + ":" + DESKTOP + "update_manifest.py")
            key = re.search(rb'^PUBLIC_KEY = bytes.fromhex\("([a-f0-9]*)"\)', module, re.M)
            print(ref, "public key", key[1].decode() if key else "unknown, inspect the change")
    print(report.decode("utf-8", "replace"))


def sign(args: argparse.Namespace) -> None:
    with args.key.open("rb") as source:
        if source.readline(80).strip() != b"-----BEGIN ENCRYPTED PRIVATE KEY-----":
            raise ValueError("Use an encrypted PKCS#8 private key.")
    if subprocess.run(["openssl", "pkey", "-in", str(args.key), "-passin", "pass:", "-noout"],
                      capture_output=True).returncode == 0:
        raise ValueError("The private key must require a passphrase.")
    version = args.installer.name.removeprefix("LocalCallAssistant-").removesuffix("-Setup.exe")
    release.number(version)
    if args.installer.name != release.filename(version) or HERE.is_relative_to(args.repo.resolve()):
        raise ValueError("Check the installer name and use a separate trusted copy of this tool.")
    commit = reviewed(args.repo, version)
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / args.installer.name
        copy.write_bytes(args.installer.read_bytes())
        sha = digest(copy.read_bytes())
        attest(copy, version, commit)
        if digest(copy.read_bytes()) != sha or digest(args.installer.read_bytes()) != sha:
            raise ValueError("The installer changed.")
        summary(args.repo, args.previous, commit)

        def at(path: str) -> bytes:
            return git(args.repo, "show", commit + ":" + path)

        setup = at(DESKTOP + "first_start.py")

        def size(kind: str) -> int:
            match = re.search(rf"^{kind}_MEGABYTES, .*? = ([0-9]+),".encode(), setup, re.M)
            if not match:
                raise ValueError("Check the package sizes.")
            return int(match[1])

        raw = json.dumps(dict(
            format=1, program=release.APP_ID, version=version, windows_version=release.windows(version),
            commit=commit, file=copy.name, size=copy.stat().st_size, sha256=sha, changes=args.change,
            requirements_sha256=digest(at("launcher/windows/requirements.txt")),
            gpu_requirements_sha256=digest(at("launcher/windows/requirements-gpu.txt")),
            parts_megabytes=size("PARTS"), gpu_megabytes=size("GPU"),
        ), ensure_ascii=False, indent=2).encode()
        release.parse(raw)
        print(raw.decode())
        if input("Type sign " + version + " > ") != "sign " + version:
            raise ValueError("Signing cancelled.")
        message = Path(work) / "message"
        message.write_bytes(release.PREFIX + raw)
        sig = run("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(args.key), "-in", str(message))
        release.authenticate(release.PUBLIC_KEY, raw, sig)
        for name, content in (("update.json", raw), ("update.json.sig", sig)):
            with args.installer.with_name(name).open("xb") as output:
                output.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("make-key")
    make.add_argument("key", type=Path)
    signing = commands.add_parser("sign")
    signing.add_argument("installer", type=Path)
    signing.add_argument("--key", type=Path, required=True)
    signing.add_argument("--repo", type=Path, required=True)
    signing.add_argument("--previous", required=True)
    signing.add_argument("--change", action="append", required=True)
    args = parser.parse_args()
    if args.action == "make-key":
        make_key(args.key)
    else:
        sign(args)


if __name__ == "__main__":
    main()
