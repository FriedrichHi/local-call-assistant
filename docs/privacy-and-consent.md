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

> An AI service writes me a summary. It gets the text, without surnames and contact
> details.

> Eine Zusammenfassung schreibt mir ein KI-Dienst. Er bekommt den Text ohne Nachnamen
> und Kontaktdaten.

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
a mistake, confirm again and the recording is processed from the start.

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

Nothing about your calls, unless you switch it on: `[claude]` or `[hermes]` sends the text without
surnames and contact details, and only for recordings you allowed it for
([summaries](summaries.md)); `[homeserver]` sends the audio to a machine of yours. See
[architecture](architecture.md#privacy).

There is one more connection, without any content of a call. Before each transcription the
program asks huggingface.co whether its speech model is current, and it downloads the model
the first time. Like every website, that one sees your internet address. Once the model
is there, setting the environment variable `HF_HUB_OFFLINE=1` stops this. The model that finds names is
downloaded once and not asked about again.
