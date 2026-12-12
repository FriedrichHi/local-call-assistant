---
plan_id: laptop-and-phone
slug: laptop-and-phone
status: draft
title: A version that works on the laptop and the phone
created: 2026-12-12
updated: 2026-12-12
approved: null
owners:
  - Fred
status_authority:
  - Fred
related_issues:
  - OPS-55
  - OPS-60
supersedes: []
superseded_by: []
---

# A version that works on the laptop and the phone

## Where the project stands (2026-12-12, commit 51e24f6)

**The original plan** (`.hermes/plans/2026-08-11_000000-local-call-assistant.md`):
record on Windows first, keep the audio safe on disk whatever else fails, then
transcribe, analyse and write a draft Obsidian note. Homeserver, Linux, macOS
and phone recordings come later.

**Works.** 175 tests pass on Linux (`pytest`, Python 3.12).

| Part | Issue | State |
|---|---|---|
| Crash-safe store: manifest, checksum, recovery, retry | OPS-56 | done |
| Import of files from another recorder | OPS-56 | done |
| Whisper transcription, CPU and Windows GPU | OPS-57 | done, measured on a synthetic clip only |
| Claude or Hermes analysis, Obsidian draft note | OPS-58 | done |
| Transcription on a homeserver over SSH | OPS-59 | done |

**Half-built.**

- `RecordingSession` can start, pause and stop, but nothing feeds it sound.
  There is no microphone or call-audio capture.
- The recorder test (phase 0: Meetily and LocalScribe on Windows) has a guide
  and a checksum script. No results are recorded on OPS-55.

**Missing.**

- Any screen. Everything is a command line.
- Anything for the phone.
- Consent in use. The README mentions it; the program never asks, records or
  checks it.
- Automated tests on GitHub, and the privacy and consent guide (milestone 0
  asked for both).

## What "working" means

1. **Laptop:** open one page, confirm that everyone agreed, press Record, press
   Stop. Both sides of the call are on disk, and the transcript appears on the
   same page.
2. **Phone:** record with the phone's own recorder app, choose the file on the
   same kind of page, confirm consent, and read the transcript there.
3. The laptop cannot record, and neither can process a recording, until consent
   is confirmed. While the laptop records, that is always visible.

## Limits we cannot design away

- **Phone calls.** Android gives call audio only to pre-installed apps such as
  the dialer
  ([Android: sharing audio input](https://developer.android.com/media/platform/sharing-audio-input)).
  No app or web page we build can record both sides of a mobile call. If the
  phone's dialer has its own call recorder, its files can be used here.
- **On the phone, consent is confirmed after recording,** because another app
  records. The page shows the question to ask beforehand, and nothing is
  processed until the answer is given.
- **System audio is everything the laptop plays**, not only the call.
- **Without headphones the microphone also hears the other side.** Both sides
  are still recorded, but they are then not cleanly separated.

## Consent

Recording a private conversation without consent is a criminal offence in some
countries, also for someone taking part in it (in Germany,
[section 201 StGB](https://www.gesetze-im-internet.de/stgb/__201.html)). This is
not legal advice, and the program cannot know whether people really agreed.
What it does:

- **Ask first.** Every recording needs a fresh confirmation: "everyone in this
  conversation agreed" or "only my own voice". The box is never pre-ticked, the
  answer is never remembered, and no setting turns the question off. The page
  shows a sentence to say aloud, in English and German.
- **Enforced in the core, not the screen.** The store refuses to start a
  recording without it, and the pipeline refuses to transcribe, analyse or write
  a note. Imported files wait until it is given.
- **On the record.** Each recording has a small consent file with the answer,
  when it was given and an optional remark. The draft note shows it. No consent
  file means no consent.
- **Visible.** A red bar, a red tab title and a running clock while recording,
  with Pause and Stop. No hidden, scheduled or automatic start. If the page is
  closed during a recording, the program opens it again; if no page is connected
  after 30 seconds, it stops and saves the recording. A page counts as connected
  while it holds one open streaming response, not by timers, because browsers
  slow timers down in hidden tabs and the page is usually behind the call window.
- **Reversible.** Consent can be withdrawn at any time. That stops a running
  recording or transcription, removes the transcript and analysis, and holds the
  audio until it is confirmed again or deleted. Delete also removes the audio and
  leaves a marker with the file's checksum, so the same file is not imported
  again by accident. Text already sent to another service cannot be called back,
  and a transcription running on a homeserver may continue there until its time
  limit; its result is thrown away. A note already in the vault is the user's
  file: the program names it and leaves it alone.

## Design

One small web page served by `lca serve`, using only the Python standard
library. It listens on 127.0.0.1 only. The laptop runs it for itself. For the
phone, an always-on machine runs it, and a private-network proxy with HTTPS (for
example `tailscale serve`) makes it reachable.

```text
laptop: mic + system audio --> RecordingSession -> existing store -> existing pipeline
phone:  chosen file ---------> import ------------/
```

- All routes end in the store that exists. No second storage format.
- **The consent file is separate from the manifest.** The pipeline keeps a
  manifest in memory while a stage runs and then writes it back, so a withdrawal
  stored there would be lost.
- **Withdraw and delete write their mark first, then clean up.** Whoever writes
  results or a manifest reads the mark again *after* its last write and cleans up
  its own output if it is set. So whichever comes first, nothing is left. The
  mark is also read before each stage and directly before a note is created, and
  every start cleans up marked recordings before doing anything else. A running
  recording reads it once a second. Cleaning up
  a withdrawal also sets the stages back to pending. A new confirmation is
  accepted only after that, when no process is still working on the recording.
- **Manifest schema 2.** Older program versions do not know about consent.
  They refuse a newer schema, so they cannot process these recordings. Schema 1
  is still read, as "not confirmed".
- **Transcription runs in a child process** (`lca process <job>`), so a crash in
  the speech model cannot take a running recording with it. Withdraw and delete
  stop that process and everything it started.
- Laptop audio is stereo: left is the microphone, right is what the laptop plays.
  Paused time is left out of the file. A recording stops and is saved before it
  reaches the 4 GB limit of a WAV file (about 18 hours at 16 kHz stereo).
- On start, the page's program first runs the same recovery as `lca process`.
- Supported browsers: current Chrome, Edge and Firefox.

### Page security

The page can start the microphone and show private transcripts, so:

- it listens on loopback only; there is no option to change that
- a random 256-bit access key, created on first start in a file only the user
  can read, is entered once and exchanged for an HttpOnly, SameSite=Strict cookie (also
  Secure behind HTTPS). The key is sent in a request body, never in a URL, and
  can be replaced, which signs every device out. There is a sign-out button, and
  after a few wrong keys sign-in is locked for a short time.
- every route except the sign-in page needs that cookie
- the Host header must be localhost, 127.0.0.1 or the one configured public address (stops
  DNS rebinding); every change needs an Origin with exactly the same
  scheme, host and port (stops other sites and other local programs)
- a strict content security policy, no framing, no caching, no outside scripts,
  and all text inserted as text, never as HTML
- uploads have a size limit, an extension allowlist and server-chosen names;
  connections have timeouts and are closed after each request, except the one
  that shows the page is open

## Stages

One branch and one draft pull request each, stacked in this order. Nothing is
merged, installed or switched on without Fred. A separate small pull request
adds the test run on GitHub for Linux and Windows, because file locking, renaming
and deleting behave differently on Windows, the main target.

### Stage 1: consent in the core

Consent file, the gates, `lca consent`, `lca delete`, consent in the note, and
`docs/privacy-and-consent.md`.

Fails if any of these is untrue:

- starting a recording without consent raises an error and leaves no file behind
- a job without consent runs no stage: the handlers are never called
- a schema 1 manifest still loads and is held; the previous program version
  refuses a schema 2 manifest
- consent withdrawn while a stage runs, and at the exact moments just before and
  just after its result or manifest is saved: no transcript or analysis is left,
  later stages never run, and no note is created after the mark (one created
  before it is named and left in place)
- withdrawn after it was finished and then confirmed again: the recording is
  transcribed again
- the same for delete, and also no audio or manifest is left; a delete killed
  halfway finishes on the next start
- consent given before a crash is still there after recovery
- an import killed between copying the audio and writing the manifest leaves
  nothing that status and delete cannot see
- one damaged manifest, or one recording that cannot be recovered, is reported
  and does not hide or block the others

### Stage 2: the page

`lca serve`: list, status, import by upload, consent, transcript, audio replay,
retry, withdraw, delete, and automatic processing in a child process. Usable at
phone size.

Fails if any of these is untrue:

- a request without the cookie, with a foreign Host, or (for changes) with a
  foreign Origin is refused, checked for every route in the route table
- an upload over the limit or cut off halfway leaves no job and no stray file
- an uploaded recording with consent is transcribed without a command
- withdrawing during a transcription ends its process and everything it started
- a request from another port on localhost is refused although it carries the
  cookie
- wrong keys lock sign-in for a while, and the key appears in no URL and no log
- the list can be read constantly while jobs are saved, without an error (on
  Windows too, where replacing an open file fails)
- a transcript containing HTML is shown as text in a real browser

### Stage 3: recording on the Windows laptop

Microphone and system audio through WASAPI with PyAudioWPatch, with record,
pause and stop on the page.

Windows delivers no system audio while nothing is playing, and two devices never
run at exactly the same speed. Each side is therefore placed by the clock: short
jitter is ignored, real gaps are filled with silence, and a side that runs fast
or slow is corrected in small steps. Audio callbacks only hand data to a queue;
another thread writes to disk. The page shows a level for each side and warns
when one stays silent, which also covers a headset switched mid-call.

Fails if any of these is untrue:

- with simulated devices (jitter, gaps, 44.1 and 48 kHz, a clock 200 parts per
  million off, one device lost midway), 60 minutes of audio is within 100 ms of
  the clock (less any pauses), and a marker on both sides stays within 100 ms of each other
- jitter alone adds no silence
- killing the process midway, or the transcription child, leaves the recording's
  audio intact, and the next start shows it as interrupted
- closing the page opens it again, and with no page for 30 seconds the recording
  is stopped and saved; a reloaded page shows the running recording; a page
  hidden for 10 minutes keeps recording (in Chrome)
- withdrawing during a recording stops it at once, also when it is done from the
  command line; delete stops it, then removes it
- a second Record while one is running is refused; Stop, Pause and incoming
  audio at the same moment lose nothing already accepted
- a full disk stops the recording with a clear message and keeps what was written
- **on the laptop, by Fred:** the transcript of a two-minute self-call contains an
  agreed sentence from each side; a 30-minute call has a word spoken at the start
  and one at the end, at the right times

### Stage 4: the phone

The public-address setting tested behind a real HTTPS proxy on the Linux
machine, and a guide for the always-on machine and the phone.

Fails if any of these is untrue:

- sign-in, upload and transcript work at phone size through an HTTPS proxy, and
  the cookie is marked Secure
- **on the phone, by Fred:** one in-person recording goes from the recorder app
  to a transcript

### Stage 5: summaries without surnames

Added after decision 4. Before text goes to Claude or Hermes, a small model on this
computer finds names, and rules find contact details. People keep their first name;
surnames, email addresses, phone numbers and postal addresses go. The list of what
was replaced stays on this computer. Each recording can be left out, and the page
shows the exact text that was sent.

Fails if any of these is untrue:

- the text that the service receives is exactly the cleaned text, and it is kept for
  the user to read
- without the name model, or when it does not work on this computer, nothing is sent
- how many surnames and contact details get through is measured on made-up German,
  English and Portuguese text that was not used to write the rules, and the guide
  says that number and that the text is not anonymous
- a recording whose owner was not asked, or said no, is never sent, also when the
  answer changes while the text is being prepared
- switching the summary off removes it, the sent copy and the list, stops a running
  call to the service, and lets the rest of the processing go on

### Later, not in this plan

Recording directly in the phone's browser (consent would come first, but a locked
screen can cut it off), the Android share menu, speaker names, an installer,
Linux and macOS capture, a native phone app, automatic deletion after a set time.

## Baseline and measurement

- Tests: 175 passing before any change. Each stage adds its own, and the key
  ones are checked by breaking the code they guard.
- Page: driven in a real browser with Playwright, desktop and phone size.
- Windows audio and the real phone cannot be tested on the Linux machine. Those
  checks are marked "by Fred" and stay open until done.

## Review

Every stage: a reviewer from another model family reviews the final diff, because
Claude writes the code: GLM 5.3, first on Z.ai and then through OpenRouter; from
stage 5 on Codex first, if it is available. This plan also gets a second, separate Claude review. Findings and what
was done about them go in the pull request.

First round on this plan: both reviewers asked for changes. Adopted: the separate
consent file, withdrawal and delete during a running stage, consent required by
the store itself, the child process, drift correction, the closed-page rule, the
sign-in details, and leaving out recording in the phone's browser and the share
menu. In the second and
third rounds the closed-page rule, the order of mark and clean-up, the WAV limit
and confirming again after a withdrawal were corrected. Not adopted: keeping manifest schema 1 (older versions would then process
recordings without asking) and showing the consent sentence in one language only
(both languages are needed for real calls).

## Decisions (answered by Fred, 2026-12-12)

1. **Build the laptop recorder into this program, or finish the Meetily test first?**
   Build it in. On 2026-10-17 and 2026-11-15 the choice had been to test Meetily and
   LocalScribe first. Reasons for the change: no test results were recorded, Meetily
   cannot ask for consent before it records, and its files need a second step.
   Importing from other recorders keeps working.
2. **May the always-on machine run the page for the phone?** Yes: on the private
   network only, on its own port. It is set up after the merge.
3. **On the phone: use its recorder app and then upload, or record in the page?**
   The recorder app, then upload.
4. **Claude summaries?** On, but de-identified: first names only, and surnames, email
   addresses, phone numbers and postal addresses removed before anything is sent; the
   mapping stays local; each recording can be left out. See stage 5. The program's own
   default stays off, because other people use it too; the machines this plan is for
   switch it on in their configuration.
