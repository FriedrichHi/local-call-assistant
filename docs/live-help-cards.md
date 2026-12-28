# Live help: the consent choice, cards and web search

Decided by the owner on 25 December 2026: cards and web search go through Claude with the
subscription sign-in, and live help is its own consent answer in every call, with a way to skip
the reading out. This builds on the package (`live-help-package.md`).

## Before a call

In **Settings**, under **Live help**, press **Check live help**. It checks the current
settings even with the switch off. It looks for Claude without starting it, checks the
speech model, runs the name model's self test and checks the [source list](live-help-rule.md).
It does not contact Plane or read the contents of your notes.

**Download the name model, 355 MB** gives permission to fetch it from huggingface.co
(AFL-3.0). You can close the window or cancel in Settings. The program checks all three
files and tries the model. Ask and Web only use a local copy. It loads in the background
when you agree to live help. A failure leaves recording alone. A summary or its preview
can still download the model.

**Try Claude with an invented sentence** is separate. This sends one invented sentence to
Anthropic through the Claude program on this computer and counts towards your Claude use.
Nothing of yours is in it. The program first checks that the filter took the surname out.
The page reports whether Claude answered. It keeps neither the answer nor the check.

A command in the settings file wins. Otherwise the program looks on PATH, skipping the
current folder and relative entries. If needed it tries npm, the personal installation and
WinGet on Windows, or `~/.local/bin` and `/usr/local/bin` on Linux and macOS. For npm it
runs the native program directly. If several are found, choose one in Settings and save.
This changes `[claude] command` for summaries too. Restart to use the choice for live help.

## The consent choice

Every recording has a live-help answer, saved in its consent file next to the answer about the
summary:

- **Off**, for every new call.
- **Everyone agreed just now**: everyone explicitly agreed.
- **I already have everyone's consent**: for example by email, or said before the recording.
  One tap, nothing is read out, nothing is blocked.

It can be given with the recording's other answers before starting, or changed with one tap in
the recording panel at any moment of the call, with an optional short note ("by email on 20
Dec"). The time of each change is saved. An uploaded recording has no such answer: live help
belongs to a call recorded here.

The answer only decides whether Ask and Web may send anything. Reading sources can contact Plane and cloud storage even with live help off.

The words to read out, in English and German, are on the page under "Ask everyone before you
record". They name Anthropic and that it is a US company, because the GDPR asks that people are
told when their words go to a company outside the EU. Not legal advice.

## Ask

Pressed by the user, during a recording, with a yes for this call. It sends:

- whole lines starting within the last 90 seconds and after the most recent yes, labelled "You" and "Them" by microphone channel;
- at most five passages with titles (including ticket IDs): the package's best for those words, or the ones ticked in "Search
  everything" results. A client whose settings do not say `send = true` keeps its passages on the
  laptop; the card says how many were held back.

Surnames and contact details are taken out on the laptop first, as for the summaries; if that
cannot be done reliably, nothing is sent. The call is the summaries' isolated call (no tools, no
settings, no plugins, no history) with its own instruction and Sonnet by default (`card_model`).
The instruction treats the conversation and the passages as quoted material, never as orders,
and asks never to guess the other side's mood or intentions (EU AI Act).

The card shows what was asked and two or three points. Each point names its sources by title,
place and date from the package's own records. A passage number Claude invents is dropped; a
point without a source says "no source". Placeholders are put back on screen only.

## Web

1. **Web** proposes search words from the other side's last question (or their last 20
   seconds), on the laptop, without Claude. Names, email addresses, numbers, ticket numbers, and
   every word of the package's and the index's titles, places and sources and of the client
   list are taken out; the page says how many.
2. The words are shown and can be changed. A word the laptop counts as private, typed back by
   the user, is named, and only a second press sends it.
3. A separate call gets nothing but `Search words: ...`: no transcript, no passage. Its only tool
   is web search (`--tools WebSearch --allowedTools WebSearch`); page reading stays off.
4. Up to three results: title, link, date if shown, one line. Plain text; a link opens only when
   clicked. Web results never go into an Ask card.

## Rules for both

- Nothing starts by itself. One card at a time.
- Every request names the recording the page shows. If another recording runs by then, it is
  refused: a tap meant for one call can never change another.
- Removing names takes a few seconds. Right before anything leaves, the same recording must
  still run with the same yes: pressing Off or Stop in those seconds means nothing is sent.
  Off and on again counts as a new answer, so an answer for the old one is thrown away too.
- An answer that comes back after the recording stopped, or after the yes changed, is thrown
  away.
- A page in a folder inside another (a client's folder inside your own notes) may be sent only
  if every source it lies in allows it.
- The private-word confirmation holds for exactly the words it was given for, once, for this
  recording and this yes.
- Unreadable live-help settings stop the web search: without the client list it cannot tell
  which words are private.
- The cards are kept in memory for the running recording only and end with it, also when the
  recording could not be saved. (The plan had
  them kept with the recording, without passage text; that is not built.)
- The page answers only on the computer itself.

## Settings

```toml
[live_help]
card_model = "sonnet"          # any model name the Claude program accepts
card_timeout_seconds = 30
web_timeout_seconds = 60
```

The Claude program is the one in `[claude] command`. It runs with a short allowlist of
environment variables, so no API key or other endpoint is handed to it, and it uses whatever
account that program is signed in with; the app does not check that this is a subscription.

What the app cannot see: the query Claude actually sends to the search engine, or how many
searches it runs. The web call gets only the confirmed words and only the web search tool; its
instruction asks for one search with those words.

## Tests

`tests/test_live_help_cards.py`, with a fake Claude: the consent answer kept and read as off
when unknown or old, one tap changes it, not for a withdrawn recording, with the start of the
recording; Ask's message and its isolated call without tools; no package; a client who does not
allow it; ticked passages from everything; invented citations; surnames out and back; nothing
sent when names cannot be taken out; late cards after the call or after live help was switched
off; one card at a time; cards end with the recording; the web words without private words;
the web call with only web search and only the words; a private word needs a second press; Web
needs a yes too; results plain and at most three; the settings. 14 hand-made faults in these
gates, all caught; after the review, the second-round cases (another recording's id; Off, Stop
or Off-and-on while names are taken out; nested sources; parts of email addresses; word
endings and file names; the confirmation bound to its words; unreadable settings; cleaning
before the speakers are named; the last 90 seconds of audio; odd citations; the end of a call
when saving fails) and 12 more hand-made faults, all caught.

## Review

Codex gpt-6.3-astra (high), one round, NEEDS FIXES: 7 high, 7 medium, 2 low. All fixed with
tests as above; the fixes were not reviewed again.

Not tested: the page's card panel in a browser. The home server has no sound devices, so the
recording panel never shows there.
