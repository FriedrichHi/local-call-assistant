# Transcription

Install the optional dependency and enable it in `config.toml`:

```bash
pip install -e ".[transcription]"
```

```toml
[transcription]
enabled = true
model = "small"
```

In **Settings → Speech model**, installed models come first. You can download
`tiny`, `base`, `small`, `medium` and `large-v3` from Systran on huggingface.co
(MIT license). Press **Download** to get one and try it out. **Save** switches
to it. **Live text** also offers a download for its own model, set under `[live]`.

Setup and Settings also show `tiny.en`, `base.en`, `small.en`, `medium.en`,
`large-v2` and `large-v3-turbo` if a complete copy is already here. The `.en`
models are English only. Other languages come out wrong even with detection on.
We do not recommend `large-v3-turbo`. It was fast in our test below but repeated
whole sentences. These six have no times for the call used in setup.

If you set a missing Whisper model in the file, the next transcript or live text can
download it from Hugging Face without asking again. Later runs
ask there whether it is still current, and download a newer one if there is one;
`HF_HUB_OFFLINE=1` in the environment stops that.

A recording that was processed while transcription was switched off stays "skipped". After
switching it on, run `lca retry <job>` and `lca process <job>`.

Transcription only reads the spooled audio; transcripts go to `transcripts/`
as JSON (timestamped segments) and plain text.

## CPU and GPU

`device = "auto"` (the default) tries CUDA and falls back to the CPU profile
(`cpu_compute_type = "int8"`). The manifest records which device was used.

For NVIDIA GPU transcription on Windows, install the `gpu` extra as well:

```bash
pip install -e ".[transcription,gpu]"
```

It adds NVIDIA's cuBLAS 12. CTranslate2 already bundles cuDNN.
The Windows installer downloads only cuBLAS (553 MB, 772 MB on disk).
Installing the extra with pip can also bring in NVIDIA's runtime compiler.
lca finds it by itself: while transcribing on the GPU it appends the package's
`bin` folder to its own `PATH` (Windows only; nothing outside the process
changes). An existing CUDA 12 installation on `PATH` works too and takes
priority. Without either, CUDA fails with `Library cublas64_12.dll is not
found` and `device = "auto"` falls back to the CPU.

The model is loaded only while `lca process` transcribes and is released when
it finishes; nothing stays running in the background.

To force a device, set `device = "cpu"` or `device = "cuda"`; a forced device
does not fall back.

## Measured

2026-11-16, Windows 11, RTX 4060 Laptop GPU (8 GB), a 194-second synthetic
English clip, model already downloaded, time for load plus transcription:

| Model | Device | Time | Result |
|---|---|---|---|
| small | CPU int8 | 103 s | correct |
| small | GPU float16 | 21 s | correct |
| large-v3-turbo | GPU float16 | 16 s | repeated whole sentences on this clip |
| large-v3 | GPU float16 | 61 s | correct |
| large-v3 | CPU int8 | 380 s | correct |

With a GPU, `large-v3` is the most accurate model at about a third of real
time. Real German and English calls have not been measured yet. A first download can
be large (small about 0.5 GB, large-v3 about 3 GB). On Windows
without symlink rights, the Hugging Face cache stores copies instead of links
and warns about it; that only costs disk space.

## Who spoke

In Settings, **Mark who spoke: You / Them** starts off. It can take up to
twice as long. It works on calls this app recorded with two channels.
**You** is the microphone and **Them** is the computer sound. The page,
text file and note show these marks. Files you add and old transcripts
stay as they were. An older second computer leaves the marks out.

The app skips silent channels. It keeps a close echo on **Them** when the
whole line matches. Short or uncertain repeats may stay. A summary can now
include words that were hard to hear when both sides spoke at once. The
filter gets the words from both sides without the marks. Ask still uses
the live text.

## Tell voices apart

In **Settings → Voices**, choose **Download** (68 MB from GitHub, 104 MB
on disk). Then turn on **Tell voices apart: Speaker 1, 2, 3** and save.
This sets `speakers = true` under `[transcription]`. It starts off. Neither
turning it on in the file nor making a transcript starts the download.

The app checks the model size and SHA-256 before each use. After transcription
it listens locally for changes of voice. With **You / Them** on a two-channel
call recorded here, **You** stays and only **Them** gets numbers. Otherwise
it listens to the mix. It leaves out numbers if it finds just one voice.
If the model is missing or fails, the page explains why the transcript has
no numbers.

Local transcripts can split at word boundaries. Each new piece needs at
least two words and 0.6 seconds. Without matching word times, including
transcripts from a second computer, a whole line gets one number. This can
miss a change in the middle. The speaker step sends nothing.

On the recording page, **Play voice** plays the longest stretch the person
spoke alone, if there is one. The time beside the field includes overlaps.
Enter a name and leave the field to change all their lines. Clear it to
restore the number. If one person got two numbers, give both the same name.
The text file and note keep the numbers. Summaries get the words without
these labels or names.

The app keeps turn times and numbers in the transcript. Names stay in a
separate file beside it for this recording only. A new transcript, withdrawal
or deletion removes the names. The app saves no voice sample, profile or
embedding and never tries to recognise anyone across calls.

### How often it was right

For turns of two seconds or longer in invented calls with two to four people
and little overlap, the model picked the right person 98–100% of the time in
German and 92–100% in English. In an invented one-hour English call with four
people it was 86%. In real meetings it got 89–91% right, falling
to 81–83% with 27% overlap. These figures measure turns with known boundaries.
Short replies and lines containing two voices can be harder.

**It is unreliable when several people talk over each other.** In finished
transcripts of invented calls with four people and 27% overlap, 22% of the
speaking time in German and 34% in English stood under the wrong person. With
two or three people it was 1–4%. Play a line to check who said it.

It sometimes invented an extra speaker, including nine seconds in a
one-person German call and a fifth person in some four-person English calls.
It merged two people in one real meeting. It can tell at most eight voices
apart.

## Names and terms

In Settings, enter one name or term per line and choose **Save**. The list
starts empty. You can enter up to 40 lines of 60 characters each. Put the
most important ones first. A long list may be cut short, especially in
languages where a word takes many pieces. The list does not set the language.
English-only models still write English. To leave room for hints, the model
starts each new stretch of audio without the words from the last one.

The list stays in the settings file on this computer. Only final transcripts
made here use it. It does not go to the second computer or into live text.
A listed word can appear even when nobody said it. If it appears in the
transcript, the usual filter checks it before a summary. The transcript
file records whether hints were used, without copying the list.
