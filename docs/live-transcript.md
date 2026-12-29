# Live text while recording

A rough draft of what is said, on the recording page, while a call is recorded on this
computer. It is the first piece of live help (see `docs/live-help-rule.md` for what live help
may read). Off by default.

## What it does, and what it does not

- The recorder hands over a copy of the audio it has just written. The live text keeps the
  last 20 seconds of each side in memory and transcribes them again every 3 seconds, on its
  own thread. The newest pass replaces the draft for those 20 seconds; a line that began
  before them stays as it was. A pass that takes longer than 3 seconds is followed at once.
  If passes are so slow that speech leaves the 20 seconds before any pass saw it, the page
  says how many seconds were skipped.
- It is shown only on the page of this computer (the recorder's status, which only this
  computer can reach), as "You" and "Them". **Hide** empties the panel at once, for example
  before sharing the screen.
- The draft lives in memory. Loading a model may contact Hugging Face. With a separate
  yes, Ask can send recent text to Claude. Final transcription is independent.
- The recording never waits for it. The model is loaded on the live text's own thread, and
  stopping a recording never waits for a pass. If the model fails, the draft stops with a
  message and the recording goes on. If it cannot start, the recording starts without it.
  A model that hangs can hold at most two of these threads; a third recording then runs
  without live text and says so.
- With the device `auto`, a graphics card that fails while loading or while decoding is
  replaced by the processor for the rest of the session.
- The log gets only the kind of a failure, never its message, which could carry words.
- When the recording ends, the panel is emptied.
- It does not send anything to Claude, search anything or need live-help consent: those come
  with the next pieces, after the open questions are answered.

## Switching it on

Under **Settings** on the page, or in the configuration file, which also has the other choices:

```toml
[live]
enabled = true
model = "small"        # a faster-whisper model name
window_seconds = 20    # 5 to 60
step_seconds = 3       # 1 to the window
```

The device (graphics card or processor) and the language come from `[transcription]`. The
model is loaded once, at the first pass of the first recording, and kept. Until it is
loaded the panel says "starting", and the first seconds of that recording may be skipped.

## Measuring it

```
lca replay-live --consent-confirmed recording.wav
```

Use that flag only for an external file you have permission to transcribe. Files in
the recording store require their own current consent even with the flag.

plays a recording, as the recorder saves it, through the same path in real time, and reports
how long after the words the text appeared, and how long a pass took. It loads the model
first, as for every call after the first. The delay of a line runs from when its last word
went in to when the line first showed, on one clock, including the passes after the end of
the file. A later pass that changes a line already shown counts as a revision, not as a new
line. The page shows a line later still: the recorder holds the newest 2 seconds back, and
the page asks every half second.

Measured on 25 December 2026 at about 04:07 on the home server (processor only, 8 cores,
load 1.6 to 5 from other work), with the small model, on two invented calls of the practice
kit:

| Call | Played | Lines (revisions) | After the words, median | At most | One pass |
|---|---|---|---|---|---|
| German | 62 s | 21 (26) | 9.1 s | 15.0 s | 7.3 s |
| English | 66 s | 20 (13) | 9.7 s | 14.4 s | 7.3 s |

No speech was skipped. On the page add about 2.5 s more (an estimate: the recorder's hold
and the page's half-second asking; held audio can also miss a pass and wait for the next).
The numbers move with the load on the machine: a run ten minutes earlier, at load 4 to 6,
gave medians of 10.4 and 10.7 s. A first measurement the same night gave 15.1 and 12.1 s;
it counted revisions as new lines and stopped the clock at the end of the file, so those
numbers were wrong.

That is too slow on the processor: the plan's aim is under 4 seconds behind, which needs the
laptop's graphics card (not measured yet). A pass transcribes both sides.

### On the laptop's graphics card: one command

The aim, under 4 s behind in the median, needs the graphics card. From the checkout on the
laptop, with the transcription part and the graphics card's libraries installed
(`pip install -e ".[transcription,gpu]"`, see `transcription.md`):

```
powershell -ExecutionPolicy Bypass -File .\scripts\Measure-LiveText.ps1 -From <ssh-host>:<checkout>/runtime/live-help-kit
```

It copies the two invented calls (German and English, about 4 MB each) with scp from the
machine that made them (`-From`; not needed when they are already in the folder `-Calls`), plays each through
`lca replay-live --consent-confirmed --device cuda`, so the result can only come from
the graphics card, and writes the results to a file whose path it prints. The model must be on
the laptop already; the download is off unless `-AllowDownload` is given. `replay-live` now
also takes `--model` and names the device that ran. The script has not been run yet: there is
no PowerShell on the home server.

## Tests

`tests/test_live_transcript.py`, with a stand-in for the model:
- the draft follows the audio, each pass replaces only its own window, and a line that
  crosses into the next window is kept whole;
- passes run on a beat, and speech no pass saw is counted;
- only the window is kept in memory, and feeding never waits for a slow model;
- closing never waits for a pass, and a pass still running publishes nothing;
- hanging drafts are bounded, and only the kind of a failure is logged;
- the model loads at the first pass, and falls back to the processor while decoding;
- the recorder hands over exactly the audio it writes, also after the computer slept;
- a slow, failing, missing or unclosable model never holds up or stops a recording, and
  adds no silence to it;
- the setting is off by default and checked;
- the replay measures the delay on one clock, also after the end of the file, counts
  revisions apart, reports a draft that stopped, reads the file in pieces, and takes only
  files the recorder could have written.

The checks were tried against 14 deliberate breaks of the code (one per review finding that
a test can show); each break made a test fail.
