"""Command line: ``lca status | recover | ingest | ingest-dir | consent | process | retry | delete``,
``lca preview | summary`` for summaries, ``lca serve | page-key`` for the local page, and
``lca replay-live`` to measure the live text on a recording, ``lca package`` to make and search
a call's package as the page would.

``lca transcribe-stdin`` is the server side of homeserver transcription; it
reads no configuration (see integrations/homeserver_server).
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path

from local_call_assistant.config import Config, config_path, load_config
from local_call_assistant.desktop import installed
from local_call_assistant.consent import Consent, ConsentState, confirmed_now
from local_call_assistant.integrations.analysis import cleaned_transcript
from local_call_assistant.integrations.claude_cli import claude_handler
from local_call_assistant.integrations import homeserver_server
from local_call_assistant.integrations.hermes import analysis_handler
from local_call_assistant.integrations.homeserver import homeserver_handler
from local_call_assistant.integrations.obsidian import existing_note, note_handler
from local_call_assistant.models import PROCESSABLE_STATUSES, StageStatus
from local_call_assistant.privacy.deidentify import DeidentifyError
from local_call_assistant.processing import STAGE_ORDER, Pipeline, StageSkipped
from local_call_assistant.storage.consent_store import expect_revision
from local_call_assistant.storage.ingest import ingest_directory, ingest_file
from local_call_assistant.storage.spool import RecordingSpool, SpoolError
from local_call_assistant.transcription import transcription_handler
from local_call_assistant.web import auth
from local_call_assistant.web.app import serve


def build_pipeline(config: Config) -> Pipeline:
    analysis = (claude_handler(config.claude) if config.claude.enabled
                else analysis_handler(config.hermes))  # each skips when disabled
    transcription = (homeserver_handler(config.transcription, config.homeserver)
                     if config.homeserver.enabled else transcription_handler(config.transcription))
    handlers = {
        "transcription": transcription,
        "analysis": analysis,
        "note": note_handler(config.obsidian),
    }
    return Pipeline(RecordingSpool(config.runtime_root), handlers, config.max_attempts, config)


def cmd_status(config: Config, args: argparse.Namespace) -> int:
    spool = RecordingSpool(config.runtime_root)
    rows = [{**m.to_dict(), "consent": _consent_dict(spool, m.job_id)}
            for m in spool.iter_manifests()]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"runtime root: {config.runtime_root}")
    print(f"config file:  {config_path(config.runtime_root)}")
    for row in rows:
        stages = " ".join(f"{name}={row['stages'].get(name, {}).get('status', 'pending')}"
                          for name in STAGE_ORDER)
        consent = row["consent"]["state"] if row["consent"] else NOT_CONFIRMED
        print(f"{row['job_id']}  {row['status']:<11} {row['started_at'][:19]}  "
              f"consent={consent}  {stages}")
        for note in row["notes"]:
            print(f"    {note}")
    for job_id in spool.damaged_jobs():
        print(f"{job_id}  damaged manifest; its audio, if any, is untouched")
    return 0


def _consent_dict(spool: RecordingSpool, job_id: str) -> dict[str, object] | None:
    consent = spool.consent.get(job_id)
    return consent.to_dict() if consent else None


def cmd_consent(config: Config, args: argparse.Namespace) -> int:
    spool = RecordingSpool(config.runtime_root)
    if args.state != ConsentState.WITHDRAWN:
        previous = spool.consent.get(args.job)
        if previous and previous.state is ConsentState.WITHDRAWN and not args.reconfirm:
            raise ValueError("Consent was withdrawn. Add --reconfirm only if you have fresh consent.")
        check = expect_revision(previous)
        answer = _confirmation(config, args)
        if args.destinations:
            if args.summary or args.no_summary or args.remark:
                raise ValueError("--destinations keeps the existing summary choice and remark")
            spool.load(args.job)
            spool.consent.confirm_destinations(args.job, answer, check=check)
        else:
            spool.confirm_consent(args.job, answer, check=check)
            _print_summary_choice(config, spool, args.job, args.home)
        print(f"Audio: {answer.audio_destination}. Notes folder: {answer.note_destination or 'none'}")
        print(f"{args.job}: consent recorded ({args.state}); run 'lca process {args.job}'")
        return 0
    finished = spool.withdraw_consent(args.job, args.remark)
    print(f"{args.job}: consent withdrawn; it is not processed any more")
    print("transcript and analysis are removed" if finished else UNFINISHED_MESSAGE)
    print(f"the audio is still kept; 'lca delete {args.job} --yes' removes it")
    _print_kept_notes(config, args.job)
    return 0 if finished else 1


def _confirmation(config: Config, args: argparse.Namespace) -> Consent:
    if config.homeserver.enabled and args.send_audio_to != config.homeserver.host:
        raise ValueError(f"to approve sending the complete recording, add "
                         f"--send-audio-to {config.homeserver.host}")
    summary = config.summaries_by is not None and args.summary
    answer = confirmed_now(ConsentState(args.state), args.remark, summary=summary, config=config)
    if args.notes_folder:
        if str(Path(args.notes_folder).resolve()) != answer.note_destination:
            raise ValueError("the notes folder does not match the configured inbox")
    elif answer.note_destination:
        if getattr(args, "destinations", False):
            raise ValueError(f'approve the notes folder with --notes-folder "{answer.note_destination}"')
        answer = replace(answer, note_destination="")
    return answer


def _lca(home: str | None) -> str:
    """How to call this program again for the same folder, ready to be pasted into a shell."""
    if not home:
        return "lca"
    if sys.platform != "win32":
        return f"lca --home {shlex.quote(home)}"
    # A Windows path has no plain double quote in it. PowerShell replaces $ and ` between
    # double quotes, and takes typographic quotes for plain ones.
    if not set(home) & set("$`\u201c\u201d\u201e"):
        return f'lca --home "{home}"'
    return "lca --home '" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", home) + "'"


def _names_label(remove: bool) -> str:
    return "Names: taken out" if remove else "Names: sent as they are"


def _print_summary_choice(config: Config, spool: RecordingSpool, job_id: str,
                          home: str | None) -> None:
    consent = spool.consent.get(job_id)
    if config.summaries_by is None or consent is None:
        return
    print(f"{config.summaries_by} gets the text right after the transcription to write a summary; "
          f"{_names_label(consent.summary_filter(config.privacy.remove_names))}. "
          "Contact details are taken out first, but some can be missed. To read the "
          f"text before it is sent, run this now:\n        {_lca(home)} summary {job_id} --off"
          if consent.summary else "no summary is made of it")


def cmd_summary(config: Config, args: argparse.Namespace) -> int:
    if args.on and config.summaries_by is None:
        raise ValueError("no service for summaries is switched on in the configuration file")
    spool = RecordingSpool(config.runtime_root)
    check = expect_revision(spool.consent.get(args.job)) if args.on else None
    finished = spool.set_summary(args.job, args.on, config.summary_recipient,
                                 remove_names=False, default=config.privacy.remove_names, check=check)
    print(f"{args.job}: summary switched {'on' if args.on else 'off'}")
    if not finished:
        print(UNFINISHED_MESSAGE)
    elif args.on:
        _print_summary_choice(config, spool, args.job, args.home)
        print(f"run 'lca process {args.job}'")
    else:
        print("a summary that was made is removed; what was sent before cannot be taken back")
    return 0 if finished else 1


def cmd_preview(config: Config, args: argparse.Namespace) -> int:
    """What would be sent for a summary. No transcript is sent. The name model may download."""
    spool = RecordingSpool(config.runtime_root)
    transcription = spool.load(args.job).stage("transcription")
    consent = spool.consent.get(args.job)
    if consent is None or not consent.confirmed:
        raise ValueError(f"{args.job}: {_why_held(spool, args.job)}")
    if transcription.status is not StageStatus.DONE:
        raise ValueError(f"{args.job} has no transcript yet")
    remove = consent.summary_filter(config.privacy.remove_names)
    outgoing = cleaned_transcript(spool, transcription.outputs, remove_names=remove)
    print(_names_label(remove), file=sys.stderr)
    print(outgoing.text)
    print(f"({len(outgoing.replacements.originals)} different details are "
          "replaced by placeholders, some details may remain; nothing was sent for analysis)",
          file=sys.stderr)
    return 0


def cmd_delete(config: Config, args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"this removes the audio, transcript and analysis of {args.job} for good; "
              "add --yes to do it", file=sys.stderr)
        return 2
    finished = RecordingSpool(config.runtime_root).delete(args.job)
    print(f"{args.job}: deleted" if finished
          else f"{args.job}: marked for deletion, but {UNFINISHED_MESSAGE}")
    _print_kept_notes(config, args.job)
    if not finished and config.obsidian.inbox is not None:
        print("if a note is being written right now, it will stay in your vault: "
              f"look for \"call {args.job[:8]}\" there")
    return 0 if finished else 1


def _print_kept_notes(config: Config, job_id: str) -> None:
    """Notes belong to the user, so they are named and never removed."""
    if config.obsidian.inbox is None or not config.obsidian.inbox.is_dir():
        return
    note = existing_note(config.obsidian.inbox, job_id)
    if note is not None:
        print(f"a note about it is still in your vault: {note}")


def cmd_recover(config: Config, args: argparse.Namespace) -> int:
    pipeline = build_pipeline(config)
    sealed = pipeline.spool.recover_incomplete()
    stages = pipeline.recover_stages()
    for manifest in sealed:
        print(f"recovered recording {manifest.job_id} ({manifest.audio_bytes} audio bytes)")
    for job_id in stages:
        print(f"marked interrupted stage(s) failed for {job_id}")
    unfinished = pipeline.spool.unfinished_clean_ups()
    for job_id in unfinished:
        print(f"{job_id}: {UNFINISHED_MESSAGE}")
    return 1 if unfinished else 0


def cmd_ingest(config: Config, args: argparse.Namespace) -> int:
    spool = RecordingSpool(config.runtime_root)
    min_age = config.ingest_min_age_seconds if args.min_age is None else args.min_age
    if args.command == "ingest-dir":
        results = ingest_directory(spool, Path(args.directory), recursive=args.recursive,
                                   min_age_seconds=min_age)
    else:
        if args.state and len(args.paths) != 1:
            raise ValueError("confirm consent for one recording at a time")
        results = [ingest_file(spool, Path(p), min_age_seconds=min_age,
                               consent=_confirmation(config, args) if args.state else None)
                   for p in args.paths]
    for result in results:
        suffix = f" -> {result.job_id}" if result.job_id else ""
        print(f"{result.outcome:<9} {result.path.name}{suffix}")
        if args.command == "ingest" and args.state and result.outcome == "ingested":
            _print_summary_choice(config, spool, result.job_id, args.home)
    if min_age > 0 and any(result.outcome == "too-new" for result in results):
        print(TOO_NEW_MESSAGE)
    return 0


def cmd_process(config: Config, args: argparse.Namespace) -> int:
    pipeline = build_pipeline(config)
    pipeline.spool.recover_incomplete()
    pipeline.recover_stages()
    job_ids = args.jobs or [m.job_id for m in pipeline.spool.iter_manifests()
                            if m.status in PROCESSABLE_STATUSES]
    failed = False
    for job_id in job_ids:
        if not pipeline.spool.consent.is_confirmed(job_id):
            pipeline.spool.load(job_id)  # an unknown job is an error, not a held one
            print(f"{job_id}  held: {_why_held(pipeline.spool, job_id)}")
            continue
        manifest = pipeline.process(job_id)
        if not pipeline.spool.consent.is_confirmed(job_id):
            print(f"{job_id}  stopped: consent was withdrawn")
            continue
        if held := pipeline.held_destination(manifest):
            action = (f"summary {job_id} --on" if held == "analysis" else
                      f"consent {job_id} --destinations adding --everyone-agreed or --only-me, "
                      "--send-audio-to HOST and --notes-folder PATH where configured")
            print(f"{job_id} held for {held}. Check config.toml and run {_lca(args.home)} {action}.")
        summary = {name: str(manifest.stage(name).status) for name in STAGE_ORDER}
        failed |= "failed" in summary.values()
        print(f"{job_id}  " + " ".join(f"{k}={v}" for k, v in summary.items()))
        if manifest.stage("transcription").status is StageStatus.SKIPPED:
            print(_why_not_transcribed(config, job_id, args.home))
    return 1 if failed else 0


def _why_not_transcribed(config: Config, job_id: str, home: str | None) -> str:
    """A skipped step stays skipped until it is reset, also after a change of the settings."""
    then = f"then run:\n        {_lca(home)} retry {job_id}\n        {_lca(home)} process {job_id}"
    if config.transcription.enabled:
        return f"    transcription was off before and is now switched on; {then}"
    return (f"    transcription is switched off; set enabled = true under [transcription] in\n"
            f"        {config_path(config.runtime_root)}\n    {then}")


def _why_held(spool: RecordingSpool, job_id: str) -> str:
    consent = spool.consent.get(job_id)
    if consent is None:
        return HELD_MESSAGE
    return "it is being deleted" if consent.state is ConsentState.DELETED else "consent was withdrawn"


def cmd_retry(config: Config, args: argparse.Namespace) -> int:
    pipeline = build_pipeline(config)
    manifest = pipeline.retry(args.job, args.stage)
    if held := pipeline.held_destination(manifest):
        print(f"{args.job} held for {held}. Check the destinations and confirm on the recording's page.")
    else:
        print(f"{args.job}: {args.stage} reset to pending; run 'lca process {args.job}'")
    return 0


def cmd_serve(config: Config, args: argparse.Namespace) -> int:
    return serve(config, build_pipeline(config), open_browser=not args.no_browser)


def cmd_page_key(config: Config, args: argparse.Namespace) -> int:
    config.runtime_root.mkdir(parents=True, exist_ok=True)
    if args.replace:
        auth.replace_key(config.runtime_root)
        print("The old key is gone. Restart 'lca serve'; every device then has to sign in again.")
    print(auth.load_or_create_key(config.runtime_root))
    return 0


def cmd_replay_live(config: Config, args: argparse.Namespace) -> int:
    """Plays a recording through the live transcript, as during a call, and reports the delay."""
    try:  # numpy and faster-whisper come with the transcription part
        from local_call_assistant.live_help.replay import read_recording, replay
        from local_call_assistant.live_help.transcript import LiveTranscript, whisper_transcriber
        from local_call_assistant.recording.timeline import HOLD_SECONDS
        from local_call_assistant.web.server import STATUS_SECONDS

        t, live = config.transcription, config.live
        model = args.model or live.model
        transcribe = whisper_transcriber(model, args.device or t.device, t.compute_type,
                                         t.cpu_compute_type, t.language)
    except ImportError:
        print('error: the transcription part is not installed; run: pip install -e ".[transcription]"',
              file=sys.stderr)
        return 2
    path = Path(args.file).resolve()
    spool = RecordingSpool(config.runtime_root)
    managed = path.is_relative_to(spool.root.resolve() / "recordings")
    if managed:
        if not spool.is_job_id(path.stem) or not spool.consent.is_confirmed(path.stem):
            raise ValueError("recording consent is not confirmed")
        if spool.path_of(spool.load(path.stem)).resolve() != path:
            raise ValueError("not the confirmed recording")
    elif not args.consent_confirmed:
        raise ValueError("confirm permission for this external file with --consent-confirmed")
    print(f"Loading the model {model} ...", flush=True)
    transcribe.prepare()  # as at a call after the first: the model is loaded already
    if managed and not spool.consent.is_confirmed(path.stem):
        raise ValueError("recording consent is not confirmed")

    def permitted_audio() -> Iterator[bytes]:
        pieces = read_recording(path)
        while True:
            if managed and not spool.consent.is_confirmed(path.stem):
                raise ValueError("recording consent is not confirmed")
            piece = next(pieces, None)
            if piece is None:
                return
            yield piece

    result = replay(permitted_audio(), LiveTranscript(transcribe, live.window_seconds, live.step_seconds),
                    step_seconds=live.step_seconds)
    print(result.report(hold_seconds=HOLD_SECONDS, ask_seconds=STATUS_SECONDS))
    used = transcribe.device_used
    print(f"Model {model}, on {DEVICE_NAMES.get(used, used or 'no device')}.")
    return 1 if result.problem else 0


DEVICE_NAMES = {"cuda": "the graphics card (cuda)", "cpu": "the processor (cpu)"}


def cmd_package(config: Config, args: argparse.Namespace) -> int:
    """The package for a call, as the page makes it, with its review list and searches."""
    import time

    from local_call_assistant.live_help.desk import plane_tickets
    from local_call_assistant.live_help.package import build, search
    from local_call_assistant.live_help.rule import RuleError, call_scope, load_rule

    settings = config.live_help
    rule_file = settings.rule_file or config.runtime_root / "live-help.toml"
    try:
        rule = load_rule(rule_file, config.obsidian.inbox)
        scope = call_scope(rule, args.client, set(args.sources))
    except RuleError as error:
        print(f"error: the live-help settings cannot be used: {error}", file=sys.stderr)
        return 2
    tickets = (plane_tickets(settings.plane_origin, settings.plane_workspace,
                             settings.plane_key_env, settings.plane_comments,
                             settings.plane_projects)
               if settings.plane_origin and settings.plane_workspace else None)
    began = time.perf_counter()
    made = build(rule, scope, tickets, recordings=config.runtime_root.absolute())
    packed = time.perf_counter()
    index = made.start()
    indexed = time.perf_counter()
    review = made.review()
    searches = []
    for words in args.searches:
        start = time.perf_counter()
        found = search(made, index, words)
        searches.append({"words": words, "milliseconds": round((time.perf_counter() - start) * 1000, 2),
                         "found": [f.shown() for f in found]})
    index.close()
    timing = {"pack_seconds": round(packed - began, 3), "index_seconds": round(indexed - packed, 3)}
    if args.json:
        print(json.dumps({**review, **timing, "searches": searches}, ensure_ascii=False, indent=2))
    else:
        _print_package(review, timing, searches)
    return 1 if review["problems"] else 0


def _print_package(review: dict, timing: dict, searches: list[dict]) -> None:
    if review.get("limit"):
        print(review["limit"])
    documents = review["documents"]
    passages = sum(d["passages"] for d in documents)
    print(f"{len(documents)} pages and tickets, {passages} passages; packed in "
          f"{timing['pack_seconds']} s, indexed in {timing['index_seconds']} s.")
    for name, key in (("Held back whole", "held_reasons"), ("Passages held", "passage_reasons")):
        if review[key]:
            print(f"{name}: " + ", ".join(f"{n} {reason}" for reason, n in review[key].items()))
    for problem in review["problems"]:
        print(f"Problem: {problem}")
    for d in documents:
        print(f"  {d['changed'] or 'no date':10}  {d['source']}: {d['where']}  ({d['passages']} passages)")
        if count := d.get("missing_results"):
            print(f"    {count} formula {'cell has' if count == 1 else 'cells have'} no saved result.")
        if d.get("missing_pages"):
            print(f"    PDF pages that could not be read: {d['missing_pages']}")
    for result in searches:
        print(f"\nSearch: {result['words']}  ({result['milliseconds']} ms)")
        for f in result["found"]:
            print(f"  {f['source']}: {f['where']}, passage {f['passage']}, {f['changed'] or 'no date'}")
            print(f"    {f['text'][:160]}")
        if not result["found"]:
            print("  nothing in the package on this")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="lca", description="Local Call Assistant")
    root.add_argument("--home", help="runtime root (default: per-user app data folder)")
    sub = root.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status", help="list recordings and stage states")
    status.add_argument("--json", action="store_true")
    sub.add_parser("recover", help="seal interrupted recordings and stages")
    ingest = sub.add_parser("ingest", help="copy audio files into the spool")
    ingest.add_argument("paths", nargs="+")
    ingest_dir = sub.add_parser("ingest-dir", help="ingest every audio file in a folder")
    ingest_dir.add_argument("directory")
    ingest_dir.add_argument("--recursive", action="store_true")
    for command in (ingest, ingest_dir):
        command.add_argument("--min-age", type=float, default=None,
                             help="skip files modified fewer than this many seconds ago")
    _add_consent_options(ingest, required=False)
    consent = sub.add_parser("consent", help="confirm or withdraw consent for a recording")
    consent.add_argument("job")
    mode = consent.add_mutually_exclusive_group()
    mode.add_argument("--destinations", action="store_true", help="keep all other answers")
    mode.add_argument("--reconfirm", action="store_true", help="replace a withdrawal with fresh consent")
    _add_consent_options(consent, required=True).add_argument(
        "--withdrawn", dest="state", action="store_const", const=str(ConsentState.WITHDRAWN),
        help="stop processing and remove the transcript and analysis")
    delete = sub.add_parser("delete", help="remove a recording and everything made from it")
    delete.add_argument("job")
    delete.add_argument("--yes", action="store_true", help="really delete it")
    summary = sub.add_parser("summary", help="allow or forbid a summary of one recording")
    summary.add_argument("job")
    switch = summary.add_mutually_exclusive_group(required=True)
    switch.add_argument("--on", action="store_true", help="let the configured service write one")
    switch.add_argument("--off", action="store_true", help="make none, and remove one that was made")
    preview = sub.add_parser("preview", help="show what would be sent for a summary")
    preview.add_argument("job")
    process = sub.add_parser("process", help="run pending stages")
    process.add_argument("jobs", nargs="*")
    retry = sub.add_parser("retry", help="reset a failed or skipped stage")
    retry.add_argument("job")
    retry.add_argument("--stage", choices=STAGE_ORDER, default="transcription")
    page = sub.add_parser("serve", help="run the local page until Ctrl+C")
    page.add_argument("--no-browser", action="store_true", help="do not open a browser")
    key = sub.add_parser("page-key", help="show the key that signs a device in to the page")
    key.add_argument("--replace", action="store_true", help="make a new key; signs every device out")
    replay_live = sub.add_parser("replay-live", help="play a recording through the live text "
                                 "and measure its delay (nothing is stored)")
    replay_live.add_argument("file", help="a WAV file as the recorder saves it")
    replay_live.add_argument("--consent-confirmed", action="store_true",
                             help="I have permission to transcribe this external recording")
    replay_live.add_argument("--device", choices=("auto", "cuda", "cpu"),
                             help="cuda: the graphics card only, no falling back "
                                  "(default: [transcription] device)")
    replay_live.add_argument("--model", help="a Whisper model name (default: [live] model)")
    package = sub.add_parser("package", help="make a call's package as the page would, show "
                             "what it holds and search it (may contact Plane and cloud storage)")
    package.add_argument("--client", required=True, help="a client id, or 'mine'")
    package.add_argument("--source", action="append", required=True, dest="sources",
                         help="a source id from the live-help settings; repeat for more")
    package.add_argument("--search", action="append", default=[], dest="searches",
                         help="words to search for; repeat for more")
    package.add_argument("--json", action="store_true")
    remote = sub.add_parser(SERVER_COMMAND,
                            help="server side of homeserver transcription (run over SSH)")
    homeserver_server.add_arguments(remote)
    return root


def _add_consent_options(command: argparse.ArgumentParser, *, required: bool):
    group = command.add_mutually_exclusive_group(required=required)
    group.add_argument("--everyone-agreed", dest="state", action="store_const",
                       const=str(ConsentState.EVERYONE_AGREED),
                       help="everyone who can be heard agreed to the recording")
    group.add_argument("--only-me", dest="state", action="store_const",
                       const=str(ConsentState.ONLY_ME), help="nobody else can be heard")
    command.add_argument("--remark", default="", help="for example who agreed, and how")
    command.add_argument("--notes-folder", metavar="PATH", help="approve the configured draft notes folder")
    command.add_argument("--send-audio-to", metavar="HOST",
                         help="approve the configured second computer for the full recording")
    summaries = command.add_mutually_exclusive_group()
    summaries.add_argument("--summary", action="store_true",
                           help="allow the configured service to summarise this recording")
    summaries.add_argument("--no-summary", action="store_true",
                         help="do not send the cleaned text of this recording for a summary")
    return group


NOT_CONFIRMED = "not-confirmed"
HELD_MESSAGE = ("consent is not confirmed; if everyone agreed, run "
                "'lca consent <job> --everyone-agreed'")
TOO_NEW_MESSAGE = ("too-new: changed recently, so a recorder may still be writing it; try again "
                   "later, or add --min-age 0 if the file is finished")
UNFINISHED_MESSAGE = ("not everything could be removed yet: it is still being worked on, or a file "
                      "is open in another program. Run 'lca recover' afterwards to finish")
SERVER_COMMAND = "transcribe-stdin"
COMMANDS = {"status": cmd_status, "recover": cmd_recover, "ingest": cmd_ingest,
            "ingest-dir": cmd_ingest, "consent": cmd_consent, "process": cmd_process,
            "retry": cmd_retry, "delete": cmd_delete, "serve": cmd_serve,
            "page-key": cmd_page_key, "summary": cmd_summary, "preview": cmd_preview,
            "replay-live": cmd_replay_live, "package": cmd_package}


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == SERVER_COMMAND:  # before any configuration is read
        return homeserver_server.run(args)
    config = load_config(Path(args.home) if args.home else None)
    misplaced = installed.kept_inside(config.runtime_root, config_path(config.runtime_root))
    if misplaced is not None:
        print(f"error: {misplaced}", file=sys.stderr)
        return 2
    try:
        return COMMANDS[args.command](config, args)
    except (KeyError, ValueError, OSError, SpoolError, auth.KeyFileError,
            DeidentifyError, StageSkipped) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
