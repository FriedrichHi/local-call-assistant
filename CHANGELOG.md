# Changelog

There are no releases yet; everything here is on the `main` branch as version 0.1.0.

## Unreleased

- **No more usage data to Microsoft.** ONNX Runtime, a library used for every transcription, sends
  it by default. The program now switches that off. What was in the data was not measured.
- What you have switched off in Claude Code, such as `DISABLE_TELEMETRY`, also counts when this
  program calls Claude.
- `lca process` says what to do when transcription is switched off. Before, the recording stayed
  "skipped" without a word.
- The page, the command line and the sentences to read out no longer promise that all surnames and
  contact details are taken out before a summary; some can be missed. The page and the command line
  also say that the text is sent right after the transcription.
- `lca ingest` explains "too-new".
- New introduction with pictures, a security policy, a guide for contributors, and a list of the
  licences of libraries and models.
- The package uses the current way to name its licence; the old one is deprecated, and
  setuptools asks for the change by 18 February 2027.

## 2026-12-12

- **Consent:** no recording starts and nothing is processed without it. It can be withdrawn, and
  a recording can be deleted with its transcript and summary. Recordings from before are held until
  confirmed.
- **A page on your own computer** (`lca serve`) to add recordings, confirm consent, read
  transcripts and delete.
- **Recording on Windows:** microphone and computer sound together. Experimental.
- **A guide for the phone** over a private network.
- **A filter before summaries:** surnames and contact details are taken out on your computer first,
  as far as it finds them, and each recording can be left out.

## 2026-11-15 and 2026-11-16

- Import of recordings from another recorder, stored with a checksum and recovered after a crash.
- Transcription with Whisper, on the processor or an NVIDIA graphics card.
- Transcription on a second computer over SSH.
- Summaries through the Claude Code program or a Hermes server.
- Draft notes for Obsidian.
