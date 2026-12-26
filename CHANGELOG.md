# Changelog

There are no releases yet; everything here is on the `main` branch as version 0.1.0.

## Unreleased

- `lca process` says why a recording was not transcribed, and what to do about it. Before, a
  recording that was processed with transcription switched off stayed "skipped" without a word.
- `lca ingest` explains "too-new".
- New introduction with pictures, a security policy, a guide for contributors, and a list of the
  licences of libraries and models.
- The package uses the current way to name its licence; the old one stops working with
  setuptools in February 2027.

## 2026-12-12

- **Consent:** no recording starts and nothing is processed without it. It can be withdrawn, and
  a recording can be deleted with everything made from it. Recordings from before are held until
  confirmed.
- **A page on your own computer** (`lca serve`) to add recordings, confirm consent, read
  transcripts and delete.
- **Recording on Windows:** microphone and computer sound together. Experimental.
- **A guide for the phone** over a private network.
- **Summaries without surnames and contact details:** both are taken out on your computer first,
  and each recording can be left out.

## 2026-11-15 and 2026-11-16

- Import of recordings from another recorder, stored with a checksum and recovered after a crash.
- Transcription with Whisper, on the processor or an NVIDIA graphics card.
- Transcription on a second computer over SSH.
- Summaries through the Claude Code program or a Hermes server.
- Draft notes for Obsidian.
