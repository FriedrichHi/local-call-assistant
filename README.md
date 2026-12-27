# Local Call Assistant

Turns a call into a transcript on your own computer, and into a short summary if you
want one. It records nothing and processes nothing until you have confirmed that
everyone agreed.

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

[How the filter was measured](docs/privacy-bench.md) · [Preview before sending](docs/summaries.md#read-it-before-it-is-sent)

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
  process the recording any more. The file stays. Playback requires renewed consent.
- Summaries start off. Tick the box for this recording or use `--summary`. For a second computer, include `--send-audio-to HOST` on the command line.
- The answer, its time and your remark are kept with the recording.

What it can't undo: a finished note in Obsidian (it holds the whole transcript), the original
file you added, your backups, and text that was already sent. [Privacy and
consent](docs/privacy-and-consent.md) says more, and has sentences to read out in English and
German. Following the law, contracts and workplace rules stays your responsibility.

## What leaves your computer

Call content stays local by default. A missing or changed destination holds the affected transfer until you confirm again. Check the settings and restart after changing them.

| Destination or feature | What can leave and when |
|---|---|
| Claude summaries | With your separate yes, the Claude program sends filtered text, job ID, instructions and model choice after transcription, on later approval, retry or recovery. |
| Hermes summaries | On the same occasions, the configured Hermes server receives filtered text, job ID, instructions, model and authorization. Its provider can receive the text. |
| Ask | With live help agreed, pressing Ask sends Claude filtered speech and speaker labels from up to 90 seconds since the latest yes, plus up to five filtered passages and titles, including ticket names and IDs. These can be results you ticked in Search everything. Client material also needs permission in the settings. |
| Web | Claude receives your confirmed words and a search instruction. Private words you confirm twice go too. Claude controls the actual query. This app cannot verify it. Opening a result contacts that website. |
| Claude usage data | Claude can send usage and error reports to Anthropic and its providers. Its settings file is excluded. The app passes through DISABLE_TELEMETRY, DISABLE_ERROR_REPORTING, DO_NOT_TRACK and CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC. |
| Second computer | With remote transcription enabled and approved, SSH carries the complete audio or video file, checksum, model, language and processing options to the configured host. |
| Plane | Packing, Search everything and lca package can send your API key, workspace and project IDs and requests for ticket pages and optional comments to Plane. These requests contain no call text. |
| Cloud storage | Reading an allowed file stored online can cause your sync service to fetch it. A synced or network notes folder can share the entire transcript, restored summary details, consent remark, file path and checksum, even if you later withdraw. |
| Signed-in devices | Phones and other signed-in devices can receive recordings, file names, remarks, consent and processing status, transcripts, summaries, filtered summary text, errors and sometimes the full path of a retained note. They can upload files, confirm recording consent, change summaries, withdraw and delete. |
| Hugging Face | Speech model checks and downloads can occur during setup, final or live transcription, replay and remote transcription. Summaries, preview, Ask, Web suggestions and searches can fetch the name model, even before search confirmation. The separate large-model script downloads files too. Requests can carry library versions and an existing login. |
| Windows setup and updates | Setup downloads uv and sometimes Python from GitHub, recording and GPU libraries from package indexes and the chosen speech model from Hugging Face. Updates contact the configured Git remote or GitHub for the project page and ZIP. |
| Microsoft | The app and practice kit disable ONNX Runtime usage reports by default. An explicit ORT_DISABLE_TELEMETRY setting takes precedence. Update the remote computer too. |
| Optional scripts | Test-RecorderInstaller.ps1 checks GitHub release information. Measure-LiveText.ps1 can copy invented calls over SCP and optionally download models. |

[How to turn off usage reports](docs/privacy-and-consent.md#what-leaves-this-machine).
[Preview the filtered text](docs/summaries.md#read-it-before-it-is-sent) before allowing a summary. If filtering fails the summary is held.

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
