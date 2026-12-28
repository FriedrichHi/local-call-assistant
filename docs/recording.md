# Recording on this computer

Windows 10 or 11. It records two sides at once: your microphone, and everything
this computer plays, which includes the other people in a call. It works with any
calling program and does not join the call.

> **Experimental.** Device changes have been tested with simulated sound.
> Do the two checks below before you rely on it.

```powershell
pip install -e ".[transcription,recording]"
lca serve
```

1. Check **Microphone** and **Speakers or headphones** on the page. Choose the
   output where you hear the call. Ask everyone and answer the question on the page.
2. Press **Start recording**. Check that each level moves when that side speaks.
   If a level stays still, check for mute or try **Change** beside that level.
3. Press **Stop and save**. The recording appears in the list and is transcribed
   if transcription is switched on.

Use headphones if you can. Without them the microphone also hears the other side
from your speakers. Both are still recorded, but not cleanly apart.

## Change a device

Press **Change**, choose a device and press **Use this one**. You can plug in a
headset during the call. To use both its microphone and its headphones, change
each side separately. This changes what the recorder listens to. It leaves
Windows and your calling program alone.

The old device stays in use while the new one opens. Opening can take up
to ten seconds. A microphone then has three seconds to send samples, even if they
are quiet. An output can open before
anything plays there. Check its level when you hear the call. If the change
fails, the page says why and keeps the previous choice.

You can also change devices while paused. The recorder checks the new device
but keeps no sound from the pause. Press **Continue** when ready. Changes stay
in the same recording. Any gap on one side becomes silence on that side.

If you unplug one device, the other side keeps going. If both stop, the page
counts down one minute. Choose a working device before time runs out to keep the
recording open. Otherwise it stops and saves. In a pause that minute doesn't run. Keep the page open during the wait.

## Good to know

- **Keep the page open.** It may be behind other windows. If you close it, it is
  opened again. If no page is open, or the browser has frozen it, for about half a
  minute, the recording is stopped and saved. The page cannot tell whether you are
  looking at it: stop the recording when the conversation is over.
- **Pause** leaves that time out of the file. Use it when someone joins, until you
  have asked them.
- **All sound counts**: music or a notification is recorded too.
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
   sentence, play a recording of your own voice and change microphones while it
   plays. Say another sentence. Pause, change outputs and continue. Play your
   voice on that output. Stop and listen for both sides in one file.
2. **Thirty minutes.** With everyone's agreement, or with a long video, say a word
   at the start and one at the end. Both must be in the transcript, at the right
   times, and the length must match.

If a side is missing, the output of this command helps to find out why:

```powershell
python -m pyaudiowpatch
```
