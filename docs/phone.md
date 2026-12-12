# Using it from a phone

The phone records with its own recorder app. You then add the file on the page,
confirm consent, and read the transcript there. Nothing has to be installed on the
phone.

**What a phone cannot do:** record both sides of a phone call through this page or
any app we could build. Android gives call audio only to the dialer that came with
the phone
([Android documentation](https://developer.android.com/media/platform/sharing-audio-input)).
If your dialer has its own call recorder, you can add its files here. Tell the
others first in any case: the announcement that some dialers play is not a question.

## What you need

- A computer that is always on and runs Linux. The instructions use
  [Tailscale](https://tailscale.com) for a private network with HTTPS; any proxy
  works that does the same and passes the `Host` header on unchanged.
- The phone in the same private network.

Recordings added from the phone are stored and transcribed on that computer, not on
the laptop. Each computer has its own list.

## Set up the computer

1. Install it, and load the speech model once:

   ```bash
   git clone https://github.com/FriedrichHi/local-call-assistant.git
   cd local-call-assistant
   python3 -m venv .venv
   .venv/bin/pip install -e ".[transcription]"
   .venv/bin/python -c 'from faster_whisper import WhisperModel; WhisperModel("small", device="cpu", compute_type="int8")'
   ```

2. Write `~/.local/share/local-call-assistant/config.toml`. Take the computer's
   full name from `tailscale status`, and keep the port:

   ```toml
   [transcription]
   enabled = true
   model = "small"

   [page]
   public_origin = "https://computer.your-network.ts.net:9443"
   ```

3. Update Tailscale, then make the page reachable in the private network:

   ```bash
   tailscale serve --bg --https=9443 8377
   tailscale serve status      # port 9443 must be "tailnet only", not "Funnel on"
   ```

   If the first command asks for HTTPS certificates, switch them on for your network
   in the Tailscale admin console.

   > **Keep `--https=9443`.** Without it the page is added to port 443. If this
   > computer already publishes something there with Tailscale **Funnel**, the page
   > would be on the public internet too. Funnel works on ports 443, 8443 and 10000
   > only, so it cannot reach 9443. As a second safeguard the page refuses every
   > request that came through Funnel; it relies on a mark that current Tailscale
   > versions set. Keep the port in `public_origin` too.

   If you share your Tailscale network with other people, limit in its access rules
   who may reach this computer. They would see the sign-in page, not the recordings.

4. Start it, and try it before making it permanent:

   ```bash
   .venv/bin/lca serve --no-browser
   .venv/bin/lca page-key       # in a second terminal: the key for the phone
   ```

5. To keep it running, save this as
   `~/.config/systemd/user/local-call-assistant.service` with your own path:

   ```ini
   [Unit]
   Description=Local Call Assistant page

   [Service]
   ExecStart=%h/local-call-assistant/.venv/bin/lca serve --no-browser
   Restart=on-failure
   UMask=0077
   NoNewPrivileges=yes

   [Install]
   WantedBy=default.target
   ```

   ```bash
   systemctl --user enable --now local-call-assistant
   loginctl enable-linger       # keeps it running when you are not logged in
   ```

For [summaries](summaries.md), install `".[transcription,summaries]"` in step 1, sign
in once with `claude` as the same user, add `[claude]` with `enabled = true` to the
file in step 2, and restart the service.

To undo it: `systemctl --user disable --now local-call-assistant`,
`tailscale serve --https=9443 off`, and `loginctl disable-linger` if nothing else
needs it. The recordings stay in `~/.local/share/local-call-assistant`.

## On the phone

1. Open the address from `public_origin`, with the port. Enter the page key once;
   the phone stays signed in for 30 days. Send the key to yourself in a way you
   trust, for example through your password manager.
2. Add the page to the home screen (browser menu, "Add to home screen").

Then, for each conversation:

1. **Ask everyone.** The page has a sentence to read out.
2. Record with the recorder app.
3. On the page, choose the file, answer the question, and press "Add and
   transcribe". Keep the page open until it says "Added".
4. Read the transcript there later. Without a graphics card it can take as long as
   the conversation itself: on an 8-core home server, 200 seconds of speech took 173
   seconds with the "small" model (2026-12-12). You can close the page meanwhile.

Lost the phone? On the computer: `lca page-key --replace`, then
`systemctl --user restart local-call-assistant`.

## First check

Record yourself for a minute, add the file with "Only my own voice can be heard",
and read the transcript. Then delete the recording on the page.
