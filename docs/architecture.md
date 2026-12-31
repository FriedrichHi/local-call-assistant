# Architecture

```text
capture (existing recorder, or RecordingSession)
  -> spool: audio file + manifest, checksummed, crash-safe
  -> transcription (optional, faster-whisper, local; or on the homeserver over SSH)
  -> analysis (optional, Claude CLI or Hermes, cleaned text only)
  -> note (optional, Obsidian draft, never overwrites)
```

## Runtime folder

All data lives outside the repository, in a per-user folder:

| Platform | Default |
|---|---|
| Windows | `%LOCALAPPDATA%\local-call-assistant` |
| macOS | `~/Library/Application Support/local-call-assistant` |
| Linux | `$XDG_DATA_HOME/local-call-assistant` (or `~/.local/share/...`) |

Set `LCA_HOME` or pass `--home` to use another folder. Inside it:
`recordings/` (audio), `manifests/` (one JSON per recording), `transcripts/`,
`analysis/`, `consent/` (one JSON per recording), `incoming/` (uploads in
progress), `locks/`, `page-window/` (desktop engine data), `page-key` and the optional `config.toml`.

## Guarantees

- **Audio first.** A recording's manifest exists before its first byte of audio,
  and audio is flushed on every write. Nothing downstream deletes or rewrites
  spooled audio; only `lca delete`, which you run, does.
- **Crash recovery.** A recording whose process died is sealed as
  `interrupted` with the audio it had (`lca recover`, also run by
  `lca process`). A recording still owned by a live process is left alone: the
  owner holds an OS file lock that disappears when it dies.
- **Checksums.** Every spooled file has a SHA-256 in its manifest, and each
  stage re-checks it before reading the audio.
- **Visible retries.** Every stage attempt is recorded with its time, outcome
  and error. Failed stages retry on the next `lca process`, up to
  `max_attempts`; `lca retry <job> --stage <name>` resets the budget.
- **Consent.** No recording starts, and no stage runs, without confirmed consent
  (see [privacy and consent](privacy-and-consent.md)). It is stored beside the
  manifest, not in it, because a running stage holds the manifest in memory and
  writes it back later. Withdraw and delete write their mark first. Whoever holds
  a job's lock applies the mark after its own last write, so no result can come
  back. Manifests have schema version 2, which versions without consent refuse;
  version 1 is still read, as not confirmed.
- **One bad recording does not stop the others.** A damaged manifest is listed by
  `lca status`, and a recording that cannot be recovered is reported.
- **Ingest is read-only.** `lca ingest` copies a recorder's file, verifies the
  copy and never modifies the original. The same file is not ingested
  twice, and not again after it was deleted.

## The page

`lca serve` is a small HTTP server on 127.0.0.1 ([page](page.md)). It does nothing
the command line cannot do. `web/server.py` checks requests, `web/service.py` does
the work through the same spool and pipeline, and `web/worker.py` runs
`lca process <job>` as a child process, one at a time. A crash in the speech model
therefore cannot end the page, and withdrawing consent ends the work and
everything it started (on Windows as far as `taskkill` can reach it).

## Recording

`capture/` delivers sound and knows nothing else; there is one backend, for
Windows. `recording/recorder.py` asks for consent, owns the one running recording
and writes it through `RecordingSession` into the spool, so everything the spool
guarantees holds for it. `recording/timeline.py` puts both sound sources on one
clock. See [recording](recording.md).

PortAudio keeps the same device list while in use. The two starting streams
stay in the main process. During a call each list request and each replacement
gets a fresh interpreter running `capture/side_process.py`. A bounded pipe
protocol carries the request, device list or format, PCM and stream activity.
The helper watches its input for EOF. A Windows job also ends it on parent
exit. A broken or stalled helper affects only its side.

`recording/devices.py` opens a candidate off the writer thread. The writer
accepts an active loopback or a microphone that has sent samples. It puts a
change marker between the last old buffer and the first new one. Only this
side settles at the cut and starts a fresh resampler. The other side keeps
its timing history. The same stereo bytes go to the spool and the live draft.

The local page saves chosen device IDs in browser storage when available.
The Windows recorder also keeps them in `sound-devices.json` for the
call-start question and the next private window. Each ID
hashes the Windows name and its occurrence number. Identical devices may
trade places if Windows lists them in a different order. Device names and
choices stay out of recordings and manifests.

## Configuration (`config.toml`)

```toml
max_attempts = 3
ingest_min_age_seconds = 60

[transcription]
enabled = true
model = "small"        # tiny, base, small, medium, large-v3 ...
device = "auto"        # auto = try CUDA, fall back to CPU
language = "de"        # omit to auto-detect
mark_speakers = false  # only for calls recorded here
speakers = false       # local speaker numbers, needs the download in Settings
terms = []             # spelling hints for local transcripts, one string per entry

[obsidian]
inbox = "C:/path/to/vault/Inbox"

[homeserver]           # optional: transcribe on another machine over SSH instead
enabled = false
host = "homeserver"    # an SSH host or alias from your ssh config (key login)
remote_command = "/home/you/local-call-assistant/.venv/bin/lca"
# ssh_command = "ssh"  # one executable; an absolute path may contain spaces
timeout_seconds = 3600

# Analysis: enable at most one of [claude] and [hermes]. Both are off by default.
[claude]               # the Claude Code CLI, signed in with a Claude subscription
enabled = false
command = ["claude"]
# model = "sonnet"     # omit to use the CLI's default model
timeout_seconds = 600

[page]                 # the local page, see page.md
port = 8377
# public_origin = "https://computer.your-network.example"

[hermes]               # alternative: a Hermes API server
enabled = false
base_url = "http://127.0.0.1:8642"
api_key_env = "LCA_HERMES_API_KEY"
```

## Privacy

Recording, transcription and note writing run on this machine by default, and
audio never leaves it unless `[homeserver]` is enabled, or a device you signed in to the
page plays it. Enabling analysis sends text only, and only after the filter ran, which can
miss details. `integrations/analysis.py` is the one way
to both services: it checks that this recording may be summarised, takes out surnames
and contact details (`privacy/`), checks again, keeps a copy of the exact text
(`analysis/<job>.sent.txt`) and of what was replaced (`<job>.replaced.json`), and
only then hands the text over. Any problem on the way fails the stage before
anything is sent. See [summaries](summaries.md).

- **`[claude]`** runs `claude -p` locally, which sends that text to
  Anthropic under the signed-in Claude account. The call is isolated: no
  tools, no MCP servers, no user or project settings (so no hooks or plugins
  that could copy the transcript elsewhere), no saved session, and an empty
  temporary working directory. It gets only an allowlist of basic operating
  system variables, so nothing inherited can switch it to API billing or
  another provider, change its endpoint, add headers, route it through a proxy
  or load plugins. The native executable is run directly (npm's `claude.cmd`
  is resolved to the `claude.exe` it wraps; other `.cmd`/`.bat` launchers are
  refused), and the transcript goes in on standard input, never on the command
  line, from a temporary file that is deleted when the call ends.
  `command` may not contain options, and `model` must be a plain name.
- **`[hermes]`** sends it to the Hermes API server and from there to whichever
  model provider Hermes uses. Plain HTTP is refused except to a loopback
  address, redirects are refused, and system proxy settings are ignored. The
  API key is read from the named environment variable, never the config file.

- **`[homeserver]`** sends the recording's audio over SSH to the configured
  host for transcription. See [homeserver](homeserver.md).

Error messages stored in manifests are fixed texts and never quote the
service's output.

Every stage reads only audio inside the spool: a manifest whose audio file is
not `recordings/completed/<job id>.<extension>` (a plain file, not a link) is
refused before anything reads or sends it.

## Not built yet

A tray icon, an installer, names for the speakers and Linux/macOS capture (OPS-60).
