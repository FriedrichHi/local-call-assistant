# Texts and answers for stores

For the first version with an installer, whose first start downloads the speech recognition after a yes. That version isn't released yet. Read everything again before each release.

**Name:** Local Call Assistant
**Publisher:** Friedrich Hirler
**Category:** Productivity
**Price:** free

**Short (76 characters):** Turns calls into transcripts on your own computer, once you confirm consent.

**Long:**

> Local Call Assistant records a call or takes a recording you already have, and turns it into a transcript on your own computer.
>
> - **It asks first.** For every recording it wants you to confirm that everyone agreed, or that only your own voice can be heard. Until you do, it doesn't record, and an added file is only stored. You can withdraw that later.
> - **The sound stays with you.** Your computer does the transcription. The sound only leaves it if you switch on a second computer or the page on your phone, or keep the folder with your recordings on a network or in a folder that syncs.
> - **Summaries are your choice.** They are off by default. If you switch them on, you decide for each recording. The text and a random ID then go to Claude, or to your own Hermes server and the AI company behind it. A filter tries to take out surnames and contact details first, but it misses some, and people can still be recognized.
> - **Help during a call, if you want it.** This part is experimental and off by default. Nothing goes to Claude without your yes in that call. At the press of a button it gets about the last 90 seconds of the live text and up to five passages from files and tickets you chose, after the same filter with the same gaps, and answers in a few points. Or it searches the web for words you confirmed, exactly as you confirmed them.
>
> This is a young project. Recording on Windows is experimental and was only tested with simulated sound devices. The others in a call don't see that you record, so you have to tell them. The program can't check your answer. Recording people without their agreement is a crime in some countries, and following the law stays your responsibility.

**Keywords:** transcription, speech to text, call recording, consent, privacy, local, Whisper

## Privacy answers

- Privacy page: https://github.com/FriedrichHi/local-call-assistant/blob/main/PRIVACY.md
- Does the maker collect data? No. The maker runs no server and no account. The Claude program, if used, reports its use to its own maker and services that maker uses. The privacy page says how to switch that off. The usage reports of ONNX Runtime, a library in it, are switched off by default.
- Does it use the microphone? Yes, and the sound the computer plays, but only after the user confirmed that everyone agreed, or that only their own voice can be heard, and pressed Start.
- Does it send data to others? Nothing from calls by default. Only if the user switches on one of these: summaries, with a yes for each recording; Ask and Web in live help, with a yes in each call, where Ask sends recent live text and passages from the user's files and tickets to Claude, and Web sends the search words the user confirmed; a second computer; or the page on a phone, which receives recordings and also sends the files added there. If the user puts the folder with the recordings on a network or into a synced folder, it goes there too. If the user connects Plane, live help sends it the key and requests for tickets, nothing from calls. Notes in Obsidian contain the full transcript and the transcript's file path and go into a folder the user chose, which may be synced or on a network.
- Does it handle information about people who don't use it? Yes, the others in a call. The user has to ask them and confirm it for each recording. The program can't check that.

## Age rating answers

For what the program itself contains: no violence, no sexual content, no strong language, no drugs, no gambling, no purchases, no location. People can't meet or write to each other through it, and it publishes nothing. What is said in a user's own recordings can be anything. Summaries and the answers in live help are written by an AI model, and live help can show results of a web search, if the user switches them on.

## For testers

No account is needed without summaries and live help. Add a recording of your own voice (wav, mp3, m4a, mp4, ogg, flac and some others, up to 4 GB on the page), answer "only my own voice can be heard", and start the transcription. The speech model is downloaded once, after a yes in the first start. The small one is about 0.5 GB, others up to about 3 GB.

**Microsoft Store, if it ever goes there:** the package needs `runFullTrust` and the microphone. Reason to give: a normal desktop program that records the microphone and the computer's sound at the user's request and keeps the files in the user's folder. Two things must be solved first. By default Windows keeps new files of such a package under AppData in a place of its own and deletes them with the program, which would be the recordings. And code that is downloaded after the installation must belong to what the description says the program does (policy 10.2.2), and separate software needed for the program's main function has to be named at the beginning of the description (10.2.4).
