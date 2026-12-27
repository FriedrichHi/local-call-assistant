"""Show the first start of the installed program, with invented downloads.

For looking at the pages. Nothing is downloaded and nothing is installed: a stand-in
plays the two tools the real first start runs (uv and the program's own Python), and
everything it writes goes into a new temporary folder. The folder with your recordings
is not used.

    python scripts/show_first_start.py              with an invented graphics card
    python scripts/show_first_start.py --no-card    as on a computer without one
    python scripts/show_first_start.py --offline    the first try fails as without internet

The page opens in the browser (not with --no-browser). Ctrl+C ends it.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

STAND_IN = '''
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
plan = json.loads(Path(os.environ["STAND_IN_PLAN"]).read_text())
if args[:2] == ["pip", "install"]:
    step = "gpu" if "gpu" in Path(args[args.index("-r") + 1]).name else "parts"
    time.sleep(6 if step == "gpu" else 4)
    tried = Path(os.environ["STAND_IN_PLAN"] + ".tried")
    if plan.get("offline") and not tried.exists():
        tried.write_text("once")
        print("error: Failed to fetch: https://pypi.org/simple/faster-whisper/")
        print("  Caused by: dns error: No such host is known. (os error 11001)")
        sys.exit(2)
    target = Path(args[args.index("--target") + 1])
    (target / step).mkdir(parents=True, exist_ok=True)
    (target / step / "module.py").write_text("made by the stand-in")
elif args[0] == "-c":
    sys.exit(0)
else:
    progress = Path(args[args.index("--progress") + 1])
    model = args[args.index("--model") + 1]
    total = {"tiny": 75, "base": 141, "small": 464, "medium": 1460}.get(model, 2950)
    for percent in (4, 17, 31, 46, 62, 78, 93):
        with progress.open("a") as lines:
            lines.write(json.dumps({"step": "model", "percent": percent, "text":
                        f"Speech model {model}: {total * percent // 100} of {total} MB"}) + "\\n")
        time.sleep(1.2)
    with progress.open("a") as lines:
        lines.write(json.dumps({"step": "check", "percent": None, "text":
                    "Writing a transcript of ten seconds of invented speech"}) + "\\n")
    time.sleep(3)
    home = Path(args[args.index("--home") + 1])
    made = not (home / "config.toml").exists()
    if made:
        (home / "config.toml").write_text(
            f'[transcription]\\nenabled = true\\nmodel = "{model}"\\n', encoding="utf-8")
    card = "--no-graphics-card" not in args
    print(json.dumps({"ok": True, "model": model, "device": "cuda" if card else "cpu",
                      "graphics_card_problem": None, "downloaded": True,
                      "settings": "created" if made else "kept"}))
'''
CARD = {"name": "Invented RTX 4060", "megabytes": 8188}
PORT = 8399


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-card", action="store_true", help="as without a graphics card")
    parser.add_argument("--offline", action="store_true", help="the first try fails")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()

    bench = Path(tempfile.mkdtemp(prefix="lca-show-"))
    folder, home = bench / "Programs" / "Local Call Assistant", bench / "local-call-assistant"
    (folder / "program").mkdir(parents=True)
    (folder / "program" / "requirements.txt").write_text("parts==1 --hash=sha256:aa\n")
    (folder / "program" / "requirements-gpu.txt").write_text("gpu==1 --hash=sha256:bb\n")
    home.mkdir()
    plan, tool = bench / "plan.json", bench / "stand_in.py"
    plan.write_text(json.dumps({"offline": args.offline}))
    tool.write_text(STAND_IN, encoding="utf-8")
    # Set before the program is loaded: it reads them to find its folders.
    # Both names for the folder with speech models, so that the pages never show which
    # models this computer really has.
    os.environ.update({"LCA_HOME": str(home), "HF_HOME": str(bench / "models"),
                       "HF_HUB_CACHE": str(bench / "models" / "hub"), "STAND_IN_PLAN": str(plan)})

    from local_call_assistant.cli import build_pipeline
    from local_call_assistant.config import load_config
    from local_call_assistant.desktop import first_start
    from local_call_assistant.web.app import serve

    stand_in = [sys.executable, str(tool)]
    card = None if args.no_card else CARD
    # The program itself asks whether the installer brought it. Here the answer is yes.
    first_start.FirstStart.here = classmethod(  # type: ignore[method-assign]
        lambda cls, config: cls(folder, home, uv=stand_in, python=stand_in,
                                find_card=lambda: card))
    config = load_config(home)
    config = dataclasses.replace(config, page=dataclasses.replace(config.page, port=args.port))
    print(f"Everything this writes is in {bench}, which goes when this ends.", flush=True)
    try:
        return serve(config, build_pipeline(config), open_browser=not args.no_browser)
    finally:
        shutil.rmtree(bench, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
