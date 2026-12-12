# Recording on this computer

Windows 10 or 11. It records two sides at once: your microphone, and everything
this computer plays, which includes the other people in a call. It works with any
calling program and does not join the call.

> **Not yet tested on real calls.** The logic is tested with simulated devices.
> Do the two checks below before you rely on it.

```powershell
pip install -e ".[transcription,recording]"
lca serve
```

1. Ask everyone, and answer the question on the page. It is asked every time.
2. Press **Start recording**. The page shows a red bar with the time and a level
   for each side. If a level does not move while that side speaks, another device
   is selected; see "Microphone and speakers".
3. Press **Stop and save**. The recording appears in the list and is transcribed
   if transcription is switched on.

Use headphones if you can. Without them the microphone also hears the other side
from your speakers. Both are still recorded, but not cleanly apart.

## Good to know

- **Keep the page open.** It may be behind other windows. If you close it, it is
  opened again. If no page is open, or the browser has frozen it, for about half a
  minute, the recording is stopped and saved. The page cannot tell whether you are
  looking at it: stop the recording when the conversation is over.
- **Pause** leaves that time out of the file. Use it when someone joins, until you
  have asked them.
- **All sound counts**: music or a notification is recorded too.
- If one device disappears (an unplugged headset), recording goes on with the other
  and the page says so. Stop and start again to use the new device.
- A Bluetooth microphone can be 0.1 to 0.2 seconds behind the other side. After the
  computer was busy for more than two seconds, one side can be late for a while too;
  it catches up at the next moment of silence.
- If the computer sleeps, that time is missing in the recording.
- If the program or computer crashes, everything up to the last few seconds is
  kept. It appears as interrupted the next time you start.
- The file is stereo, 16 kHz: left is you, right is the computer. That is about
  230 MB an hour. Recording stops by itself when the disk is almost full, or after
  about 18 hours.
- No Windows sound setting is changed.

## Two checks before you rely on it

1. **Two minutes with yourself.** Start a recording ("only my own voice"), say a
   sentence, play a video of someone speaking, and say another sentence. Stop. Both
   sides must be in the transcript.
2. **Thirty minutes.** With everyone's agreement, or with a long video, say a word
   at the start and one at the end. Both must be in the transcript, at the right
   times, and the length must match.

If a side is missing, the output of this command helps to find out why:

```powershell
python -m pyaudiowpatch
```
