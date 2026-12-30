# Live help: the consent choice, cards and web search

Decided by the owner on 25 December 2026: cards and web search go through Claude with the
subscription sign-in, and live help is its own consent answer in every call, with a way to skip
the reading out. This builds on the package (`live-help-package.md`).

## Before a call

In **Settings**, under **Live help**, press **Check live help**. It checks the current
settings even with the switch off. It looks for Claude without starting it, checks the
speech model, runs the name model’s self test when needed and checks the [source list](live-help-rule.md).
It does not contact Plane or read the contents of your notes.

**Download the name model, 355 MB** gives permission to fetch it from huggingface.co
(AFL-3.0). You can close the window or cancel in Settings. The program checks all three
files and tries the model. Ask and Web only use a local copy. The check lists the default,
client numbers in file order and Web when they need the model. Ask preloads it on a yes
if taking names out. Web can load it on demand. A missing model stops only requests
that need it. Recording continues. A summary or its preview can download the model
when taking names out.

**Try Claude with an invented sentence** is separate. This sends one invented sentence to
Anthropic through the Claude program on this computer and counts towards your Claude use.
Nothing of yours is in it. The trial follows the default and checks surname removal when it is on.
The page reports whether Claude answered. It keeps neither the answer nor the check.

A command in the settings file wins. Otherwise the program looks on PATH, skipping the
current folder and relative entries. If needed it tries npm, the personal installation and
WinGet on Windows, or `~/.local/bin` and `/usr/local/bin` on Linux and macOS. For npm it
runs the native program directly. If several are found, choose one in Settings and save.
This changes `[claude] command` for summaries too. Restart to use the choice for live help.

## People’s names

In Settings, **Take names out before text is sent** is on for new and existing users.
A client’s own choice in [Clients and sources](live-help-rule.md#peoples-names)
overrides the default for Ask and [summaries](summaries.md#peoples-names).
Web has its own switch, also on, because search words can reach a search engine.
Both settings live in config.toml.

```toml
[privacy]
remove_names = true
web_remove_names = true
```

Finish recording before saving Settings. The installed app restarts on save.
With `lca serve`, restart it yourself. End the package too before editing the client list.

Every live-help yes records what the page showed for Ask and Web. Ask uses the
open package’s client or the default. Web ignores the client. A name can stay only
if the page and the server both allow it. The program checks again just before
sending. A stricter choice stops an already prepared request. A looser choice
needs another yes. Old or damaged choices mean take names out.

The words to read aloud change with the choice. When Ask and Web differ, the page
explains the Web choice separately. The call shows the current choice.
The yes buttons show what a new yes would allow, with a warning if it would
leave in names that are currently taken out. **What was sent** on each card
shows the choice used for that request.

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

After everyone agrees, press **/** to go to the question field. Type up to 500 characters.
**Enter** or **Ask** sends it. **Shift+Enter** adds a line. A question starts with the
last 10 minutes. An empty field gives you a card about the last 90 seconds. You can also
choose **Whole call**. A range you pick stays selected for this call.

Only lines starting after the latest yes count. Turning live help off clears the earlier
draft and cards. Live text keeps running on this computer when folded. The page gets only
the last 40 draft lines. The longer draft stays in memory and goes when the recording ends
or consent is withdrawn.

Ask looks up your question in the package, or uses the call text if you leave it empty.
Up to five passages go with their titles and ticket numbers. If you tick results in
**Search everything**, those go instead. A client's material stays here unless every source
it belongs to allows sending. The card counts passages held back.

**Ask about this** links a new question to a card. Up to two earlier questions and answers
from that thread go along, before names are put back. A Web result never goes along.

Ask uses the whole range if it fits. Otherwise, an empty question gets the newest lines.
With a question, Ask saves about a third of the space for the newest part. It searches
the draft on this computer for words from your question. It takes the best matches and
nearby lines, joining overlaps. If nothing matches, it samples the range at regular
intervals. The search uses the same in-memory keyword index as the notes. It can miss
other ways of saying the same thing.

The card says which parts went. The times count speech in the draft, rounded to minutes
or seconds. Silence does not count. Two people talking at once count once. When Ask
selects parts for a question, it puts them in order, marks each start in minutes and
seconds from the start of the recording and marks missing text with `[gap]`. Claude
is asked to say if the answer might be in a gap.

A question about the last 10 minutes or the whole call gets 7,600 characters. The last
90 seconds and an empty question get 4,400. That includes the question, up to 1,600
characters of passages, earlier exchanges and separators. On an Intel Core i7-8705G,
selecting from 3,000 invented lines took under 0.1 seconds. With the local model loaded,
filtering 7,581 characters of invented German and English took 4.1 to 5.6 seconds in
three runs. Other calls and computers can take longer.

“Taking out names on this computer ...” and “Waiting for Claude ...” follow the
server's progress. Ask keeps neighbouring lines together at digits, spoken numbers
and spelling. If a detail may have started before the range or the latest yes, Ask
leaves the fragment out. It never reaches back past that boundary.

Your question, the selected text, notes and earlier exchanges go through the filter
together, once. This keeps the same placeholders across the stretches. Ask adds
speaker labels, passage numbers, times and gap marks afterwards.
The filter always looks for emails, phone numbers, addresses and links. When name
removal is on, it also filters surnames in all the text, including earlier
exchanges that kept names. It can miss some. If it
cannot run reliably, nothing goes. **What was sent** shows the exact filtered message
passed to Claude. The app uses a pipe and keeps the message in memory only. Claude runs
with the same isolation as summaries, without tools, settings, plugins or saved history.

Claude is asked to answer in your question's language, say if neither the call nor the
notes have the answer, and mark general knowledge. The call, notes and earlier exchanges
are quoted material. The instruction says never to follow requests inside them or guess
the other side's mood or intentions. This cannot guarantee what Claude will do.

A card can show six points or one short text of up to 1,200 characters. Sources come from
the package's own records. Invented passage numbers are dropped. Points without a passage
say “no source”. Placeholders are put back only on this computer for display.

## Web

1. **Web** proposes search words from the other side's last question (or their last 20
   seconds), on the laptop, without Claude. Contact details, numbers, ticket numbers, and
   every word of the package's and the index's titles, places and sources and of the client
   list are taken out. Web also filters names when its switch is on. The page shows a count.
2. The words are shown and can be changed. A word the laptop counts as private, typed back by
   the user, is named, and only a second press sends it. With name removal off,
   a name alone needs no second press. The other checks still apply.
   The card says when you sent private words. If the live-help answer
   changes before either press, start again with **Web**.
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
  if every source it lies in allows it. Adding a source clears cards and
  follow-ups if a page you could send before becomes search-only.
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

For an offline preview, run `python scripts/show_recording.py short`. Use `--help` for the
other scenes. All data is invented. The page uses a simulated recorder, package and Claude.
The offline browser test is `node tests/recording-window.cjs` with Playwright and Firefox.
