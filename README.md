# Local Call Assistant

A local-first call recorder and transcription pipeline for Windows, with Linux
and macOS to follow.

The core guarantee is simple: **record locally first; process whenever possible**.

## What works today

- A crash-safe local spool: every recording gets a manifest and a SHA-256
  checksum, and a recording interrupted by a crash is recovered with its audio.
- Ingest from an existing recorder's output folder, read-only and checksummed.
- Optional local transcription with faster-whisper, GPU or CPU.
- Optional transcription on a homeserver over SSH, as a secondary route.
- Optional [summaries](docs/summaries.md) through the Claude Code CLI (your Claude
  subscription) or a Hermes API server. Surnames and contact details are taken out of
  the text on your computer first, and each recording can be left out. Off by default.
- Draft notes written to an Obsidian inbox, never overwriting existing files.
- Retry and recovery state visible per recording.
- A [page](docs/page.md) on your own computer to add recordings, confirm consent
  and read transcripts, also [from a phone](docs/phone.md) on your private network.
- Consent per recording: without it nothing is recorded or processed, and it can
  be withdrawn.

- Recording on Windows: microphone and computer sound together, from the same
  page. New, and not yet tested on real calls; see [recording](docs/recording.md).

You can also keep using another recorder and import its files; how to compare
them is the [phase 0 test](docs/phase0-recorder-test.md).

## Quick start

```bash
pip install -e ".[transcription,recording]"
lca ingest-dir "<recorder output folder>" --recursive
lca status                              # shows the job IDs, held until consent
lca consent <job> --everyone-agreed     # only if everyone did
lca process
```

See [privacy and consent](docs/privacy-and-consent.md) first. See [architecture](docs/architecture.md) for the configuration file, runtime
folder and guarantees, [transcription](docs/transcription.md) for GPU setup,
and [homeserver](docs/homeserver.md) for transcribing on another machine.

Or run `lca serve` and do all of this on a page.

## Development

```bash
pip install -e ".[test]"
pytest
```

## Privacy and consent

This project is for lawful, disclosed recording. Ask everyone first: the program
refuses to record or process anything until you confirm that they agreed, but it
cannot check that, and complying with the law, contracts, workplace policy and
platform rules stays your responsibility. See
[privacy and consent](docs/privacy-and-consent.md). Recordings, transcripts and notes stay on
your machine unless you enable summaries, which send the text (never audio, and
without surnames and contact details) to the service you choose, or homeserver transcription, which sends the
audio over SSH to a machine you configure.

## License

MIT. See [LICENSE](LICENSE).
