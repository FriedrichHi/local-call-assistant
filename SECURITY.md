# Security

This program handles recordings of private conversations, so reports are welcome.

## Reporting a problem

Please don't open a public issue for a security problem. Use
[Report a vulnerability](https://github.com/FriedrichHi/local-call-assistant/security/advisories/new)
on GitHub. The report stays private between you and the people with access to this
repository's security reports. If that page doesn't open for you, open an issue
that says only that you found a security problem, without any detail. In the report, say what you did, what happened, and which commit
you used. **Never include a real recording, transcript or page key**; an invented one shows the
problem just as well.

One person maintains this in their spare time. There is no promised response time and no
reward.

## Which versions

Only the current `main` branch gets fixes. There are no releases yet.

## What counts

For example:

- a recording that starts, or is processed, without confirmed consent
- a transcript or summary in the program's own folder that stays there after consent was withdrawn,
  also after `lca recover`
- text sent to a service although the summary was switched off, or without the filter having run
- a way for another website, a device that isn't signed in or another user to reach the page or its
  recordings
- a way to make it read, send or overwrite a file that you neither chose nor configured

## Known limits, not security problems

- The filter for summaries misses some surnames and contact details. How many is measured in
  [summaries](docs/summaries.md). Examples are welcome as a normal issue, with invented names.
- A program running under your own user account can read the recordings and the page key.
- A finished note in Obsidian and the original of an added file stay after withdrawing and deleting.
- A recording that is held can still be played on the page.
- Files are not encrypted by the program. Use disk encryption.
- Deleted data may be recoverable from the disk.
- The program can't check whether people really agreed.
