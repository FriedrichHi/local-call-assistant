# Summaries, and the filter before them

A summary is written by Claude (or a Hermes server), so for that the text of the
conversation has to leave your computer. Before it does, names are shortened and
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

## Switch it on

```bash
pip install -e ".[transcription,summaries]"
```

```toml
[claude]
enabled = true
```

This uses the `claude` program and its sign-in, see
[architecture](architecture.md#configuration-configtoml). Names are found by a small
language model on your computer. It is downloaded from Hugging Face the first time
(355 MB); nothing about your calls is sent there. To load and try it before the first
real call, use a recording that has a transcript and confirmed consent:

```bash
lca preview <job>        # prints what would be sent, and sends nothing
```

There is no setting to send the text unchanged. If the names cannot be taken out,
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

The page has no such preview: untick the summary there, use `lca preview`, and then let it be
written from the recording's own page.

## Per recording

Once it is switched on, the page asks with every recording whether Claude may write a
summary. The box is ticked; untick it to keep a conversation to yourself. Later, the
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
must not be read by others; untick the box for it.

- **It misses things.** On 2026-12-23, invented conversations that were made difficult on
  purpose and not used to write the rules were run through it: 58 of 196 surnames and
  contact details got through in part or whole (29.6 percent), among them 22 of 56
  surnames, 16 of 44 phone numbers and 14 of 48 email addresses. The conversations and
  the script are in [pull request 11](https://github.com/FriedrichHi/local-call-assistant/pull/11). They cannot say
  how often a real call leaks, but do not expect a clean text.
- **An earlier, easier check** on 2026-12-12 used made-up sentences and
  conversations in German, English and Portuguese: each time a new text was tried for
  the first time, 9 of 164 surnames and contact details got through, about one in
  eighteen. After the rules were improved, 3 of 210 in all texts still do, among them
  "the Hendersons". Expect worse in real calls, above all where the speech recognition
  wrote a name in a strange way. Look at `lca preview` or "What Claude was given" for
  your first recordings.
- **First names stay**, and so do companies, places, job titles, dates and amounts. A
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
