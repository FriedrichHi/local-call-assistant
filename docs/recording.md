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

## When a call starts

In **Settings → Calls**, **When a call starts** defaults to **Do nothing**.
Choose **Ask me** to get a small window over the call. Call Assistant has to
be running. With this choice it stays on when you close the page. Click its
tray icon or open it again, then choose **Quit** to stop it.

After a ticked program uses the microphone for at least five seconds, the
window names the microphone and speakers and asks about consent. Either yes
starts recording and opens the page. There is no second step. Live help and
the optional summary start off. Windows can take a moment to confirm the
program is still on the microphone. No audio stream opens before your yes.

A yes in this window covers the recording on this computer. If you set up a
second computer for transcription or a notes folder, nothing goes there yet.
The recording's page names the second computer, says if a transcript goes to
your notes folder, and asks you to confirm. On the recording computer,
Settings shows which folder. If the page asks only about these two, the
summary and live help keep their answers. If the service for summaries is
also waiting, the page asks about the recording and the summary again, and
live help goes back to off.

Recordings saved before beta 8 may list destinations you were never asked
about. Unfinished work for a second computer or notes folder waits for one
confirmation on the recording's page. Local transcription can still run.

Choose **Not this call**, close the question or wait a minute to skip it.
Stopping by hand also skips the rest of that call. A program has to release
the microphone for 20 uninterrupted seconds before it can ask again. Two
programs at once get one question. When idle the watcher checks every three
seconds, so short uses or gaps can be missed. During a question or recording
it checks every second. Without an active **Ask me** start choice it runs
only during recording. When no microphone session is active, the watcher
skips all process checks. During an idle check with microphone use, it
reads a fresh process list.

### Keyboard and screen reader

Both small windows leave focus in the call. Their buttons require a mouse
click on the button itself. Use the page for keyboard controls or a screen
reader. The small windows are tool windows, so
Alt+Tab skips them. Open Call Assistant from the Start menu or its tray
icon (Windows+B, then the arrow keys and Enter). The tray icon opens the
page. It cannot give consent or stop a recording on its own.

- **At the start**, an open page announces the question under **Record a
  call on this computer**. Check the devices and options on the page,
  choose a consent answer and press **Start recording**. This uses the
  usual page controls. Ignore the question to skip this call.
- **At the end**, the page announces the reason and shows any countdown.
  Tab to **Keep recording** (or **Stay paused**) or **Stop now**.

The small windows appear on the screen with the pointer, inside the area
above or beside the taskbar. A long program or device name ends with an
ellipsis. Check the device names on the page before starting if unsure.

## Which programs count

Tick the programs you use. Open a row to change either choice for just that
program. **Same as above** follows the two choices at the top. Individual
browsers follow **Browsers**. Untick **Browsers** to exclude them all. A
browser on the microphone counts even for an AI call. Call Assistant cannot
tell which tab or website you use.

**Found on this computer** means running, seen on the microphone or found
in a usual install location. A program can be missed. Open **More programs**
for the second list. **Add another program** lists other microphone users
seen during checks, with a product name when available. Picking one saves
only its file name along with your choices. A different program with the same
file name will count too. The list of observations is lost on exit.

Standalone assistant apps and Windows voice typing are outside the list
unless you add them. Call Assistant itself cannot be added.

## When a call ends

**Stop and save by itself** is on by default. Keep the page open and stop
manually when you can. A call can be missed, and a wrong guess can cut one short.

On Windows, while recording, a separate process checks every active microphone
and output about once a second. Only active sessions count. The check sees
program file names, process IDs and parent IDs. During recording it refreshes
the process list when the set of active process IDs changes or after ten
checks. Each check lists the devices and sessions again. A failed check
restarts the device search and cancels any call countdown.

Windows reuses process IDs, so the watcher checks start times along relevant
chains. A missing, inaccessible or newer parent ends the chain. If Windows
denies access to a session owner, the watcher treats it as a separate program
by its own file name. That alone can never identify it as the recorder.
Missing session owners, conflicting start times or a check that cannot see
the recorder on the microphone give no evidence that a call ended. The
watcher reads no sound, window titles or command lines. These observations
stay in memory on this computer. The check is unavailable on other systems.

The recorder skips itself, its launcher and its own Python children.
A browser it opens still counts. Processes with the same program name and
known helpers count together. For example, each WebView2 group belongs to
the app that started it. A browser that opens Zoom stays separate from Zoom.

- Once a ticked program has used the microphone during this recording,
  only ticked programs count. Dictation alongside the call cannot keep it
  going. If several ticked programs have used the microphone, **Do nothing**
  takes priority over **Ask me**, which takes priority over automatic saving.
  If only unlisted or unticked programs used it, the checks can ask but
  cannot stop by themselves. **Do nothing** still turns the reminders off.
- A program and its helpers count together after 10 continuous seconds using
  the microphone. Several programs can count. Another instance of the same
  program can keep playback active. Browser tabs can look like one call.
- If the microphone is free for three minutes while a call program keeps
  playback open, the page asks once whether the call is still on. There is
  no countdown. All sound is kept, even if you choose **Stop now**.
  **Keep recording** dismisses the question. It also goes away if the
  microphone comes back. When playback ends too, the usual rule applies.
- When all of them release both microphone and playback for 20 seconds,
  a notice gives you 30 seconds to **Keep recording** or **Stop now**.
  If another program that started the call program or was started by it
  still uses sound, the page asks without a countdown. It could be a helper.
  Some programs close both sessions on mute, which can cause an early stop.
- With automatic saving, the file ends five seconds after both signs first
  disappeared. The rest waits in memory, outside the file and live text.
  If a session returns, the notice goes away and the waiting sound is kept.
  **Keep recording** does the same and waits for fresh microphone use.
  A pause, device change or failed check cancels a call countdown too.
  **Stop now** during a countdown accepts the suggested end. The ordinary
  **Stop and save** keeps everything.
- After 10 minutes below the silence level on both sides, a separate notice
  gives you two minutes, even without the Windows check, and even if a call
  program keeps playback open. Sound cancels it.
  An automatic save keeps five seconds past the start of this notice.
  After 30 minutes paused, the page asks whether to save. The pause itself
  never ends a recording.

After an automatic save, the message gives the time the file ends and how
many seconds were left out. Those seconds are gone and cannot be recovered.

In **Settings → Calls → When it ends**, **Ask me** waits for your answer and
keeps recording until you stop. **Do nothing** turns off these checks and
reminders. The page, device, consent and disk safeguards still apply.
Under `[recording]` in `config.toml`, `call_end` takes `"auto"`, `"ask"` or
`"off"`. The separate `call_start` accepts only `"off"` or `"ask"`. The
`programs` list stores changed rows as `name|on|same|same` in tick, start,
end order. Old files keep their end choice.

## Windows checks for a tester

Use a test meeting alone, or ask everyone first. Use invented details.
These checks still need real Windows devices.

### Starting and choosing programs

1. Start with an old settings file. Check **Do nothing** for start, the
   previous end choice and no idle watcher. Choose **Ask me**, save and
   close the page. Check for one watcher and a tray icon. Open the page
   from the icon. Check **Quit** ends both.
2. Check found programs first, including packaged Teams and WhatsApp.
   Untick one browser and try another. Test the group switch, individual
   overrides and **Same as above**. Try keyboard only and a narrow window.
   Try a microphone user outside the list. Reopen Settings and pick it by
   file and product name. Restart and check that only your choice remains.
3. Choose a headset on the page. Join a test meeting and keep typing.
   After about 5 to 9 seconds check that typing stays in the meeting and
   the small window names the headset. Check Windows shows no microphone
   use by Call Assistant and no new recording before a yes. Test both yes
   answers on separate calls. Check the page opens, live help is off and
   the start of the saved sound comes after your click.
4. Try **Not this call**, close, no answer for 60 seconds and a manual
   stop. Reconnect after 10 seconds, then after 25 seconds. Expect a new
   question only the second time. Release the microphone while the question
   is open. It should close. Unplug the named headset before pressing yes
   and check for an explanation if recording cannot start.
5. Try two call programs at once. Expect one window. Test voice typing
   alone and alongside a call. Leave the call while still dictating.
   Repeat with a standalone assistant. Try an unlisted program alone
   during a manual recording. Expect a question without a countdown.
6. End just the watcher in Task Manager. Repeat after each retry at 1, 5
   and 30 minutes. After the fourth failure check the message in Settings.
   With the installed program, tick **Start with Windows**, sign out and
   back in. Expect just the tray icon. Run the same command with
   `--background` again and check that no window opens. Open from Start
   and then from the tray. Disable the last **Ask me** start choice and
   check that saving turns startup off. Re-enable, uninstall and check
   the entry disappears from Startup apps.
7. With the app closed, run `python scripts/measure_watcher.py 5` from the
   source folder on Windows. The four numbers are CPU seconds, percent of
   one core, mean working memory and peak working memory in MiB. Compare
   with the earlier idle probe (0.36% of one core and about 20 MB).
   This script runs the watcher alone and prints no program names.
8. Try both windows at 100% and 150% on different monitors with a taskbar
   along the top or side. Check light and dark colors, long names and
   readable buttons. Check equal left and right margins at the start and
   the dark title bar where supported. After a yes, check that the window
   still repaints while it waits. Keep typing as each appears. With Narrator
   and the keyboard, use the page for both choices. Check that the start
   question leaves consent unanswered and starting on the page closes the prompt.

### Ending and saving

1. Join a Zoom test meeting with sound. Record for at least 15 seconds
   unmuted. Leave the meeting and keep Zoom running. Expect the notice
   after about 20 seconds, even if Zoom still lists inactive sessions.
   Leave it alone. Check the saved time and the seconds left out (about 45).
   Listen to both sides. A test sound 10 seconds after leaving should be absent.
2. Repeat, this time muting for a full minute after the first 15 seconds.
   Keep receiving sound. Try a quiet minute too. Check whether a notice
   appears. If it does, choose **Keep recording**. Repeat in Teams if available.
3. Close Firefox first. Use `lca serve` and press Enter to open the page in Firefox. Join a
   call in another tab, leave after 15 seconds and rejoin during the
   countdown. Check that the notice disappears and the gap is in the file.
   Leave again, type in another window and check that the reminder stays
   in front without taking your typing. Try both buttons on separate runs.
4. Play a video in the same browser as the call. Leave the call with the
   video playing. After three minutes check the page, title and small window.
   Expect one question with no countdown. Choose **Keep recording** and wait
   another three minutes. Stop playback. Expect the usual warning after
   20 seconds. Repeat with **Stop now** at the question and listen through
   the last second. Try a mute that frees the microphone and unmute to clear
   the question. Try two Edge windows running in separate process groups.
5. Start Zoom from a link in a browser, then from Slack. Play sound in the
   program that opened Zoom and leave the meeting with Zoom still open.
   If the parent link remains, expect a question after 20 seconds with no
   countdown. Stop that sound and check that a fresh 20 seconds passes.
6. With Zoom and WhatsApp open together, check that playback in WhatsApp
   alone cannot keep a Zoom call open. Repeat with Teams if available.
   Check two apps started by the Windows shell in the same way.
7. During a notice, connect a headset and change both devices on the
   recording page. Check that the countdown clears, both levels work and
   the recording continues. Repeat with **Pause** and **Continue**.
8. Check **Ask me** for more than a minute and **Do nothing** on a new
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
fails, the page says why and keeps the previous choice. If two devices
share a name and the list changes before a device opens, choose again.
Windows can still show exactly the same list after two identical devices
have traded places.

You can also change devices while paused. The recorder checks the new device
but keeps no sound from the pause. Press **Continue** when ready. Changes stay
in the same recording. Any gap on one side becomes silence on that side.

If you unplug one device, the other side keeps going. If both stop, the page
counts down one minute. Choose a working device before time runs out to keep the
recording open. Otherwise it stops and saves. In a pause that minute doesn't run. Keep the page open during the wait.

## Good to know

- **Keep the page open.** It may be behind other windows. If you close it, use the icon to open it again. If no page is open, or the browser has frozen it, for about half a
  minute, the recording is stopped and saved. The page cannot tell whether you are
  looking at it: stop the recording when the conversation is over.
- **Pause** leaves that time out of the file. Use it when someone joins, until you
  have asked them. **Continue** applies only to the pause shown. Wait a
  fifth of a second before speaking in case the driver has no usable clock.
- The recorder uses the time each device captured its sound. If the driver
  gives zero, a time in the future or a first sample more than two seconds
  old, the recorder uses the callback time and allows 200 ms for delay.
  Longer delays with missing or wrong timestamps can still let earlier
  sound through. Both sides restart together after a pause or sleep.
- A yes to live help during a call starts the draft and Ask with fresh
  sound. This leaves the recording itself intact.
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
