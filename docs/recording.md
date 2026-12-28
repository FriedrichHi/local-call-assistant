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

## When a call ends

**Stop and save by itself** is on by default. Keep the page open and stop
manually when you can. A call can be missed, and a wrong guess can cut one short.

On Windows, while recording, a separate process checks every active microphone
and output about once a second. It sees session state, process IDs, program file
names and parent processes. It skips the recorder's own family. It reads no
sound, window titles or command lines. These observations stay in memory on
this computer. The check is unavailable on other systems.

- A program and its helpers count together after 10 continuous seconds using
  the microphone. Several programs can count. A browser can look like one
  call even with several tabs.
- When all of them release both microphone and playback for 20 seconds,
  a notice gives you 30 seconds to **Keep recording** or **Stop now**.
  Muting alone won't trigger it if playback stays open. Some programs may
  close both on mute or keep one open after you leave.
- With automatic saving, the file ends five seconds after both signs first
  disappeared. The rest waits in memory, outside the file and live text.
  If a session returns, the notice goes away and the waiting sound is kept.
  **Keep recording** does the same and waits for fresh microphone use.
  A pause, device change or failed check cancels a call countdown too.
- After 10 minutes below the silence level on both sides, a separate notice
  gives you two minutes, even without the Windows check. Sound cancels it.
  An automatic save keeps five seconds past the start of this notice.
  After 30 minutes paused, the page asks whether to save. The pause itself
  never ends a recording.

In **Settings → When a call ends**, **Ask me** waits for your answer and
keeps recording until you stop. **Do nothing** turns off these checks and
reminders. The page, device, consent and disk safeguards still apply.
The setting in `config.toml` is `call_end` under `[recording]`, with values
`"auto"`, `"ask"` and `"off"`.

## Windows checks for a tester

Use a test meeting alone, or ask everyone first. Use invented details.
These checks still need real Windows devices.

1. Join a Zoom test meeting with sound. Record for at least 15 seconds
   unmuted. Leave the meeting and keep Zoom running. Expect the notice
   after about 20 seconds. Leave it alone. Check the saved time and listen
   on both sides. A test sound made 10 seconds after leaving should be absent.
2. Repeat, this time muting for a full minute after the first 15 seconds.
   Keep receiving sound. Try a quiet minute too. Check whether a notice
   appears. If it does, choose **Keep recording**. Repeat in Teams if available.
3. On a browser call page, leave after 15 seconds and rejoin during the
   countdown. Check that the notice disappears and the gap is in the file.
   Leave again, type in another window and check that the reminder stays
   in front without taking your typing. Try both buttons on separate runs.
4. During a notice, connect a headset and change both devices on the
   recording page. Check that the countdown clears, both levels work and
   the recording continues. Repeat with **Pause** and **Continue**.
5. Check **Ask me** for more than a minute and **Do nothing** on a new
   recording. Restore the default. Check **Record again** starts with
   neither consent answer selected.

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
  kept. Sound still waiting in memory for an automatic stop decision can also
  be lost. The recording appears as interrupted the next time you start.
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
