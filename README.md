# Local Call Assistant

Turns a call into a transcript on your own computer, and into a short summary if you
want one. It records nothing and processes nothing until you have confirmed that
everyone agreed.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/page-dark.png">
  <img src="docs/images/page-light.png" width="700" alt="The page: the question whether everyone has agreed, with no answer ticked and the start button switched off, and below it a list of recordings. One waits for consent, two have a transcript, one had its consent withdrawn.">
</picture>

*Invented recordings, and a simulated microphone. More [pictures](#more-pictures) below.*

## Is it for you?

**Probably, if** you want transcripts of your own calls, don't want to hand the audio to
a service, and are fine with Python and a command line for the installation.

**Not yet, if** you need an installer, a recorder for macOS or Linux, names next to who
said what, or something that has been proven on many real calls. It's a young project by
one person, version 0.1.

## What works, and what is experimental

| | State |
|---|---|
| Add a recording from any recorder or phone, transcribe it, read it on a local page | works; tested on Linux, the command line on Windows too |
| Consent for each recording: held without it, can be withdrawn, can be deleted | works |
| [Transcription](docs/transcription.md) with Whisper, on the processor or an NVIDIA graphics card | works |
| **[Recording on Windows](docs/recording.md)**, microphone and computer sound together | **experimental**: tested with simulated devices only, not yet on real calls |
| [Summaries](docs/summaries.md) by Claude, without surnames and contact details | works, off by default; the filter **misses details**, see below |
| [Use from a phone](docs/phone.md) over a private network | tested in a browser at phone size, not on a real phone |
| [Transcription on a second computer](docs/homeserver.md) of yours, over SSH | works, off by default |
| Draft notes in an [Obsidian](https://obsidian.md) folder | works, off by default |
| macOS | never tested; there is no recorder for it |

## Install

You need Python 3.11 or newer and git. On Debian and Ubuntu also `sudo apt install python3-venv`.

**Linux** (macOS should be the same, but is untested, and the settings file has another
place there)

```bash
git clone https://github.com/FriedrichHi/local-call-assistant.git
cd local-call-assistant
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[transcription]"

# Transcription is off until you switch it on:
mkdir -p ~/.local/share/local-call-assistant
printf '[transcription]\nenabled = true\nmodel = "small"\n' > ~/.local/share/local-call-assistant/config.toml
```

**Windows** (PowerShell)

```powershell
git clone https://github.com/FriedrichHi/local-call-assistant.git
cd local-call-assistant
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[transcription,recording]"

# Transcription is off until you switch it on:
mkdir -Force "$env:LOCALAPPDATA\local-call-assistant" | Out-Null
"[transcription]", "enabled = true", 'model = "small"' | Set-Content "$env:LOCALAPPDATA\local-call-assistant\config.toml"
```

`lca status` prints where the settings file belongs on your computer. All settings are in
[architecture](docs/architecture.md#configuration-configtoml).

## Try it

Start with a voice memo of your own, so that nobody has to be asked:

```bash
lca ingest --only-me --min-age 0 "voice memo.wav"
lca process          # the first time this downloads the speech model, about 0.5 GB
lca serve            # opens the page: play it, read the transcript, delete it
```

For a call from another recorder, ask first, then:

```bash
lca ingest "call.wav"                   # stored, and held until you confirm
lca status                              # shows its ID
lca consent <ID> --everyone-agreed      # only if everyone did
lca process
```

Or do all of it on the page. On Windows the page also has a
[record button](docs/recording.md); do the two checks described there before you rely on it.

## Consent

Recording people without their agreement is a crime in some countries. The program can't
know whether they really agreed, so it does what a program can do:

- It asks for every recording, with nothing ticked beforehand. No setting turns that off.
- Without a yes, no recording starts, and an added file is only stored.
- Consent can be withdrawn. The transcript and the summary are then removed, and the audio
  is held until you delete it.
- The answer, its time and your remark are kept with the recording.

[Privacy and consent](docs/privacy-and-consent.md) has a sentence to read out, in English and
German, and says what the program can't undo. Following the law, contracts and workplace rules
stays your responsibility.

## What leaves your computer

| What | When | Where to |
|---|---|---|
| nothing about your calls | by default | |
| the question whether the speech model is current, and its download the first time | when it transcribes | huggingface.co |
| the text, without most surnames and contact details | only if you switch summaries on, and only for recordings you left ticked | Claude, or your own Hermes server and the AI provider behind it |
| the audio | only if you switch on transcription on a second computer | that computer, over SSH |

**The text for a summary is not anonymous.** First names, companies and places stay, and the
filter misses details: on invented calls made difficult on purpose, 58 of 196 surnames and
contact details got through (23 December 2026). You can see the exact text with
`lca preview <ID>` before anything is sent, and on the page afterwards. If the filter can't
run, nothing is sent. More in [summaries](docs/summaries.md).

The program doesn't encrypt its files. Use disk encryption.

## Compared with a cloud note taker

Services differ, so this describes the usual kind that joins a call or gets the audio.

| | Usual cloud note taker | This program |
|---|---|---|
| Where the audio goes | to the provider | stays with you, unless you set up a second computer |
| Who transcribes | the provider's servers | your computer, so speed depends on it |
| In the call | often joins as a visible guest | records what your computer plays; the others see nothing, so **you** have to tell them |
| Who said what | often yes | no |
| Setting up | an account | Python and a command line |
| Teams, calendar, search across calls | often yes | no |
| Cost | often a subscription | free; summaries need a Claude subscription or a Hermes server |

## More pictures

<details>
<summary>A finished call, with the summary and the exact text that Claude was given</summary>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/call-dark.png">
  <img src="docs/images/call-light.png" width="700" alt="An invented call: the summary, below it the text Claude was given with placeholders for a surname and a phone number, the full transcript and the consent.">
</picture>
</details>

<details>
<summary>While it records (simulated sound devices)</summary>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/recording-dark.png">
  <img src="docs/images/recording-light.png" width="700" alt="A red bar with a running clock, a level for each side, and the buttons Pause and Stop and save.">
</picture>
</details>

<details>
<summary>At phone size</summary>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-page-dark.png">
  <img src="docs/images/phone-page-light.png" width="260" alt="The list of recordings at phone size.">
</picture>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-consent-dark.png">
  <img src="docs/images/phone-consent-light.png" width="260" alt="The consent question for one recording at phone size.">
</picture>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-call-dark.png">
  <img src="docs/images/phone-call-light.png" width="260" alt="A finished call at phone size.">
</picture>
</details>

## Guides

[The page](docs/page.md) ·
[Recording on Windows](docs/recording.md) ·
[Transcription and graphics cards](docs/transcription.md) ·
[Summaries](docs/summaries.md) ·
[Phone](docs/phone.md) ·
[Second computer](docs/homeserver.md) ·
[Privacy and consent](docs/privacy-and-consent.md) ·
[How it's built](docs/architecture.md)

## Taking part

[Contributing](CONTRIBUTING.md) · [Reporting a security problem](SECURITY.md) ·
[Changes](CHANGELOG.md)

Please never attach a real recording or transcript to an issue.

## License

MIT, see [LICENSE](LICENSE). The libraries and models it downloads have
[their own licences](docs/third-party.md).
