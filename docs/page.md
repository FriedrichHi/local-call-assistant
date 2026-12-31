# The page

```bash
lca serve
```

The printed address works while the browser question is open. Press Enter
to open the page in your browser or Ctrl+C to stop the server. Without a terminal, or with
`--no-browser`, nothing opens. On the page you can

- record a call on this computer (Windows, see [recording](recording.md))
- add a recording: choose the file, say whether everyone agreed, done
- see the state of every recording, play it, and read its transcript
- have a summary written, if you switched that on, and see exactly what was sent for
  it (see [summaries](summaries.md))
- confirm or withdraw consent, and delete a recording

A recording with confirmed consent is transcribed by itself when transcription is
switched on (see [transcription](transcription.md)). One without it is stored and
waits for you (see [privacy and consent](privacy-and-consent.md)).

Before you start a recording or add a file, the page checks the second
computer, notes folder and summary service against what you saw. If any
changed, it clears the answers and shows the current settings. Check them
and answer again. Your chosen file stays selected, including on a phone.
Saving settings on the same page can reload it. Then choose the file again.

The date shown is the file's own, which is normally when the recording ended.

## Microphone and speakers

On Windows the form shows both names. The list refreshes when you come back
to the window or open a list. No microphone opens before you agree.

The program keeps the IDs of devices you chose and used in
`sound-devices.json` on this computer. The page uses the choice saved in
your browser first. If there is none, as in a new private window, it uses
the program's copy. If the device is missing, the page names the Windows
default it will use instead. An untouched default follows Windows.

During a recording, **Change** beside either level lets you
[switch devices](recording.md#change-a-device), even while paused. Device
names and controls are only available on the recording computer.

## Calls

In **Settings → Calls**, **When a call starts** is **Do nothing** until
you choose **Ask me**. A small window asks once and leaves your typing
where it is. Either yes starts recording and requests the page. **Not this
call** skips it. The program stays running while start questions are on.
Open it again and choose **Quit** to end it.

Under **Which programs count**, untick a program to exclude it. Open a row
for its own start and end choices. Browsers share a row with individual
ticks inside. A website cannot be identified, so an assistant in a browser
can count too. [How programs are recognised](recording.md#which-programs-count).

## When a call ends

The recording bar and page title show a warning before an automatic save.
On Windows a small window also appears over other programs if possible.
It leaves the keyboard with the program you are using. **Keep recording**
cancels the countdown. During a countdown, **Stop now** saves up to the
suggested end. **Stop and save** keeps everything.

If playback stays on for three minutes without the microphone, the page
asks once if the call is still on. **Keep recording** dismisses the question.
It goes away if the microphone comes back. When playback ends too, the usual
checks resume. A possible helper still using sound can also make the page
ask. With no countdown, the page waits and **Stop now** keeps everything.

After an automatic save, the message says how many seconds were left out.
They cannot be recovered. **Record again** asks for consent again.

**Settings → Calls → When it ends** offers **Stop and save by itself** (default),
**Ask me** and **Do nothing**. The choice also covers long silences.
[How it decides and how much is saved](recording.md#when-a-call-ends).

## Signing in

The app signs its own window in through a private pipe. If you choose
**Open in browser** or press Enter in the terminal, the app opens your
browser with a fresh code in the address. It works once, for one minute.
The page removes the code from the address before signing in. The terminal
shows only the plain address. For a device you open the page on yourself,
use the page key.

```bash
lca page-key             # shows it
lca page-key --replace   # makes a new one; restart lca serve afterwards
```

A browser stays signed in for 30 days. "Sign out" ends that on the device you use.
If a device is lost, replace the key and restart `lca serve`: that signs out every
device. Until the restart the old key and all devices keep working.

## Settings

```toml
[page]
port = 8377
# The https address of a proxy on your private network, to use the page from
# another device. Without it, only this computer can reach the page.
# public_origin = "https://computer.your-network.example"
```

The proxy has to pass the browser's `Host` header on unchanged (`tailscale serve`
does). If it does not, the page opens but every button is refused. How to set this
up for a phone, and one trap to avoid, is in [phone](phone.md).

## How it is protected

The page shows private conversations, so:

- It listens on 127.0.0.1 only, and there is no setting to change that.
- Every request except for the sign-in page needs a signed cookie that scripts
  cannot read. Requests that change something must also come from the page itself.
- Requests for any address other than this computer's or `public_origin` are
  refused, which stops other websites from reaching the page through your browser.
- Recording can only be started and controlled on this computer, not through
  `public_origin`. Nobody can switch on your microphone from another device.
- Requests that reach this computer from the public internet through Tailscale
  Funnel are refused.
- After five wrong keys, signing in is locked for a minute.
- The page loads nothing from the internet and keeps no log of requests.

The key is in `page-key` in the runtime folder, readable only by you. Another
program running under your own user account could read it, as it could read the
recordings themselves.

### Play a line

Click the words or the time beside them. The line is shaded while it plays.
You can still drag to select words. With a keyboard, tab to the time and
press Enter.
