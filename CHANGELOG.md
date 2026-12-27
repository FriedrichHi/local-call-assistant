# Changelog

There are no releases yet.

## Unreleased

**The filter still missed 103 of 334 surnames and contact details** in 220 fresh,
invented everyday calls that nobody working on the filter had read. On the same calls,
`main` missed 124. Misses fell from 33 to 19 for addresses, 26 to 20 for phone numbers
and 6 to 5 for email. Surnames stayed at 43 of 139, links at 9 and spelled names at 7.
No protected detail did worse in this comparison.

The filter also replaced more text that should stay. It removed 70 of 131 first names
(up from 56) and 38 of 3,805 ordinary words (up from 25). The next step is a stronger
name model. These results cannot predict the risk on a real call.

The older open set had 24 misses out of 445. The old held-out result of 18 out of 196
comes from an earlier version. That set was not measured again on the final code.

- Recording consent now follows the approved destinations. Check settings and confirm
  again for old recordings waiting to send. Summaries require a tick or `--summary`.
  Remote transcription from the command line requires `--send-audio-to HOST`.
- **Live help during a call** (Windows, experimental, off by default). A rough live text while it
  records; a search in the notes and tickets you packed for this call; and, with everyone's yes for
  that call, **Ask** for a short answer by Claude and **Web** for a web search. Nothing starts by
  itself, other clients' pages, passwords, health, finances and the journal are never read, and
  everything ends with the call.
- **Usage data to Microsoft is switched off.** ONNX Runtime, a library used for every transcription,
  sends it by default. What earlier versions sent was not measured. To update, run `git pull`, then
  `pip install` as in the introduction, and restart the page: the program now needs version 1.31 of that library, the first that can be switched off on Windows.
- The environment variables that switch off Claude's own usage data, such as `DISABLE_TELEMETRY`,
  are passed on when this program calls Claude.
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
