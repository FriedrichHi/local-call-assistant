# Start with a click (Windows)

On Windows you do not need a command line. Double-click **`Call Assistant.cmd`** in the
folder of the project. The first time it asks before it downloads anything and then sets
itself up. After that an icon on the desktop and an entry in the Start menu, both called
**Call Assistant**, open the page in a window of its own.

No administrator rights are needed, and nothing is installed outside the places named
below.

## The first start

A window lists what is missing, how large each download is, where it comes from and under
which licence. Nothing is downloaded before you press **Yes, set it up**.

| Part | Download | From | Licence |
|---|---|---|---|
| uv, the program that fetches the other parts. Skipped if you have uv 0.12 or newer | 16 MB | [github.com/astral-sh/uv](https://github.com/astral-sh/uv), version 0.14.0, checksum checked | MIT or Apache-2.0 |
| Python 3.14, a copy of its own. Skipped if you have Python 3.14; yours is used and not changed | about 25 MB | [python-build-standalone](https://github.com/astral-sh/python-build-standalone), fetched by uv | Python licence (PSF) |
| Window parts for the source launcher | size not measured | PyPI and NuGet | MIT and BSD-style |
| Speech and recording parts: faster-whisper, CTranslate2, PyAV, ONNX Runtime, PyAudioWPatch, pypdf for PDF text and what they need, 26 packages | 92 MB | [pypi.org](https://pypi.org) | MIT, BSD and Apache-2.0. PyAV contains FFmpeg, which has LGPL and GPL parts |
| Graphics card parts, only with an NVIDIA card: cuBLAS (772 MB on disk) | 553 MB | [pypi.org](https://pypi.org) | NVIDIA's own, **not open source** |
| A Whisper speech model, the one you choose. Skipped if it is on the computer already | 75 MB to 2.9 GB | [huggingface.co/Systran](https://huggingface.co/Systran) | MIT |

Every package is pinned to one version and checked against its checksum
(`launcher/windows/requirements.txt`, `requirements-window.txt` and `requirements-gpu.txt`). A file that differs is
not installed.

**Graphics card.** An NVIDIA card is found by itself and tried out once at the end of the
setup. With 7 GB of memory or more the window suggests the model `large-v3`, from 4.5 GB
`medium`, otherwise and without a card `small`. If the card cannot be used, the processor
takes over, during the setup and later for every transcript. You can choose another model
in the window, and later under Settings on the page.

**The two icons.** The window has two tick boxes, *Icon on the desktop* and *Entry in the
Start menu*. Both are ticked; untick what you do not want. You can change both later
under Settings on the page. Without them, start the program with `Call Assistant.cmd`.
If an icon with that name exists already and belongs to something else, it is left as it
is and the setup says so.

**Where things go.**

- `.call-assistant` inside the folder of the project: the Python environment, the copies
  of uv and Python if they were needed, downloaded packages, a log and a record of the setup.
- The speech model: the folder where Hugging Face keeps models for all programs
  (`%USERPROFILE%\.cache\huggingface`).
- Your recordings, transcripts and settings: the runtime folder, as described in
  [architecture](architecture.md#runtime-folder). The setup creates `config.toml` there with
  transcription switched on and the chosen model, unless the file exists; then it is kept.
- The two icons, and one line in the Windows list of installed apps.

**If it fails**, the window says why in plain words and what to do next: no connection,
disk full, a download that is not the expected file, or a speech model that cannot be made
ready. *Try again* goes on where it stopped; what is downloaded is kept. *Show details*
opens the log, `.call-assistant\logs\setup.log`.

## Every day

- **Start:** the icon, the Start menu or `Call Assistant.cmd`. No console window opens.
- **Already running:** a second click only brings the window to the front. It never starts
  a second copy.
- **Port taken:** if another program uses the port of the page, the page runs on a free one
  this time and says so at the top.
- **Close:** close the window. The program ends about 20 seconds later, unless something
  is being recorded, written or downloaded. With **Settings → Calls → When
  a call starts → Ask me** active for any program, it stays on so it can ask.
  Click the tray icon or open Call Assistant again to see the page.
- **Start with Windows** in **Settings → Calls** is off by default. Only the
  installed program offers it. Choose **Ask me** for at least one ticked
  program, either at the top or in that program’s own choices. At sign-in
  only the tray icon appears. Open the page from the icon or the Start
  menu. A yes in the call question also opens it. Signing in never starts
  a recording.
  - Saving Settings updates an older startup command to use `--background`.
    A second launch with that flag leaves the running program alone.
    Without a program to watch, or during setup, an update or a settings
    error, it exits quietly. Open Call Assistant normally to see what
    needs attention.
  - Untick the option or turn off the last **Ask me** start choice and
    save to remove the `LocalCallAssistant` entry under
    `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. Uninstalling
    removes it too. This affects only your account.
- **Quit:** the button at the top right ends it at once.
- **During a recording**, Quit asks whether to stop and save first. Closing
  the Windows app window asks too, with Cancel selected. **OK** asks the
  recorder to stop and save the call shown. The window closes once the stop
  is confirmed, and saving can go on after that. With no reply within four
  seconds it closes only if the page shows that this recording is being
  saved. Otherwise, or after an error, the window stays open and says that
  the recording may still be running. Close
  it again to leave without stopping. If the page itself no longer responds,
  the window closes: after one second without a question, or five seconds
  after **OK**.
  Use the icon to return and check. After 30 seconds without any responding
  page the [recorder](recording.md) stops and saves automatically. Update
  and Remove refuse while a recording runs.
- **While a transcript or summary is written**, Quit asks too. That work is tried again
  the next time, unless it was tried too often before.

## The page window

The Windows app uses Microsoft WebView2. If it is already installed, there is
nothing to do. Otherwise, when you first ask for the page, setup offers to
install it for your account without administrator rights. Microsoft's 2 MB
installer downloads the engine. We don't know the online size. Microsoft's full
offline installer is about 295 MB. Programs share WebView2 and it stays when you
remove Local Call Assistant. Declining skips the download.

If the window cannot start, **Open in browser** opens the local address in your
usual browser with a [one-time sign-in code](page.md#signing-in).
**Not now** opens nothing. External links say “opens in your browser”. Only an HTTPS
link you activate can leave the window.

The app keeps the window's data in `page-window` in your runtime folder. The
old `window` folder of earlier versions stays until you delete it. Settings
shows it under **What runs and where**.
[Privacy and consent](privacy-and-consent.md#the-page-on-windows) explains what
could have synced and what goes to Microsoft. An installer update restores a
window if the running program reported one. A hidden program stays hidden.
Versions before beta 9 could not report a window. When updating one of
those versions, the last page offers **Open Local Call Assistant now**.
It is ticked if setup closed the program. Silent updates skip that question.

### Other systems and the command line

`lca serve` shows the address. In a terminal, press Enter to open it in your
browser. Without a terminal or with `--no-browser`, it opens nothing. This
also applies on Windows. The Mac window is **not tested, not promised**.

The Linux window is off by default pending a desktop trial. For that trial use
a Python environment that can import the distribution's GTK 3, PyGObject and
WebKitGTK 4.1 bindings. Install `.[window]` and run
`LCA_PAGE_WINDOW=1 lca serve` from a terminal. The optional helper uses
pywebview 6.2.1 with an ephemeral WebKit context. It unregisters the script
message channel and skips bridge injection. No Python methods are exposed.

## Settings on the page

The **Settings** button changes what you would otherwise edit in `config.toml`:

- transcripts on or off, the speech model, the language, graphics card or processor
- the live text while recording, on or off ([live text](live-transcript.md))
- summaries by Claude on or off
- live help on or off; each call still asks, and starts with it off ([live help](live-help-package.md))
- the folder for draft notes
- the two icons

**Speech models.** The installed program’s setup lists **On this computer** first.
**Installed, no download** means the model is already here. The suggestion still
depends on your graphics card. The summary counts only what needs downloading.

In Settings, pick a model under **Speech model**. Installed models come first.
For a missing one, check the size, source and license, then press **Download**.
You can close the window and come back to see progress or cancel. Files already
on disk stay there, even unfinished ones. Removing the program leaves models
downloaded in Settings alone.

Wait for the try-out, then choose **Save** to change models. If another computer
writes the transcript, it uses its own copy. **Live text** has its own model.
Download it there before a call. Its name is still chosen in the file. A missing
model named in the file can download with the next transcript or live text
without asking again.

Only one model downloads at a time. Start before recording or after saving.
You can start a call during a download. The try-out waits for the recording
and transcript to finish. Quit and restart ask before stopping the download.

The program starts again by itself to use new settings, and refuses while a recording runs.
Still only in the file, which Settings can open for you:

- the port of the page, and its address for a phone (`[page]`)
- the speech model of the live text, and how often it is written (`[live]`)
- where live help finds its list of clients and sources, tickets from Plane, and the Claude model
  for its cards (`[live_help]`)
- transcription on another computer (`[homeserver]`)
- summaries through a Hermes server (`[hermes]`)
- which Claude command and model write the summary, and how long they may take (`[claude]`)
- how exactly the speech model calculates (`compute_type` under `[transcription]`)
- how often a failed step is tried again (`max_attempts`)
- how old a file must be before a folder import takes it (`ingest_min_age_seconds`)

## Update

Double-click `launcher\windows\Update Call Assistant.cmd`.

- If you got the project with git, it closes the program (never during a recording),
  fetches the new version and waits for you to start it again. If the new version needs other packages, the
  window of the first start shows them and asks.
- If you downloaded the project as a file, it cannot fetch by itself. It shows the four
  steps instead: close, download the newest version, unpack it over the folder, start.

Your recordings and settings are not in the project folder and are kept.

## Remove

Windows Settings, Apps, Installed apps, **Call Assistant**, Uninstall. Or double-click
`launcher\windows\Remove Call Assistant.cmd`. It asks first and then removes:

- both icons and the line in the Windows app list, if they are the ones of this folder
- what the setup put into the folder `.call-assistant`. Other files in it are kept, and
  the removal says so. A part that has recordings in it is never deleted this way
- if ticked (it is, by default): the speech models this setup downloaded as a whole.
  Models that were on the computer before, even in part, are never removed
- if ticked (it is not, by default), and after a second question: your recordings,
  transcripts and settings in the runtime folder

It refuses during a recording, while Call Assistant is still running and cannot be
closed, and while any Call Assistant, however it was started, uses the same runtime
folder. Setting up, updating and removing happen one at a time: a second one only says
that the first is still open.

The folder of the project itself stays; delete it yourself. Nothing else on the computer
was changed.

## What was tried, and what was not

Tried by hand on one laptop with Windows 11, Python 3.14 and an NVIDIA RTX 4060, with
invented sound only: first start from a clean folder, with and without graphics card, with
uv and Python of the computer and with downloaded ones; a second click; a taken port; no
internet; closing and quitting during a recording; settings; update with git and of a
downloaded copy; remove, also with files of others in the folder and with an icon name
that was taken.

A folder that was downloaded with a browser: Windows marks its files as coming from the
internet and asks before it runs `Call Assistant.cmd`, *The publisher could not be
verified. Are you sure you want to run this software?* Press **Run**. The scripts then run
as usual, and the icons the setup makes do not ask.

The WebView2 window and missing-runtime setup still need Windows trials.

## For developers

The launcher is `Call Assistant.cmd` and the PowerShell scripts in `launcher/windows`,
written for the Windows PowerShell 5.1 that every Windows has. `Parts.psd1` holds the sizes,
sources and licences shown in the window. The program side is
`local_call_assistant.desktop` (`python -m local_call_assistant.desktop`).

To try the launcher without touching your own setup, set these before starting it:

| Variable | Effect |
|---|---|
| `LCA_HOME` | another runtime folder. Not inside `.call-assistant`: the setup replaces what is in there, and refuses |
| `LCA_LAUNCHER_NAME` | another name for the icons and the app list entry |
| `LCA_SETUP_MODEL` | the suggested speech model |
| `LCA_SETUP_NO_GPU` | behave as if there were no graphics card |
| `LCA_SETUP_OWN_UV` | download uv even if one is installed |
| `UV_PYTHON_PREFERENCE=only-managed` | download Python even if one is installed |
| `HF_HOME` | another folder for speech models |

To pin newer packages, compile `requirements.txt` again with
`uv pip compile --generate-hashes --python-version 3.14 --python-platform x86_64-pc-windows-msvc`
from the `transcription`, `recording` and `summaries` extras, and `requirements-gpu.txt` from
the `gpu` extra, then update the sizes in `Parts.psd1`.

## Updates after using the Windows installer

Open **Settings**, then **Version and updates**. You can check once or allow a
daily check. Without your yes the program does neither. GitHub sees your internet
address. A check can miss a release that GitHub does not show. The time of the
last check is in Settings.

**Get the update** downloads the installer. Starting a recording stops the
download. **Later** hides that version until you check by hand. **Install and
restart** gives the program about a minute to close and reopen. When new speech
parts are needed, the program asks to download them when it opens. You cannot
record until setup finishes. The download stays under
`%LOCALAPPDATA%\LocalCallAssistant-Updates`, outside the program and recordings.

If you choose the graphics card again, setup checks and keeps the same version
of cuBLAS. It leaves out the extra NVIDIA package that earlier versions installed.
With your speech model already on the computer, that means a 92 MB download for
speech and recording parts. If cuBLAS has changed or fails the check, setup shows
the extra 553 MB and asks again before downloading it.

If the program does not open, start the installer again. Recordings and settings
are kept elsewhere. You can get the installer from the
[release page](https://github.com/FriedrichHi/local-call-assistant/releases/latest).
The program checks a signed description before it installs an update.
Authenticode is separate and still missing. Windows may show a warning even
with Authenticode.

A copy started from the source folder has no built-in checks. Use
`launcher/windows/Update-CallAssistant.ps1` or update your checkout with Git.
