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

"Works" means that it has automatic tests and was tried by hand with invented calls. Nothing
here has been proven on many real ones.

| | State |
|---|---|
| Add a sound or video file (wav, mp3, m4a, mp4, ogg, flac and others), transcribe it, read it on a local page | works on Linux; on Windows only the command line was tried |
| Consent for each recording: held without it, can be withdrawn, can be deleted | works |
| [Transcription](docs/transcription.md) with Whisper, on the processor or an NVIDIA graphics card | works |
| **[Recording on Windows](docs/recording.md)**, microphone and computer sound together | **experimental**: tested with simulated devices only, not yet on real calls |
| [Summaries](docs/summaries.md) by Claude, after a filter for surnames and contact details | works, off by default; the filter **misses some**, see below |
| **Live help during a call** on Windows: a [rough live text](docs/live-transcript.md), a search in [your own notes](docs/live-help-package.md), and [short answers and a web search](docs/live-help-cards.md) by Claude at the press of a button | **experimental**, off by default: tested with invented calls and stand-ins, not yet on a real call |
| [Use from a phone](docs/phone.md) over a private network | tested in a browser at phone size, not on a real phone |
| [Transcription on a second computer](docs/homeserver.md) of yours, over SSH | works, off by default |
| Draft notes in an [Obsidian](https://obsidian.md) folder | works, off by default |
| macOS | never tested; there is no recorder for it |

## Install

### Windows, with a click

No command line needed. Download the project (the green Code button on GitHub, then
Download ZIP, and unpack it) and double-click `Call Assistant.cmd` in its folder. It asks
before it downloads anything, sets itself up with its own Python, switches transcription
on, and puts a Call Assistant icon on the desktop and in the Start menu. No administrator
rights are needed. See [start with a click](docs/launcher.md), also for updating and
removing it.

### With commands

You need git and Python 3.11 to 3.14. On Debian and Ubuntu also
`sudo apt install python3-venv`.

**Linux** (macOS should be the same, but is untested)

```bash
git clone https://github.com/FriedrichHi/local-call-assistant.git
cd local-call-assistant
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[transcription]"
```

**Windows** (PowerShell)

```powershell
git clone https://github.com/FriedrichHi/local-call-assistant.git
cd local-call-assistant
py -3.12 -m venv .venv            # or another version from 3.11 to 3.14
.venv\Scripts\Activate.ps1
pip install -e ".[transcription,recording]"
```

If PowerShell refuses to activate, skip that line and write `.venv\Scripts\pip` and
`.venv\Scripts\lca` instead of `pip` and `lca`. These commands were not run on a fresh Windows
computer yet; please say if one fails.

### Switch transcription on

It is off until you do. `lca status` prints a line "config file" with the place of the settings
file. The folder is there after that, the file isn't: create it with a text editor and write
into it:

```toml
[transcription]
enabled = true
model = "small"
```

All settings are in [architecture](docs/architecture.md#configuration-configtoml).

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
- Consent can be withdrawn. The program then removes its transcript and summary and doesn't
  process the recording any more. You can still play it until you delete it.
- A summary by an AI service is a separate choice for each recording. Once you have switched such
  a service on, that choice starts as yes; untick it, or add `--no-summary`.
- The answer, its time and your remark are kept with the recording.

What it can't undo: a finished note in Obsidian (it holds the whole transcript), the original
file you added, your backups, and text that was already sent. [Privacy and
consent](docs/privacy-and-consent.md) says more, and has sentences to read out in English and
German. Following the law, contracts and workplace rules stays your responsibility.

## What leaves your computer

| What | When | Where to |
|---|---|---|
| nothing about your calls | by default | |
| the question whether the speech model is current, and downloads of models | when it transcribes; once more for a summary or its preview, for the model that finds names | huggingface.co |
| usage data about the Claude program itself, without your text | only if Claude writes summaries or live help for you; [how to switch it off](docs/privacy-and-consent.md#what-leaves-this-machine) | Anthropic, the maker of Claude, and its service providers |
| the text, after a filter that takes out most surnames and contact details | only if you switch summaries on, and only for recordings you left ticked; then right after the transcription | Claude, or your own Hermes server and the AI provider behind it |
| the last 90 seconds of the live text and up to five passages of your notes, after the same filter | only if you switch live help on, everyone in that call has agreed to it, and you press **Ask** | Claude |
| the search words that you see and confirm | the same, when you press **Web** | Claude, which searches the web with them |
| the question for a project's tickets, with your key | only if you set up Plane for live help and pack a project | your Plane server; nothing of the call |
| the whole recording file | only if you switch on transcription on a second computer | that computer, over SSH |
| recordings with file names and remarks, transcripts and summaries | only if you set up the page for your phone | devices you signed in |

Earlier versions, up to 26 December 2026, also let a library, Microsoft's ONNX Runtime, send usage
data to Microsoft when they transcribed. That is its default. What was sent was not measured. It
is switched off now; an installation from before needs the update:
[more](docs/privacy-and-consent.md#what-leaves-this-machine).

**The text for a summary is not anonymous.** First names, companies and places stay, and the
filter misses details: on invented calls made difficult on purpose, 58 of 196 surnames and
contact details got through ([measured](https://github.com/FriedrichHi/local-call-assistant/pull/11)
on 23 December 2026). To read the text **before** it is sent, leave the summary off at first:
[how](docs/summaries.md#read-it-before-it-is-sent). If the filter can't run, nothing is sent.

The program doesn't encrypt its files. Use disk encryption.

## Compared with a cloud note taker

Services differ. The middle column describes a common kind, not every one; check yours.

| | Often, in the cloud | This program |
|---|---|---|
| Where the audio goes | to the provider | stays with you, unless you set up a second computer or a phone |
| Who transcribes | the provider | your computer, so speed depends on it |
| In the call | joins as a visible guest | records what your computer plays; the others see nothing, so **you** have to tell them |
| Who said what | yes | no |
| Setting up | an account | Python and a command line |
| Teams, calendar, search across calls | yes | no |
| Cost | a subscription | free; summaries need a Claude subscription or a Hermes server |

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

## Credits

The logo is in the hirler.works style: a dark green tile with white, teal and gold.

## License

MIT, see [LICENSE](LICENSE). The libraries and models it downloads have
[their own licences](docs/third-party.md).
