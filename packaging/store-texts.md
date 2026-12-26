# Texts and answers for stores

For the first version with an installer, whose first start downloads the speech recognition after a yes. That part doesn't exist yet. Read everything again before each release.

**Name:** Local Call Assistant
**Publisher:** Friedrich Hirler
**Category:** Productivity
**Price:** free

**Short (76 characters):** Turns calls into transcripts on your own computer, once you confirm consent.

**Long:**

> Local Call Assistant records a call or takes a recording you already have, and turns it into a transcript on your own computer.
>
> - **It asks first.** For every recording it wants you to confirm that everyone agreed, or that only your own voice can be heard. Until you do, it doesn't record, and an added file is only stored. You can withdraw that later.
> - **The sound stays with you.** Your computer does the transcription. The sound only leaves it if you switch on a second computer or the page on your phone.
> - **Summaries are your choice.** They are off by default. If you switch them on, every recording gets one unless you untick it. The text and a random ID go to Claude, or to your own Hermes server and the AI company behind it. A filter tries to take out surnames and contact details first, but it misses some, and people can still be recognized.
>
> This is a young project. Recording on Windows is experimental and was only tested with simulated sound devices. The others in a call don't see that you record, so you have to tell them. The program can't check your answer. Recording people without their agreement is a crime in some countries, and following the law stays your responsibility.

**Keywords:** transcription, speech to text, call recording, consent, privacy, local, Whisper

## Privacy answers

- Privacy page: https://github.com/FriedrichHi/local-call-assistant/blob/main/PRIVACY.md
- Does the maker collect data? No. The maker runs no server and no account. ONNX Runtime, a library in it, and the Claude program, if used, report their use to their own makers and services those use. The privacy page says how.
- Does it use the microphone? Yes, and the sound the computer plays, but only after the user confirmed that everyone agreed, or that only their own voice can be heard, and pressed Start.
- Does it send data to others? Nothing from calls by default. Only if the user switches on summaries, a second computer or the page on a phone, which shows recordings and also sends the files added there. Notes in Obsidian contain the full transcript and go into a folder the user chose, which may be synced or on a network.
- Does it handle information about people who don't use it? Yes, the others in a call. The user has to ask them and confirm it for each recording. The program can't check that.

## Age rating answers

For what the program itself contains: no violence, no sexual content, no strong language, no drugs, no gambling, no purchases, no location. People can't meet or write to each other through it, and it publishes nothing. What is said in a user's own recordings can be anything. Summaries are written by an AI model if the user switches them on.

## For testers

No account is needed without summaries. Add a recording of your own voice (wav, mp3, m4a, mp4, ogg, flac and some others, up to 4 GB on the page), answer "only my own voice can be heard", and start the transcription. The first one downloads the speech model, about 0.5 GB.

**Microsoft Store, if it ever goes there:** the package needs `runFullTrust` and the microphone. Reason to give: a normal desktop program that records the microphone and the computer's sound at the user's request and keeps the files in the user's folder. Two things must be solved first. By default Windows keeps new files of such a package under AppData in a place of its own and deletes them with the program, which would be the recordings. And code that is downloaded after the installation must belong to what the description says the program does (policy 10.2.2), and separate software needed for the program's main function has to be named at the beginning of the description (10.2.4).
