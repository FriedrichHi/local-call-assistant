# Summaries, and the filter before them

**The text is not anonymous.** In 220 fresh invented everyday calls the filter missed 103 of 334
surnames and contact details, among them 43 of 139 surnames
([measured](privacy-bench.md) on 27 December 2026). A real call can be better or worse.

A summary is written by Claude (or a Hermes server), so for that the text of the
conversation has to leave your computer. By default, names are shortened and
contact details are taken out, on your computer, as far as the filter finds them; it
[misses some](#what-it-does-not-do). This is off until you switch it on.

| Said | Sent |
|---|---|
| This is Anna Miller. | This is Anna. |
| Mr. Henderson agreed. Henderson will pay. | Mr. [Person 1] agreed. [Person 1] will pay. |
| Write to anna dot miller at example dot org. | Write to [Email 1]. |
| My number is 0171 5551234. | My number is [Phone 1]. |
| We are at 42 Baker Street, London NW1 6XE. | We are at [Address 1], London [Address 2]. |

The same person or detail gets the same placeholder throughout, so the summary makes
sense. In the answer the placeholders are filled in again, on your computer. The list
of what was replaced never leaves it.

## People’s names

**Take names out before text is sent** starts on, including after an upgrade.
In config.toml this is `remove_names = true` under `[privacy]`. Switch it off
to leave people's names in. Both modes filter emails, phone numbers, addresses
and links. Only name removal needs the model. Web has a separate setting.

The client’s own choice overrides the default for Ask and summaries. If you
choose **Send names as they are**, names stay in even if the default changes
to **Take names out**. With **As the default** or no client, a stricter
default applies before sending, including on retry.

The recording keeps the call’s choice even if you turn the summary on later.
If the page said names would be taken out when you said yes, they stay out.
Opening a package during recording can only tighten the choice. If that
package takes names out, they stay out even after you close it.
Because the recording stores no client ID, changing the client to **Take names
out** after the call cannot affect it, so switch off the summary for that recording.

Uploads, command-line imports and fresh consent without a client use the
default. A recorded requirement to take names out still holds. Missing or
damaged name choices count as taking names out. `lca summary` uses the call’s
choice and `lca preview` prints the mode it used.
**What Claude was given** shows the actual mode, with old summaries counted
as names taken out.

## Switch it on

```bash
pip install -e ".[transcription,summaries]"
```

```toml
[claude]
enabled = true
```

This uses the `claude` program and its sign-in, see
[architecture](architecture.md#configuration-configtoml). When name removal is on,
a small language model finds names on your computer. The first use can download it
from Hugging Face (355 MB). No call content goes there. To try it before a real call,
choose a recording with name removal on, a transcript and confirmed consent.

```bash
lca preview <job>        # prints what would be sent, and sends nothing
```

If name removal is required and cannot run,
because the model is missing, damaged or does not work on this computer, nothing is
sent and the summary fails with a message. A draft note then waits too, until you try
again or switch the summary off for that recording.

## Read it before it is sent

The text is sent right after the transcription. To look at it first, leave the summary off.
For a recording that is not confirmed yet, when everyone agreed:

```bash
lca consent <job> --everyone-agreed --no-summary
lca process <job>
lca preview <job>           # prints the text that would be sent, and sends nothing
```

(Already confirmed, but not processed yet? Then start with `lca summary <job> --off` instead
of the first line; it leaves your answer and remark as they are.)

**Stop here and read it.** If the preview failed, or shows something that must not go out, leave
the summary off. If you are content with it:

```bash
lca summary <job> --on
lca process <job>           # this sends it
```

The program adds one line with the recording's random ID above the text.

The page has no such preview: leave the summary unticked there, use `lca preview`, and then let it be
written from the recording's own page.

## Per recording

Once it is switched on, the page asks with every recording whether Claude may write a
summary. The box starts empty. Tick it or add `--summary` only after everyone agrees. Later, the
recording's own page has a button to remove the summary or to have one made, and
"What Claude was given" shows the exact text that was sent.

```bash
lca consent <job> --everyone-agreed --no-summary
lca summary <job> --off     # makes none, removes one that was made
lca summary <job> --on
```

Recordings that you confirmed while no such service was switched on are not summarised
by themselves: you were not asked about them.

Switching it off removes the summary, the copy of the sent text and the list of
replacements. It cannot take back what was already sent, and a note in your vault
stays as it is. Withdrawing consent and deleting remove the same files.

## What it does not do

**The text is not anonymous.** It is much less personal, but someone who knows the
people could still recognise them from what is said. Do not send a conversation that
must not be read by others; leave the box empty.

- [The measurement](privacy-bench.md) covers the three sets and known gaps. Check
  names that stand alone, especially when speech recognition changes the spelling.
- **An earlier, easier check** on 2026-12-12 used made-up sentences and
  conversations in German, English and Portuguese: each time a new text was tried for
  the first time, 9 of 164 surnames and contact details got through, about one in
  eighteen. After the rules were improved, 3 of 210 in all texts still do, among them
  "the Hendersons". Expect worse in real calls, above all where the speech recognition
  wrote a name in a strange way. Look at `lca preview` or "What Claude was given" for
  your first recordings.
- **Even with name removal on, first names can stay**, and so do companies, places, job titles, dates and amounts. A
  company named after a person ("Zimmermann GmbH") often keeps its name. A year or
  another short number soon after "call me" or "number" may be taken for a phone number.
- For names that put the family name first, such as many East Asian ones, the first
  word is kept, which may be the family name.
- Other personal details, such as account numbers of fewer than seven digits, a date
  of birth or an illness, are not looked for.
- In text without any capital letters a few British postcodes stay ("ls9 8st", which
  looks like "1st"), and a row of single letters is taken for a spelled name.
- A word that is also somebody's surname in the conversation can be replaced by mistake
  ("Koch", "Weiß").
- It was tested in German, English and Portuguese only.

Tell the people in the conversation that an AI service writes a summary; the page has
a sentence for it.
