# Privacy

Local Call Assistant runs on your own computer. The people who make it run no server for it, need no account from you, and get no data from it. Some of the libraries and services it uses send their makers technical data; that is listed below.

## What stays on your computer

- Recordings and added files, transcripts and summaries.
- Your answers about consent for each recording, with their times and your remarks, and the name of an added file, with its full path if you added it on the command line.
- If you use summaries: the text that was prepared for sending, and the list that turns the placeholders back into names and contact details. That list is never sent.
- Your settings, and the key that opens the page. The program and the browser can also remember which microphone and speakers you chose. The program's own window keeps its browser profile here too, and a signed-in browser keeps a cookie for up to 30 days.
- Error logs and notes about the setup. They can contain file paths.
- If you use live help: the rough live text, the files and tickets collected for a call, your questions and the answers. They are kept in memory only. The live text, questions and answers end with the recording, the collection too, or after 12 hours if that comes first. Your list of clients and sources is a file, with one earlier copy beside it. A folder or file you pick for one call only isn't written there.
- On Windows, while you record: which programs use the microphone or play sound. If you let the program ask when a call starts, it looks at microphone use all the time, also when its page is closed. The settings also look for call programs that are installed or running. It sees their names, not what they play, and no window titles. This is kept in memory only. If you add a program to the list yourself, its file name goes into your settings.

The text for a summary by Claude also passes through a temporary file, which is removed when the request ends. Ask and Web don't use one. If a second computer transcribes for you, it keeps the recording in a temporary file while it works, and yours does the same with the answer.

`lca status` shows the folder. On Windows it is normally `%LOCALAPPDATA%\local-call-assistant`. If you move it to a network drive or into a folder that syncs, everything in it goes there too. The program does not encrypt anything in it, so use disk encryption.

## What can leave your computer

**Nothing from your calls, unless you use one of these. All of them are off at first:**

| You use | What goes out | To whom |
|---|---|---|
| Summaries | for each recording where you said yes to a summary: the text of the call, the recording's random ID, and instructions. A filter on your computer tries to take out surnames and contact details first. **It misses some, and first names, companies and places can stay.** People can still be recognized. You can choose to leave names in, for everything or for one client. Then it only looks for contact details. It is sent right after the transcription, and again when you ask for a new summary. A request that failed or was cut off can be repeated by itself, also when the program starts again | Claude (Anthropic) through your own sign-in, or your own Hermes server, with your key for it, and the AI company behind it |
| Ask, in live help | each time you use it: your question, if you typed one, and live text from after your latest yes to live help. That is the last 90 seconds, or the last 10 minutes for a typed question. You can choose another range, up to the whole call. If it is too long, the newest part goes and, for a typed question, other parts that fit it, or samples if none do. The text can say who speaks (you or the others) and when. Up to five passages from the files and tickets you collected or ticked go too, with their titles. A title can be a file name or a ticket number. A follow-up also takes up to two earlier questions and answers along. The same filter runs first, **with the same gaps** and the same choice about names | Claude, through your own sign-in |
| Web, in live help | the search words, once you confirm them, exactly as they stand there. Your computer suggests them from the speech it just played, normally the others in the call, and leaves out what it takes for private. If you put such a word in, it asks once more and then sends it. It tries to leave out surnames too, and can miss some. That part has its own switch for Web. Claude does the search, and the program can't see what it passes on | Claude, through your own sign-in, and the search service it uses. If you open a result, that website too |
| A second computer | the whole recording file with everything in it, also a video track and details the recording app stored, its checksum, the chosen model and language, and settings for the transcription | that computer, over SSH |
| The page on your phone | for recordings that are held: details such as file names, remarks and answers about consent. Once a recording is confirmed, also the whole file, with its video if it has one, the transcript, the summary, the text prepared for it, and where a note was saved. It also gets error messages and, after you withdraw, the place of a note that is still there. The other way, the phone sends each file you add there, with its name, date, your remark and your answers, even if you confirm later | every device that you signed in, for up to 30 days |
| Notes in Obsidian | a note with the full, **unfiltered** transcript, the summary, if there is one, with the placeholders filled in again, your answer and remark about consent, and the recording's ID, times and checksum, and the transcript's file path, which can contain your user name. It is written into the folder you chose, and leaves your computer if that folder is synced or on a network | whoever runs that sync or network |

**When it asks.** The box for a summary starts empty for every recording. Ask and Web need a yes in every call. Each yes keeps the choice about names that the page showed. After that the choice can get stricter, but names only stay in if you say yes again. The live text, and collecting and searching your own files and tickets, don't need that yes, because they send nothing from the call. When you confirm a recording, the page names the second computer and says if a transcript goes into your notes folder. A yes in the small window that can ask when a call starts only covers the recording on this computer. If you set up a second computer or a notes folder, nothing goes there until you confirm it on the recording's page. Which folder that is, you see in the settings. If one of these destinations or the service for summaries is changed in the settings later, that step waits for a new yes. The program can't notice when another computer or AI company stands behind the same address, and a different AI model alone doesn't make it ask again.

**A signed-in phone can do more than read.** It can confirm consent, allow summaries, try again, withdraw and delete. So sign in only devices that you alone use.

**Files of a client.** Passages from a client's folders, files and tickets go to Claude only if you allowed that for the client in the settings. That also holds for what you pick by hand during a call. Word, Excel and PDF files are read on your computer. Comments and other hidden parts are checked there too, and normally not sent. The exception is a scanned PDF: the hidden text that makes it searchable counts as its text. Your own files, and what is said in the call, can still contain something about that client.

[Summaries](docs/summaries.md) says what the filter misses and how to read the text before it is sent. [Live help](docs/live-help-cards.md) says what Ask and Web do.

## Technical connections

The program puts nothing from your calls into these. The other side sees your internet address.

- **pypi.org**, when you install or update the libraries.
- **GitHub**, when you set the program up with a click on Windows and the installation tool uv or Python is missing, and when you update. If you got the program with git from somewhere else, the update asks there. The program from the Windows installer can look for a new version itself, once a day if you allow it or when you press the button, and downloads it when you ask. This isn't set up yet, and until it is, the program doesn't ask GitHub.
- **huggingface.co**, when a speech model or the model that finds names is downloaded, and whenever a speech model is loaded, also for the live text, to ask whether it is current (not if you use a model from a folder of your own). The model that finds names is fetched when you download it in the settings, or the first time a summary or its preview needs it. Ask and Web never fetch it. The requests name versions of the libraries. If this computer is signed in to Hugging Face, that sign-in may be sent along. Once the models are there, `HF_HUB_OFFLINE=1` stops this.
- **Plane**, if you connected it to live help: your key for it, the workspace's short name, the IDs of projects, and the request for tickets. Unless you switched comments off, it also gets the IDs of the tickets whose comments it is asked for. This happens when you collect tickets for a call, on the page or with `lca package`, and when you have everything read for a search. The search itself runs on your computer.
- **Your cloud storage**, if live help reads a folder that is synced and a file in it is only stored online. Opening the file makes the sync service fetch it.
- **Anthropic and services it uses**, from the Claude program, if you use it for summaries or live help. "Try Claude" in the settings sends one invented sentence and nothing of yours. Claude is a separate program and [can report about its use and errors](https://code.claude.com/docs/en/data-usage). To switch that off, set `DISABLE_TELEMETRY=1` and `DISABLE_ERROR_REPORTING=1` as environment variables before you start this program. What you set in Claude's own settings file doesn't count here.
- **Microsoft**, through Edge, if the program opens in a window of its own and you sign in to Windows with a Microsoft account. Edge can then sign in there too and sync the addresses of the pages. They contain a random recording number, and the first one a sign-in code that works once and for a minute, never a name or text. Your Edge extensions can then run in that window and read the page.

**Usage data to Microsoft is off by default.** ONNX Runtime, the library that finds speech and names, [sends usage data to Microsoft](https://github.com/microsoft/onnxruntime/blob/v1.32.0/docs/Privacy.md) unless it is told not to. This program tells it not to. If you set `ORT_DISABLE_TELEMETRY` yourself, your setting counts. Copies from before 28 December 2026 didn't, and nobody measured what they sent. [How to update](docs/privacy-and-consent.md#what-leaves-this-machine), also on a second computer.

## Withdrawing and deleting

Withdrawing consent removes the transcript and the summary and keeps the sound file. `lca delete <ID> --yes`, or Delete on the recording's page, also removes the sound. A marker with the ID, the time and a checksum stays, so that the same file isn't added again by accident. If a file is in use, the program says so. It tries again the next time recordings are processed, or when you run `lca recover`.

What it can't remove: the original of a file you added, finished notes in Obsidian, your backups, and text that was already sent. Removing the program leaves the folder with your recordings where it is.

## The other people in a call

They are affected too. Before it records, and before it transcribes, the program wants you to confirm that everyone agreed or that only your own voice can be heard. An added file is stored, but held until you do. The program can't check your answer. On Windows you can let it ask when a call starts. A yes in that small window starts the recording, with summary and live help off. Asking people and following the law is up to you. [More about consent](docs/privacy-and-consent.md)

On Windows a recording can stop by itself, after a warning, when a call program it knows seems to be done or when both sides were silent for ten minutes. With other programs it may only ask. You can change this in the settings. It is experimental and can come too late or too early, so stop the recording yourself when the call ends.

If you set up a second computer, the command that runs there transcribes what your first computer sends it and doesn't ask again.

## Questions

Open an [issue](https://github.com/FriedrichHi/local-call-assistant/issues), without private details and never with a real recording or transcript. For a security problem use the [private way](SECURITY.md).

*Last changed on 30 December 2026.*
