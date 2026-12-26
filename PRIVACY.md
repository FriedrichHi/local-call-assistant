# Privacy

Local Call Assistant runs on your own computer. The people who make it run no server for it, need no account from you, and get no data from it. Some of the libraries and services it uses send their makers technical data; that is listed below.

## What stays on your computer

- Recordings and added files, transcripts and summaries.
- Your answer about consent for each recording, with its time and your remark, and where an added file came from.
- If you use summaries: the text that was prepared for sending, and the list that turns the placeholders back into names and contact details. That list is never sent.
- Your settings, and the key that opens the page.

`lca status` shows the folder. On Windows it is normally `%LOCALAPPDATA%\local-call-assistant`. The program does not encrypt anything in it, so use disk encryption.

## What can leave your computer

**Nothing from your calls, unless you switch one of these on:**

| You switch on | What goes out | To whom |
|---|---|---|
| Summaries | the text of the call and the recording's random ID, right after the transcription, and again when you ask for a new summary or a failed one is repeated. A filter on your computer tries to take out surnames and contact details first. **It misses some, and first names, companies and places stay.** People can still be recognized | Claude (Anthropic) through your own sign-in, or your own Hermes server and the AI company behind it |
| A second computer | the whole recording file with everything in it, also a video track and details the recording app stored, its checksum and the chosen model and language | that computer, over SSH |
| The page on your phone | everything the page shows: recordings, including held ones, file names, remarks, answers about consent, transcripts, summaries, the text prepared for them, and where a note was saved. The other way, the phone sends each file you add there, with its name, date, your remark and your answers, even if you confirm later | every device that you signed in |
| Notes in Obsidian | a note with the full, **unfiltered** transcript, the summary with the names back in, your answer and remark about consent, and technical details of the recording. It is written into the folder you chose, and leaves your computer if that folder is synced or on a network | whoever runs that sync or network |

Once summaries are switched on, every recording you confirm gets one unless you say no: untick the box on the page, or use `--no-summary` in a command. [Summaries](docs/summaries.md) says what the filter misses and how to read the text before it is sent.

## Technical connections

These carry nothing from your calls. The other side sees your internet address.

- **pypi.org**, when you install or update the libraries.
- **huggingface.co**, when a speech model or the model that finds names is downloaded, and before each transcription to ask whether the speech model is current (not if you use a model from a folder of your own). If this computer is signed in to Hugging Face, that sign-in may be sent along. Once the models are there, `HF_HUB_OFFLINE=1` stops this.
- **Microsoft**, from ONNX Runtime, the library that finds speech and names. Its ready-made versions [send usage data by default](https://github.com/microsoft/onnxruntime/blob/v1.32.0/docs/Privacy.md), with an ID made for your computer. For version 1.32, setting `ORT_DISABLE_TELEMETRY=1` before you start the program stops it.
- **Anthropic and services it uses**, from the Claude program, if you use it for summaries. It is a separate program and [reports about its use and errors](https://code.claude.com/docs/en/data-usage). If you switched that off with a setting of your computer (an environment variable), that doesn't reach Claude when this program starts it.

## Withdrawing and deleting

Withdrawing consent removes the transcript and the summary and keeps the sound file. `lca delete <ID> --yes`, or Delete on the recording's page, also removes the sound. A marker with the ID, the time and a checksum stays, so that the same file isn't added again by accident. If a file is in use, the program says so. It tries again the next time recordings are processed, or when you run `lca recover`.

What it can't remove: the original of a file you added, finished notes in Obsidian, your backups, and text that was already sent. Uninstalling the Python package leaves the folder with your recordings where it is.

## The other people in a call

They are affected too. Before it records, and before it transcribes, the program wants you to confirm that everyone agreed or that only your own voice can be heard. An added file is stored, but held until you do. The program can't check your answer. Asking people and following the law is up to you. [More about consent](docs/privacy-and-consent.md)

If you set up a second computer, the command that runs there transcribes what your first computer sends it and doesn't ask again.

## Questions

Open an [issue](https://github.com/FriedrichHi/local-call-assistant/issues), without private details and never with a real recording or transcript. For a security problem use the [private way](SECURITY.md).

*Last changed on 26 December 2026.*
