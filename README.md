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
| **[Recording on Windows](docs/recording.md)**, microphone and computer sound together | **experimental**. Device changes have been tested with simulated sound only |
| [Summaries](docs/summaries.md) by Claude, with a filter for contact details and optional surname removal | works, off by default; the filter **misses some**, see below |
| **Live help during a call** on Windows: a [rough live text](docs/live-transcript.md), a search in [your own notes](docs/live-help-package.md), and [short answers and a web search](docs/live-help-cards.md) by Claude at the press of a button | **experimental**, off by default: tested with invented calls and stand-ins, not yet on a real call |
| [Use from a phone](docs/phone.md) over a private network | tested in a browser at phone size, not on a real phone |
| [Transcription on a second computer](docs/homeserver.md) of yours, over SSH | works, off by default |
| Draft notes in an [Obsidian](https://obsidian.md) folder | works, off by default |
| macOS | never tested; there is no recorder for it |

On Windows, **Settings → Calls** lets you choose which programs count.
[Ask me when a call starts](docs/recording.md#when-a-call-starts) is off by
default. It keeps Call Assistant running when you close its page and asks
once. Recording starts only after you confirm consent.

Windows can [stop and save when a call seems over](docs/recording.md#when-a-call-ends).
This is experimental and on by default. It can miss the end or stop too soon.
Use **Keep recording** during the warning, or choose **Ask me** or **Do nothing**
in **Settings → Calls → When it ends**.

Before your first call, open **Settings**, then **Live help**. Use **Clients and sources**
to [make a list](docs/live-help-rule.md) of folders and Plane projects. Review what each
call can use before you save. Saving leaves the live help switch alone. Press **Check live help**
to see what is missing. Under **Live text** you can download its speech model.
Download the name model under **Live help** (355 MB from huggingface.co,
AFL-3.0) if Ask or Web will take names out. Only **Try Claude with an invented sentence** contacts
Anthropic during the check. [How the check works](docs/live-help-cards.md#before-a-call).

**Take names out before text is sent** is on by default for Ask and summaries.
Change it in Settings. A client’s own choice in **Clients and sources** overrides
the default for both Ask and summaries. Each yes keeps the choice people heard.
Web has its own switch, also on.

Beta 3 and older refuse a clients file that contains `remove_names`. Choose **As the default**
for every client and save the list before going back a version.

During a call, press **/** to [ask about the call or your notes](docs/live-help-cards.md#ask).
Enter sends your question. Shift+Enter adds a line. Leave it empty for a card about
the last 90 seconds. Open **What was sent** on a card to see the filtered text.

## Install

### Windows, with a click

No command line needed. Download the project (the green Code button on GitHub, then
Download ZIP, and unpack it) and double-click `Call Assistant.cmd` in its folder. It asks
before it downloads anything, sets itself up with its own Python, switches transcription
on, and puts a Call Assistant icon on the desktop and in the Start menu. No administrator
rights are needed.

For now its page opens in a Microsoft Edge window without tabs (or Chrome). If you sign in
to Windows with a Microsoft account, Edge can sign in there too, and your browser extensions
can then read the page. A window of the program's own is being prepared.

See [start with a click](docs/launcher.md), also for updating and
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
lca process          # a missing model set in the file can download without asking, about 0.5 GB for small
lca serve            # opens the page: play it, read the transcript, delete it
```

For a call from another recorder, ask first, then:

```bash
lca ingest "call.wav"                   # stored, and held until you confirm
lca status                              # shows its ID
lca consent <ID> --everyone-agreed      # only if everyone did
lca process
```

Or do all of it on the page. On Windows, check the microphone and speakers shown
before you start. Wrong device? Press **Change** beside its level, even while
paused. The call stays in one file. Try the [recording checks](docs/recording.md)
before you rely on it.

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

Call content stays local by default. For summaries, a second computer and the notes folder, a missing or changed destination holds the transfer until you confirm again. Check the settings and restart after changing them.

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
| Cloud storage | Reading an allowed file stored online can cause your sync service to fetch it. A synced or network notes folder can share the entire transcript, restored summary details, consent remark, file path and checksum, even if you later withdraw. |
| Signed-in devices | Phones and other signed-in devices can receive recordings, file names, remarks, consent and processing status, transcripts, summaries, filtered summary text, errors and sometimes the full path of a retained note. They can upload files, confirm recording consent, change summaries, withdraw and delete. |
| Hugging Face | Speech model checks and downloads can occur during setup, final or live transcription, replay and remote transcription. Settings can download speech models and the name model when you ask. A summary after a call or its preview can also download the name model. Ask, Web and Search everything never download it. The separate large-model script downloads files too. Requests can carry library versions and an existing login. |
| Windows setup and updates | Setup downloads uv and sometimes Python from GitHub, recording and GPU libraries from package indexes and the chosen speech model from Hugging Face. Updates from the source folder contact the configured Git remote or GitHub for the project page and ZIP. |
| Installed program | GitHub: if you allow the daily look for new versions, or press Check for updates, the program asks GitHub for the newest version's description. Get the update downloads the installer from there. GitHub sees your internet address. Nothing from your calls and no number of yours is sent. |
| Windows warning | The installer still lacks Authenticode. It is separate from the update signature. Even with it, Windows may show a warning. |
| Microsoft | The app and practice kit disable ONNX Runtime usage reports by default. An explicit ORT_DISABLE_TELEMETRY setting takes precedence. Update the remote computer too. |
| Optional scripts | Test-RecorderInstaller.ps1 checks GitHub release information. Measure-LiveText.ps1 can copy invented calls over SCP and optionally download models. |

Versions from before 28 December 2026 also let a library, Microsoft's ONNX Runtime, send usage
data to Microsoft when they transcribed. What was sent was not measured. An installation from
before needs the update: [more, and how to switch off Claude's own usage
data](docs/privacy-and-consent.md#what-leaves-this-machine).

**The text for a summary is not anonymous.** Even with name removal on, first names, companies and places can stay, and the
filter misses details: in 220 invented everyday calls that nobody working on the filter had read,
103 of 334 surnames and contact details got through, among them 43 of 139 surnames
([measured](docs/privacy-bench.md) on 27 December 2026). A real call can be better or worse. To
read the text **before** it is sent, leave the summary off at first:
[how](docs/summaries.md#read-it-before-it-is-sent). If the filter can't run, no text is sent for a summary.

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

## Help test it

One person makes this, with one laptop. What works there can still fail on yours, so a short
report helps, also when everything went well.

| | Tested so far |
|---|---|
| Windows 11 | one laptop with an NVIDIA card, invented calls and only a few real ones |
| Windows without a screen | the automatic tests and the installer, on GitHub's computers |
| Linux | automatic tests and adding files on Ubuntu; there is no recorder for it |
| **Windows 10, Windows on ARM** | not tested |
| **NVIDIA cards** other than an RTX 4060 | not tested; other makes aren't used, the processor does the work |
| **macOS** | not tested; there is no recorder for it |
| **A window of its own on Linux and macOS** | doesn't exist yet; the page opens in your browser |

**Ten minutes, with an invented call.** Please never test with a real one.

1. Install it as described [above](#install). Note anything that was unclear.
2. *Windows:* play an audiobook that is free to use, for example from
   [LibriVox](https://librivox.org), and start a recording. Choose "Only my own voice can be
   heard" and read a few invented sentences aloud over it.
   *Linux and macOS:* record a voice memo with a few invented sentences and add the file.
3. *Windows:* press Pause, wait, press Continue, then Stop and save.
4. Wait for the transcript. Are both sides there, and does it say roughly what was said?
5. Delete the recording again.

Then say [how it went](https://github.com/FriedrichHi/local-call-assistant/issues/new/choose).
**Issues are public.** Never add a real recording, a transcript, names, or a log file. For a
security or privacy problem, use the [private way](SECURITY.md) instead.

Some features stay marked as untested until somebody has tried them. That doesn't apply to privacy:
whatever could send call content or sign in somewhere is tested here before a version is released.

## Taking part

[Contributing](CONTRIBUTING.md) · [Reporting a security problem](SECURITY.md) ·
[Changes](CHANGELOG.md)

Please never attach a real recording or transcript to an issue.

## Credits

The logo is in the hirler.works style: a dark green tile with white, teal and gold.

## License

MIT, see [LICENSE](LICENSE). The libraries and models it downloads have
[their own licences](docs/third-party.md).
