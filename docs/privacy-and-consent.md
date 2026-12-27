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

If a service writes summaries for you (see [summaries](summaries.md)), say that too:

> An AI service gets the text of our conversation to write me a summary. My computer takes
> out surnames and contact details first, but it can miss some.

> Ein KI-Dienst bekommt den Text unseres Gesprächs und schreibt mir eine Zusammenfassung.
> Mein Computer nimmt vorher Nachnamen und Kontaktdaten heraus, kann aber welche übersehen.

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
a mistake, confirm again and the recording is processed from the start. You can still play
a recording that is held; it is only not processed.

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

## What leaves this machine

Nothing about your calls, unless you switch it on:

- **`[claude]` or `[hermes]`** sends the text right after the transcription, for recordings you
  allowed it for. Surnames and contact details are taken out first, but some can be missed
  ([summaries](summaries.md)).
- **`[live_help]`** sends something only in a call for which you have said that everyone agreed to
  live help, and only when you press a button. **Ask** sends the last 90 seconds of the live text
  and up to five passages from the notes you packed, after the same filter; a client's passages only
  if you allowed that for the client. **Web** sends the search words you see and confirm, nothing
  else. If you set up Plane, packing a project fetches its tickets with your key; nothing about the
  call goes there. What live help reads and never reads: [the rule](live-help-rule.md).
- **`[homeserver]`** sends the whole recording file to a machine of yours, with everything in it,
  also a picture track of a video file, and its checksum.
- **The page on your phone** ([phone](phone.md)) shows the recordings with their file names, your
  remarks, the transcripts and the summaries to every device that you signed in.

See [architecture](architecture.md#privacy).

There is one more connection, without any content of a call: the models come from
huggingface.co. Before each transcription the program asks there whether its speech model is
current, and downloads what is missing or new. The model that finds names is downloaded once and
not asked about again. Like every website, that one sees your internet address. Once the models
are there, setting the environment variable `HF_HUB_OFFLINE=1` stops this.

**Usage data of the programs it uses**

- **ONNX Runtime** by Microsoft finds speech in a recording, and names before a summary. By default
  it sends usage data to Microsoft, with a number derived from a random one that it keeps on this
  computer ([Microsoft's description](https://github.com/microsoft/onnxruntime/blob/v1.32.0/docs/Privacy.md)).
  This program switches that off with `ORT_DISABLE_TELEMETRY=1`, unless you have set that variable
  yourself. Earlier versions, up to 26 December 2026, did not. What they sent was not measured;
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
