# Changelog

There are no releases yet.

## Unreleased (0.2.0b11)

- **Tell voices apart** in Settings adds speaker numbers to final transcripts. Play a sample and name each voice for that recording. This is off by default.
  It is unreliable when several people talk over each other: lines can then
  show the wrong person.

## Test version 0.2.0b10

- Click the words or the time to play a line. The line playing is shaded.
- If the connection to the second computer drops, the recording stays here. Open it and choose **Try again**.
- Turn on **Mark who spoke: You / Them** in Settings (it is off at first) to see which words came from the microphone and which came from the computer.
- In **Names and terms**, add spelling hints for final transcripts on this computer.

## Test version 0.2.0b9

- **A window of its own on Windows**. Local Call Assistant now has its own
  name and icon on the taskbar. It opens without starting your browser.
  According to Microsoft, with the settings we use, WebView2 does not sign
  you in with your Windows account or load your browser extensions.
- The app asks before it ever uses your browser. If WebView2 is missing,
  the app also asks before installing it.
- The old browser folder is no longer used, but it stays on your computer
  until you delete it. It can hold synced browser data. Settings shows
  where it is, under "What runs and where", and opens it for you. Settings
  refuses a new notes folder inside either window folder.
- The app remembers your microphone and speakers. If you choose OK when
  closing the window during a recording, it asks the recorder to stop
  and save. Saving can go on after the window has closed. If the stop isn't
  confirmed, the window stays open and says so. The app no longer
  reopens a page you closed on purpose.
- If the second computer, notes folder or summary service changes, the
  page asks again before you record or add a file. Your file stays
  selected unless you save settings on the same page.
- You can use the address printed by `lca serve` while the browser question
  is still open. Press Enter to open the browser.
- A reminder the page asks for by itself no longer makes an update say "Wait
  for the current work to finish."

- A late yes from another page or the command line can no longer undo a
  newer refusal. Continue works only for the pause you saw.
- Live help starts with fresh sound on both sides. The recording keeps
  the earlier part of the call. After sleep the two sides start together.
  If two devices share a name and the list changes, choose again.
- The program checks permission again as a summary, Ask, Web or a note
  starts. If you switched the summary off, a new note leaves it out.
- Use `lca consent JOB --only-me --destinations` for a recording of just
  yourself to confirm where it can go without changing the other answers.
  Name the computer with `--send-audio-to` and the folder with `--notes-folder`
  when configured.
- Deleting a recording as it stops now keeps the final checksum and
  repeating the deletion succeeds.

- **Older recordings**. Before sending audio to a second computer or writing
  a transcript to a notes folder, the program asks once about unfinished
  work. The recording's page checks that the destinations, summary service
  and previous answer still match what you saw. If any changed, it shows
  them again so you can decide.
- **Pause**. Continue leaves out sound still waiting from the pause, even
  after a device change. Allow a fifth of a second before speaking again.
- **Live help**. The yes buttons show what happens to names. Web needs
  fresh search words after a change of consent and tells you when it sent
  private words you confirmed. Adding a folder clears earlier cards if it
  makes a page unavailable for sending.

- **A yes in the small window stays on this computer**. The window at the
  start of a call doesn't name a second computer or a notes folder, so a yes
  there no longer allows them. Confirm them on the recording's page. If it
  asks only about these two, the summary and live help stay as they are. If
  either destination changed since the page showed them, your yes doesn't
  count and you are asked to look again.
- **Less work in the background (0.2.0b7)**. The page reads each recording's
  record once per refresh and stops asking about updates while they are off.
  The program reserves less memory while it waits.
- **Setup keeps your speech model (0.2.0b7)**. If your settings name a model
  that is complete on this computer, setup selects it. The suggestion for
  your computer stays visible.
- **Smaller NVIDIA parts (0.2.0b7)**. The download is 553 MB instead of 629 MB.
  Setup leaves out a package the program never loaded. An update checks and
  keeps the same version of cuBLAS.

- **Windows updates (0.2.0b6)**. Setup checks and keeps unchanged NVIDIA
  parts when you still use the graphics card. That saves a 629 MB download.

- **Documents (0.2.0b5)**. Add Word documents, Excel workbooks and PDFs
  with text to a call. Review counts unreadable PDF pages and formula cells
  without saved results. Hidden text such as comments can keep a whole
  document out of the package.
  Windows setup includes the PDF reader. Other installs can use the
  `documents` extra.

- **Folders and files (0.2.0b5)**. Choose a folder or individual files in
  Clients and sources or in the call package. Review before Start or Use.
  Keep a choice for the client or use it for this call only. Remove it
  during the call to clear the old search results and follow-ups. The files
  stay where they are. Beta 4 and older refuse a list containing a file source.

- **Names (0.2.0b4)**. A client’s own choice overrides the default in
  Settings for Ask and summaries, including retries. Web has its own switch.
  Both filters start on for new and existing users. Each yes records the
  choice, and later changes can only make it stricter. Contact filtering and
  permission to share pages stay separate. Cards and summaries show which
  choice was used. Beta 3 and older refuse a clients file that contains
  `remove_names`. Choose **As the default**
  for every client and save the list before going back a version.

- **Settings → Calls** on Windows can ask when a call starts. This is off
  by default. Pick which programs count and give each its own choices.
  Either consent answer starts recording. Unlisted programs alone can
  prompt a question at the end but cannot stop a recording. The installed
  program can start quietly in the tray at sign-in while **Ask me** is
  active. Both reminders follow the monitor’s scale and leave focus in
  the call. The page also announces the question for keyboard and
  screen-reader users.
- **When a call ends** (experimental). Windows checks microphone and playback
  use during recording. By default a warning gives you 30 seconds before an
  automatic save. Long silences get a two-minute warning. Settings can make
  it ask or do nothing instead. A browser can open a call app and still
  count separately. If a possible helper is active, or playback continues
  for three minutes without the microphone, the page asks without a countdown.
  An automatic save shows how many seconds were left out.
- **Type a question to Ask** and press Enter. Choose the last 90 seconds, the last 10
  minutes or the whole call. If a call is too long, Ask takes the newest part and what
  fits your question. Each answer shows what was sent, and you can ask about it further.
- The recording screen is small and calm: a slim bar with time, levels, Pause and Stop,
  and the question field below it. Sound, live text and your pages fold away.
- The installed Windows program is prepared for signed updates. It doesn't look for any
  yet, and asks before it ever does.
- Setup and Settings list installed speech models first, including six more models
  when already here. Download and try a model in Settings before switching to it.
  Live text has a Download button too. You can start recording while it downloads.
- Make or change the list for live help in **Settings → Live help → Clients and sources**.
  See what each call can read and what Ask may send before saving. New sources stay
  hidden until sorted. Windows also has a folder picker.
- **Change microphones or speakers during a Windows recording**, even while
  paused. Both names appear before you start. The app remembers devices
  you chose and used. If both devices stop, you have a minute to choose another
  before the recorder stops and saves.
- Settings shows the version. An older installer does not replace a newer version.
  To go back, remove it first. Recordings, transcripts and settings stay;
  the speech parts are downloaded again.
- Check live help before a call in Settings. The check runs here. Trying Claude with
  an invented sentence takes a separate press and counts towards your Claude use.
- Download the name model in Settings before the call. Ask and Web no longer download
  it. A summary or its preview still can.
- Settings can find Claude outside PATH and lets you choose between installations.
  Automatic lookup skips the current folder and relative PATH entries.
- On Windows no empty window opens any more when Ask or Web calls Claude.
- Recording consent now follows the approved destinations. Check settings and confirm
  again for old recordings waiting to send. Summaries require a tick or `--summary`.
  Remote transcription from the command line requires `--send-audio-to HOST`.
- **Live help during a call** (Windows, experimental, off by default). A rough live text while it
  records; a search in the notes and tickets you packed for this call; and, with everyone's yes for
  that call, **Ask** for a short answer by Claude and **Web** for a web search. Ask and Web
  run only when pressed. The checks can miss private details. The cards and package end with the call.
- **The filter before a summary misses less, and still a lot.** In 220 fresh invented calls 103 of
  334 surnames and contact details got through; before this change it was 124. It catches more
  addresses, phone numbers and emails, and as many surnames as before (43 of 139 get through). It
  also takes out more first names and ordinary words that could have stayed.
  [The numbers](docs/privacy-bench.md).
- **Usage data to Microsoft is switched off.** ONNX Runtime, a library used for every transcription,
  sends it by default. What earlier versions sent was not measured. To update, run `git pull`, then
  `pip install` as in the introduction, and restart the page: the program now needs version 1.31 of that library, the first that can be switched off on Windows.
- The environment variables that switch off Claude's own usage data, such as `DISABLE_TELEMETRY`,
  are passed on when this program calls Claude.
- `lca process` says what to do when transcription is switched off. Before, the recording stayed
  "skipped" without a word.
- The page, the command line and the sentences to read out no longer promise that all surnames and
  contact details are taken out before a summary; some can be missed. The page and the command line
  also say that the text is sent right after the transcription.
- `lca ingest` explains "too-new".
- New introduction with pictures, a security policy, a guide for contributors, and a list of the
  licences of libraries and models.
- The package uses the current way to name its licence; the old one is deprecated, and
  setuptools asks for the change by 18 February 2027.

## 2026-12-12

- **Consent:** no recording starts and nothing is processed without it. It can be withdrawn, and
  a recording can be deleted with its transcript and summary. Recordings from before are held until
  confirmed.
- **A page on your own computer** (`lca serve`) to add recordings, confirm consent, read
  transcripts and delete.
- **Recording on Windows:** microphone and computer sound together. Experimental.
- **A guide for the phone** over a private network.
- **A filter before summaries:** surnames and contact details are taken out on your computer first,
  as far as it finds them, and each recording can be left out.

## 2026-11-15 and 2026-11-16

- Import of recordings from another recorder, stored with a checksum and recovered after a crash.
- Transcription with Whisper, on the processor or an NVIDIA graphics card.
- Transcription on a second computer over SSH.
- Summaries through the Claude Code program or a Hermes server.
- Draft notes for Obsidian.
