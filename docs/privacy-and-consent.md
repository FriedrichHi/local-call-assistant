# Privacy and consent

Recording a conversation without the agreement of everyone in it is a criminal
offence in some countries, also for someone who takes part in it (in Germany,
for example, [section 201 StGB](https://www.gesetze-im-internet.de/stgb/__201.html)).
Contracts, workplace rules and the meeting service's terms can add more. This
page describes what the program does. It is not legal advice, and the program
cannot know whether people really agreed.

## Ask first

Ask before you press Record, and again when someone joins later:

> I would like to record this conversation for my notes. The recording stays with
> me. Is that all right with everyone?

> Ich würde das Gespräch gern für meine Notizen aufnehmen. Die Aufnahme bleibt bei
> mir. Sind alle einverstanden?

For remote transcription, name the second computer before asking for agreement.
For example, “I will send the whole recording to my second computer for transcription.”
In German, “Ich sende die ganze Aufnahme zum Abschreiben an meinen zweiten Computer.”
Mention any shared notes folder too.

If a service writes summaries for you (see [summaries](summaries.md)), say that too:

> An AI service gets the text of our conversation to write me a summary. My computer takes
> out surnames and contact details first, but it can miss some.

> Ein KI-Dienst bekommt den Text unseres Gesprächs und schreibt mir eine Zusammenfassung.
> Mein Computer nimmt vorher Nachnamen und Kontaktdaten heraus, kann aber welche übersehen.

When names stay in, the page replaces the sentence about surnames with these words.

> My computer takes out contact details first, but it can miss some. Names stay in.

> Mein Computer nimmt vorher Kontaktdaten heraus, kann aber welche übersehen. Namen bleiben drin.

The same change applies to the [live-help question](live-help-cards.md#the-consent-choice).
The client’s own choice overrides the default for Ask and summaries. Web has
its own setting for all clients. Both switches start on. Each yes records the
choice shown, separately for live help and summaries. The recording keeps the
call’s choice and whether it followed the default, without storing a client ID.
A stricter default affects a later summary only if the call followed the default.
Taking names out cannot be switched off without a new yes.
Old or unreadable choices mean take names out.

If someone says no, do not record.

## What the program enforces

- **No recording starts without a confirmation**, and it is asked for each time.
  There is no setting that turns the question off.
- **Nothing is processed without it.** An imported recording is stored and then
  held: no transcription, no analysis, no note.
- Only two answers count: *everyone who can be heard agreed*, or *only my own
  voice can be heard*.

```bash
lca consent <job> --everyone-agreed --remark "asked at the start, Anna and Ben"
lca consent <job> --only-me
lca ingest --everyone-agreed "<file>"     # one file at a time, on purpose
```

Add `--summary` only with separate permission. With remote transcription configured,
add `--send-audio-to HOST` using the configured SSH name. To allow a draft note,
add `--notes-folder "PATH"` with the configured inbox path. Leaving the folder
out of a full confirmation keeps the note on hold. Check all destinations first.
The recording keeps its permissions for that host, summary service and notes folder.
Missing or different destinations hold the affected work. Restart after changing settings,
then confirm again on the recording page or with `lca consent`. A transfer already
under way cannot be recalled.

Before beta 8 the program could save a second computer or notes folder
without asking. Older recordings need a fresh yes for unfinished work at
either destination. To keep the remark, name choices, summary and live help,
use the recording page or the destinations-only command. For example, for
a recording of just yourself with both destinations configured, use

```bash
lca consent JOB --only-me --destinations --send-audio-to HOST --notes-folder "PATH"
```

Replace JOB, HOST and PATH with the recording ID, configured SSH name and
configured folder. Use `--everyone-agreed` instead if everyone on the call
agreed. Omit the option for a destination you have not configured. The command
prints where audio and notes may go. A full `lca consent` replaces the other
answers. To allow a different summary service, use `lca summary JOB --on`.

On a recording's page, a yes also depends on the previous answer and the
summary service you saw. If either changed, the page shows the current
details and asks you to check again. You can always switch a summary off,
withdraw consent or delete the recording. The same check applies to a yes
from the command line. If an older page cannot send an Ask question, reload
it. A new yes to live help starts a fresh draft from that point.

The last check is made as the program starts the summary or card, or creates
the note. Switching off a summary before a new note is created leaves it out.
The program never rewrites an existing note.

The answer, its time and the remark are kept in `consent/<job>.json` in the
runtime folder, and shown in the draft note. If that file is missing or cannot be
read, consent counts as not confirmed.

## When someone changes their mind

```bash
lca consent <job> --withdrawn
lca delete <job> --yes
```

**Withdrawn** stops a running recording within a second or two, stops further
processing, and removes the transcript and analysis. The audio is held. If it was
a mistake and you have fresh consent, confirm again on the page or add
`--reconfirm` to a full `lca consent` command. Processing starts over. Without recording
consent, the page blocks playback and the command line blocks transcription replay.
A hold on a transfer alone still allows local playback with recording consent.

**Delete** also removes the audio, for good. What remains is a marker with the
job ID, the time and the checksum of the audio, so that the same file is not
imported again by accident. To allow that after all, remove
`consent/<job>.json`.

Both also work while the recording is being transcribed. The current step may
run to its end; its transcript or analysis is then removed. When something cannot
be removed yet, for example because a file is open in another program, the command
says so, and `lca recover` or the next `lca process` finishes it.

Neither can undo everything:

- A **note in your vault** is your file. The program tells you where it is and
  does not touch it. None is written after a withdrawal, but one that was being
  written at that very moment may still appear. After a withdrawal `lca status`
  names it; after a deletion, look for the first eight characters of the job ID.
- **Text already sent** to an analysis service stays subject to that service's
  rules.
- **Backups and copies** you made, and the original file of an imported
  recording, are not touched.
- Deleted data may be recoverable from the disk. Use disk encryption.

## The page on Windows

The app uses the system WebView2 Runtime in a private session. It keeps engine
files in `page-window` in the runtime folder. Windows account sign-in for
websites, extensions, password saving, autofill, SmartScreen for this local page
and automatic WebView2 crash uploads are disabled. Crash information may still
exist locally. No script on the page gets a Python or Windows interface.

The old browser folder is `%LOCALAPPDATA%\local-call-assistant\window`
by default, or `window` inside the runtime folder you chose with `LCA_HOME`.
The app no longer uses that folder and never deletes it, because files of
your own could be in it. **It can still hold synced browser data**, including
history, passwords and extensions. To remove it, open Settings, then "What
runs and where", and choose **Open the old folder**. Check it for files you
want to keep, then delete the folder in Explorer. That cannot undo a sync or
remove copies elsewhere. Settings refuses a new notes folder inside either
`window` or `page-window`.

## What leaves this machine

By default your call stays local. Downloads and updates can still contact other computers.

Names can stay in for Ask, summaries and Web. Contact details are filtered in both modes.

| Destination or feature | What can leave and when |
|---|---|
| Claude summaries | With your separate yes, the Claude program sends filtered text, job ID, instructions and model choice after transcription, on later approval, retry or recovery. |
| Hermes summaries | On the same occasions, the configured Hermes server receives filtered text, job ID, instructions, model and authorization. Its provider can receive the text. |
| Ask | With live help agreed, Ask sends Claude your question and call text since the latest yes, with speaker labels where possible. Choose the last 90 seconds, the last 10 minutes or the whole call. If the text is too long, the newest part goes. With a question, Ask also sends matching parts or, if none match, samples from across the range. Up to five passages and titles can go too, including ticket names and IDs or results you ticked in Search everything. Client material needs permission in Settings. A follow-up includes up to two previous questions and answers. All of this goes through the filter first. |
| Web | Claude receives your confirmed words and a search instruction. Private words you confirm twice go too. Claude controls the actual query. This app cannot verify it. Opening a result contacts that website. |
| Trying Claude | Check live help runs on this computer. Only the separate trial sends an invented sentence to Anthropic through Claude. It counts towards your Claude use. |
| Claude usage data | Claude can send usage and error reports to Anthropic and its providers. Its settings file is excluded. The app passes through DISABLE_TELEMETRY, DISABLE_ERROR_REPORTING, DO_NOT_TRACK and CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC. |
| Second computer | With remote transcription enabled and approved, SSH carries the complete audio or video file, checksum, model, language and processing options to the configured host. |
| Plane | Packing, Search everything and lca package can send your API key, workspace and project IDs and requests for ticket pages and optional comments to Plane. These requests contain no call text. |
| Call package | On this computer you can choose whole folders or individual files before or during a call. A single file does not cause a scan of its neighbors. The same privacy checks apply. Temporary choices stay in memory until the package ends. Kept paths go in `live-help.toml` and can appear in its backup. Review before Start or Use. Removing a choice leaves the files in place. Ask can send allowed passages as described above. |
| Documents in a call package | The computer reads Word, Excel and PDF text. The local privacy checks also read document properties, comments, hidden text and PDF annotations. These checks can hold back the entire file. Only allowed body text and visible cell values can enter search or Ask. [Coverage and limits](live-help-rule.md#document-checks) |
| Cloud storage | Reading an allowed file stored online can cause your sync service to fetch it. A synced or network notes folder can share the entire transcript, restored summary details, consent remark, file path and checksum, even if you later withdraw. |
| Signed-in devices | Phones and other signed-in devices can receive recordings, file names, remarks, consent and processing status, transcripts, speaker names, summaries, filtered summary text, errors and sometimes the full path of a retained note. They can upload files, confirm recording consent, name speakers, change summaries, withdraw and delete. |
| Speaker model | Only the Download button under Voices in Settings contacts GitHub and its release file hosts for the model. GitHub sees your internet address. No recording, words or speaker names go with the request. |
| Hugging Face | Speech model checks and downloads can occur during setup, final or live transcription, replay and remote transcription. Settings can download speech models and the name model when you ask. A summary after a call or its preview can also download the name model. Ask, Web and Search everything never download it. The separate large-model script downloads files too. Requests can carry library versions and an existing login. |
| Windows page window | WebView2 sends diagnostic data to Microsoft according to the Windows setting. Required data still goes. Microsoft updates the shared engine. If it is missing, only a yes starts its download from Microsoft. |
| Browser | If you choose the browser, its extensions can read the page and its sync settings can send addresses elsewhere. A website link marked “opens in your browser” contacts that website when you follow it. |
| Windows setup and updates | Setup downloads uv and sometimes Python from GitHub, window components from NuGet and PyPI, recording and GPU libraries from package indexes and the chosen speech model from Hugging Face. Updates from the source folder contact the configured Git remote or GitHub for the project page and ZIP. |
| Installed program | GitHub: if you allow the daily look for new versions, or press Check for updates, the program asks GitHub for the newest version's description. Get the update downloads the installer from there. GitHub sees your internet address. Nothing from your calls and no number of yours is sent. |
| Windows warning | The installer still lacks Authenticode. It is separate from the update signature. Even with it, Windows may show a warning. |
| Microsoft | The app and practice kit disable ONNX Runtime usage reports by default. An explicit ORT_DISABLE_TELEMETRY setting takes precedence. Update the remote computer too. |
| Optional scripts | Test-RecorderInstaller.ps1 checks GitHub release information. Measure-LiveText.ps1 can copy invented calls over SCP and optionally download models. |

Keep summaries off to [preview the text](summaries.md#read-it-before-it-is-sent).
After installing the models, set `HF_HUB_OFFLINE=1` to prevent Hub checks and downloads.
A model request reveals your internet address. It carries no call content.

**Usage data of the programs it uses**

- **ONNX Runtime** by Microsoft finds speech in a recording, and names when name removal is on. By default
  it sends usage data to Microsoft, with a number derived from a random one that it keeps on this
  computer ([Microsoft's description](https://github.com/microsoft/onnxruntime/blob/v1.32.0/docs/Privacy.md)).
  This program switches that off with `ORT_DISABLE_TELEMETRY=1`, unless you have set that variable
  yourself. Versions from before 28 December 2026 did not. What they sent was not measured;
  nothing we know of suggests text or sound of a call.
  - To update, run `git pull` in the program's folder, then the `pip install` command from the
    introduction again, and restart the page. On Windows the second step matters: versions of the library before 1.31 can't be switched off this way. A second computer that
    transcribes for you needs the update too.
  - What the library left behind is in a folder named `.onnxruntime`, on Linux in
    `~/.cache/Microsoft/DeveloperTools`. You can delete it.
- **Claude**, if you use it for summaries or live help, sends usage data about itself to Anthropic
  ([its description](https://code.claude.com/docs/en/data-usage)). To switch that off, set
  `DISABLE_TELEMETRY=1` and `DISABLE_ERROR_REPORTING=1` as environment variables where you start this
  program; `DO_NOT_TRACK` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` are passed on too. What you
  have set only in Claude Code's own settings file does not count here, because this program calls
  Claude without your settings.
