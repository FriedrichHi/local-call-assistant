# Live help: what it may read

The packer and "Search everything" use these checks before reading a source.
The code is in `src/local_call_assistant/live_help/`.

## Make your list

On the computer that records, open **Settings → Live help → Clients and sources**.
Finish any recording and end any package first.

1. Add each client and other spellings of their name. Each needs at least three letters.
   Leave sharing off unless your agreement lets pages go to Claude.
2. Add a folder or a file by its full path. On Windows choose Mine or a client
   and press **Choose folder** or **Choose files**. You can select several files. The page checks
   the path without listing anything inside. Choose a specific folder, outside the
   recordings. Avoid links, network drives, your whole home folder or a whole cloud
   folder. List any extra subfolders to skip, one per line.
3. For Plane type the short project key, such as `SSG`. Set the project ID and workspace
   [separately](live-help-package.md#turning-it-on). The API key belongs in the
   environment, usually `PLANE_API_KEY`. The page never asks Plane for a project list.
4. A new source stays hidden. Pick a client or **Mine**. Passages from Mine can go to
   Claude on Ask when everyone agreed. Removing a client leaves their sources unsorted.
   Their names also stop protecting mentions in other pages.
5. Press **Review before saving**. Check each call, including one without a client.
   This shows what the rules allow. It cannot tell which pages will pass the text checks
   or whether Plane will answer. **Save list** keeps one previous copy with `.bak`
   added to the filename and runs **Check live help**. It leaves the live help switch alone.

The page keeps comments, order and extra exclusions. If another editor changed the file,
open the list again. If the file has a mistake or an edit cannot be made safely, use
**Open the file**. For a custom filename or without the Windows editor, the page gives the location.
For example, the page can keep a list written across several lines but may need you to
edit that list in the file. The editor accepts up to 50 clients and 50 sources and
limits each request and file to 64 KiB.

A file source permits just that file. The reader opens the parent one step at
a time and never lists it for the file. Every containing source must allow the
read, including when you pick a path by hand. Every containing source must
also allow sending before Ask can send a passage. The notes inbox and recordings
stay out. Removing a source changes the list only. The files stay where they are.

Beta 4 and older refuse a list that contains `kind = "file"`. Remove file sources
and save the list before going back. Temporary choices never change this file.

The walk uses sorted names in each folder, depth first. It checks up to 20,000
entries per source and stops at 5,000 usable files or 100,000 passages per package.
A text file over 2 MB is skipped. When the review reports a limit, choose a
smaller folder to check the files you need.

## People’s names

**As the default** follows Settings and leaves the key out. **Take names out**
writes `remove_names = true` on that client. **Send names as they are** writes
`remove_names = false`. Only true and false are accepted. The client’s own
choice overrides the default for both Ask and summaries. Without a client the
default applies. Web has a separate choice for all calls.

The setting affects only people's names. It leaves `send`, the never-list,
other clients and every page check below unchanged.

Beta 3 and older refuse a clients file that contains `remove_names`. Choose **As the default**
for every client and save the list before going back a version.

## Check the list before a call

In Settings, under Live help, press **Check live help**. It checks the file and reports
each source by number in file order. It tries to open each local folder without opening
the notes. It skips Plane because that would contact Plane. The count shows how many sources
allow sharing in principle. A package, the other checks and everyone's yes still matter.
With no valid list, Ask can use the live text alone. Web needs a valid list to check
private words. Neither downloads the name model. Get it in Settings if either will take names out.

## The rule

Decided on 24 December 2026.

- **Never read:** passwords and keys, the journal, health, finances, the inbox, raw notes and
  the private to-dos. No button and no setting opens these, not even for one call.
- **Other clients are hidden.** During a call for a client, everything about every other
  client is hidden, titles included. A source with no client label counts as another
  client's. A call that is not for any client hides all clients.
- **Ask** reads only the sources picked for the call. **Search everything** reads every
  source that is the user's own or this client's, and the never-list still holds.
- **Fails closed.** Whatever cannot be shown to be allowed is held back: an unknown source,
  a missing or malformed settings file, an odd path, a link, a file that cannot be decoded,
  or an error inside a check.

## How it is enforced

In this order, for every file:

1. **The settings, once.** A source root must be a plain local absolute path, and no folder
   on the way to it may be on the never-list. A root inside another source counts for both:
   each source a path lies in must allow it.
2. **The path, before anything is opened or listed.** A direct read, and a walk of a source
   that lies inside another, checks the outermost root and every folder on the way exactly as
   a walk checks them before listing, so neither can reach what a walk from the top would
   hold. It must lie in a source, compared the
   way the system compares paths (exact on Linux, where a backslash is part of a name;
   without case on Windows). Every folder and the file name are checked against the
   never-list, the source's own `never` folders and the names of other clients. A folder that
   fails is not listed, so nothing inside it is opened, and its name is not reported.
3. **The disk.** The root's real path must be the path as written, so a link, junction or
   short name anywhere above it is refused. Below the root each folder is opened from the
   folder above it without following links. On Linux and macOS this goes through folder
   handles, so a folder swapped for a link between the check and the opening is still
   refused. A file must be a plain file (not a link, pipe or device) with exactly one name: a
   hard link would be a forbidden file under an allowed name. Then a known text type, at most
   2 MB, valid UTF-8, or a supported [document](#document-checks) up to 25 MB. Cloud placeholders of Proton Drive and OneDrive are the one kind of
   reparse point let through.
4. **The names.** Every folder and file name in the path, the root's own included, goes
   through the same text checks as passages: the whole path, then each name alone, with and
   without its extension, as written and with dots, dashes and underscores read as spaces.
   "Diagnose" counts in any case here, because Windows does not tell file names apart by
   case. So `Mara-diabetes.md`, a card number used as a file name, or a
   key used as one, is held.
5. **The text.** Every check runs on every way the text can read: as written, with line
   breaks read as spaces ("API_KEY" on one line and "=value" on the next), and, for HTML,
   with tags joined (`Keller<strong>hof</strong>` is Kellerhof), with tags as line breaks
   (`<h2>Password</h2><p>…` is a label on its own line), with paragraphs broken but bold and
   links joined, and the values of attributes such as `alt` and `title` on their own. Entities
   are decoded, and every reading is also checked with Markdown emphasis taken out
   (`Keller**hof**`, `_Salary_`). The reader checks the original file before splitting
   tables, including the names of secret columns such as `Password`, `Passwort` and `Senha`.
   It also checks each passage in full.
   - **The whole file is held** for a NUL character (text in another encoding, read
     wrongly), a passage longer than 20,000 characters, the tag `no-calls`, another client
     anywhere, a secret column, or a sure sign of a secret. These signs include a
     known key prefix, a private key block, a name such as
     `API_KEY` with `=` or `:`, "password is", an `Authorization:` header, a login in a link,
     or a label line ending on a word such as "Password", "API key is" or "Authorization:"
     (up to 30 characters, a heading, the last line of a passage, or followed by a line of
     up to 80 characters, as a value or passphrase is). The value of a secret can sit in
     any passage near its label. In a name before `:` or `=`, the letters
     `key` inside `keyword` are harmless. `Keyword-Recherche:` and `focus_keyword=` pass.
     `KeywordKey:` and `keyword_token=` still hold the file. The value gets all the usual
     checks.
   - **The whole file is also held** for a health detail, or a bank account, card number or
     personal finance word, in any passage or across passages (a number split over two). Each
     of these is asked on its own, so a weaker reason in the same passage cannot hide it.
   - **A single passage is held** only for a random-looking string without a label (a
     possible key, or a hash). For this check a table stays together, so all its rows
     are held even if they would appear in separate search results.

Blank lines usually separate passages. For CSV files (comma, semicolon or tab) and TSV
files (tab), the reader keeps quoted line breaks inside a record and repeats the first
record as the header. If parsing fails it uses the usual blank-line rule. In a Markdown
file, a table in its own paragraph repeats both its heading and its alignment row.

The reader groups complete rows into passages of about 1,200 characters so several rows
fit in a search result. Wide headers and long rows can take more space. If a single
record with its header exceeds 20,000 characters, or header copies would more than
double the table size, the whole file is held. Nothing is cut to fit. Checks for details
such as a bank number across two rows run on the original sequence as well as the
sequence with repeated headers.

Tickets go through the same text checks. A ticket is held as private to-dos if its project,
its source's project or the prefix of its key is the to-do project, and it is held if those
three disagree, if its project or key is not plain ASCII of the form `PROJECT-123`, or if
any field has the wrong type, holds a NUL character or is too long (500 characters for the
title and each label, 50 labels). Its title and every label must pass the text checks, any
mention of another client in the title, labels or text holds the whole ticket, and the title
counts as the first passage, so a password next to it holds the title too. Client
names match across any run of spaces and line breaks.

What is held back is reported under an opaque label, the source and a short fingerprint of
the path or ticket, with the passage number and the reason. Never with its name or text: the
name of a held file can say as much as its content.

### Document checks

The same path checks come first for Word, Excel and PDF. A separate process
receives the file bytes through a pipe. It gets no file path. It reads one
document at a time, with up to 20 seconds and 512 MB. Python socket calls
are blocked. It never follows links or external references, runs macros or
scripts, opens attachments or unpacks files on disk. A stopped or failed
reader costs just that file.

The limits are 25 MB per document and 2 million characters of extracted text,
including text used only for checks and extra readings of split words.
Office archives can have up to 2,000 entries and 200 MB of unpacked data,
counted as it is read. XML must be UTF-8 and free of document type and entity
declarations. A broken part or a failed check keeps the entire document out.

The reader checks the whole text before it makes any passages available.
A clear credential holds the whole file. As in a text file, a random-looking
string alone holds only the visible passage containing it. In check-only text
it holds nothing. Technical fields such as creation dates and document IDs
are skipped only when the value fits the field. The following extra material
is checked locally and stays out of the package.

- **Word** joins runs within a paragraph. Headers, footers, footnotes,
  endnotes, comments, text boxes, tracked deletions, field instructions,
  text marked hidden directly or by a style, and document properties are
  checked separately from the visible body.
- **Excel** reads sheets in workbook order. Hidden sheets, rows and columns,
  sheet names, shared strings, comments, formulas and document properties
  go through the checks. Visible cells use stored values and cached formula
  results. Cells without saved results stay empty and are counted in review.
  Built-in and custom date formats use the workbook's 1900 or
  1904 calendar. The fictitious February 29, 1900 keeps the workbook out.
  Each sheet uses the tab-separated table rules above.
- **PDF** checks document information, document and page XML metadata,
  annotation strings and supported appearance forms. A second reading
  joins text split by positioning commands to check for credentials, other
  clients and no-calls tags. A scan with an image and only invisible text
  uses that text as the visible page. Beside ordinary text, invisible text
  stays check-only. Encrypted PDFs and layers hidden by default keep the
  file out. A local page or font warning skips that page. Structural
  warnings keep the file out.

These are text readers. They cannot see words in pictures, identify text
covered by other objects or match a viewer's layout, colors and clipping.
They do not inspect binary objects, embedded documents, scripts or earlier
PDF revisions. Complex formatting can change what a viewer shows. See
[the package guide](live-help-package.md#word-excel-and-pdf) for setup.

### The never-list by name

Matched regardless of case, full-width letters and invisible characters, with dashes,
underscores and spaces counted alike (`daily_notes` is `daily notes`), with sort numbers and dates alone taken off for key
names (`10-.ssh` is `.ssh`, `2026-12-24-id_rsa` is `id_rsa`, `10-_netrc` is `_netrc`), with
numbers before or
after the name removed, as sort numbers and dates are written (`10-journal`, `1. journal`,
`2026-12-24-journal`, `Journal 24.12.2026` and `20261224-journal` all count as `journal`), and
against every way of cutting the name at a dot (`journal.2026.md` counts as `journal`,
`server.key.bak` as `server.key`, `backup.auth.json` as `auth.json`). Names that
could be read two ways are refused outright: a trailing dot or space (Windows drops it), a
letter from a non-Latin script, a Windows device name such as `NUL`, a `:` or `\`, or bytes
that are not text.

| Kind | Folder or file names |
|---|---|
| passwords and keys | `.env` and `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.kdbx`, `*.ppk`, `*.gpg`, `id_rsa` and its kin, `auth.json`, `.netrc`, `.npmrc`, `.pypirc`, any name with secret, credential, token or password in it, and the folders `.ssh`, `.git`, `.gnupg`, `.aws`, `.config`, `secrets`, `credentials`, `keys` |
| journal | journal, tagebuch, diary, daily |
| health | health, gesundheit, medical, saúde |
| finances | finance, finanzen, money, bank, tax, steuern, finanças |
| inbox | inbox, eingang, posteingang |
| raw notes | `_raw`, `raw` |
| private to-dos | todo, to-dos; and the tracker project `ME`, always |

The full lists are in `rule.py`. The source's own `never` folders come on top of these.

## The settings file

Settings writes `live-help.toml` in the recordings folder unless `[live_help] rule_file`
names another local file. Keep it out of the repository and away from synced folders. An invented example, with Windows paths (the
tests use Linux paths, so this example itself is not parsed by them):

```toml
[[clients]]
id = "acme"
names = ["Acme", "Acme GmbH"]   # matched in paths and text, at the start of a word
send = true                     # may its material go to Claude? Check the contract first.

[[clients]]
id = "kellerhof"
names = ["Kellerhof"]           # send left out means no

[[sources]]
id = "wiki"
kind = "folder"
client = "mine"
path = 'C:\Users\someone\Notes'
never = ["archive/private"]     # more folders to keep out, inside this source

[[sources]]
id = "acme-repo"
kind = "folder"
client = "acme"
path = 'C:\Users\someone\GitHub\acme-site'

[[sources]]
id = "orchid-plan"
kind = "file"
client = "mine"
path = 'C:/Garden/Orchid/plan.md'

[[sources]]
id = "plane-acme"
kind = "tracker"
client = "acme"
project = "ACME"

[[sources]]
id = "old-repo"                 # no client label yet: hidden in every call
kind = "folder"
path = 'C:\Users\someone\GitHub\old'
```

An unknown key, a client label that is not defined, a relative or network path, a root
inside a never-listed folder, a duplicate id or tracker project, a project key that is not
letters and digits, or a client name shorter than three letters makes the whole file invalid,
and nothing is read. Client names match at the start of words, so "Kellerhofs" and
"Kellerhof_budget" both name Kellerhof.

## What it costs

Measured on 24 and 25 December 2026 on the home server, counts only:

- **an invented client package** (offer, timeline, meeting notes, decisions, a hosting note,
  people pages, 8 tickets; `tests/test_live_help_package.py`): 60 of 73 passages kept. Four
  pages are held whole: a bank account, another client, a sick day, and a hosting note that
  only says where the deploy key is kept. Three of the four should be held anyway; the fourth
  costs one harmless line;
- a technical wiki about tools (41 pages read, its `raw` folder held back by name): 652 of
  1,345 passages kept. 17 pages are held whole for a sure sign of a secret, nearly all how-to
  pages that name API keys and tokens, show settings such as `API_KEY=…` or have a table
  column called "Secret" or "API key"; one is held for a health word;
- the plans folder of a software project: 11 of 15 plan files held whole, the same reasons;
- the docs folder of another software project: 14 of 42 files held whole.

So the strict rule costs little on notes about a client's project, and holds most technical
setup notes.

### What a narrower rule would have to pass

A narrower rule, holding only the passage instead of the whole page, would keep 67 of the 73
passages of the invented package instead of 60. Run over the 69 leak layouts that the reviews
found and that are now tests (a label and its value split by a blank line, HTML headings,
split numbers, and so on), a passage-only version lets 32 of them through. A narrower rule may
replace the strict one only when it passes every test in `tests/test_live_help_rule.py` and
keeps more than 60 of the 73 passages in `tests/test_live_help_package.py`.

The whole walk took 0.6 s. A personal notes vault was checked by folder names only, without
opening a file: every one of its private folders, and its `.git` folder, was caught by the
built-in names, with no `never` entries in the settings.

Known costs of failing closed:

- A project about a clinic, a bank or tax work will lose many passages. The review page
  will say how many and why.
- A page that explains how to set up a tool, with a line such as `API_KEY=` or a heading
  "API key", is held whole, even when it shows no real key.
- A wrapped sentence whose line ends on "key", "token" or "password", followed by a line of
  up to 80 characters, reads like a label and its value, and holds its page.
- Hashes, and many ids with a piece of 20 or more characters mixing letters and digits, are
  held back as possible keys, with their passage. Whether one is caught depends on how
  varied its characters are. UUIDs and dated names such as `2026-08-04-audit` pass.
- A root folder that is itself a link, or lies below one, is refused; give the real path.
- A file with a second hard link is refused, even if both names are allowed.

## What it does not catch

- **A key split into short pieces** by dashes or underscores, with no known prefix and no
  `name = value` around it. Known key formats are caught by their prefix.
- **Health or money in words the lists do not know**, or in another language than German,
  English or Portuguese. The folder names are the main barrier; the word lists are a second
  one.
- **Another client by a name not in the settings**, for example a project's code name. Add it
  to the client's `names`.
- **Surnames and contact details.** That is a separate step, the de-identifier, which runs on
  every passage before it goes to Claude. Only name removal is optional.
- **Races on Windows.** Windows has no folder handles in Python, so there each step is
  checked by path just before it is opened, and a folder swapped for a junction in that
  moment could still be followed. Above the root, on every system, the check is by path too.
  Both need someone who can already write to the user's own folders at the right moment.
- **Windows itself is not tested yet.** The tests run on Linux, and run the Windows way of
  reading (by path) there too. Junctions, short names, cloud placeholders and file identity on
  a real Windows disk are untested until the laptop test.

## Tests

`tests/test_live_help_rule.py`, on Linux, run both with folder handles and the Windows way
(by path):

- every forbidden kind is held. A spy reads back the real target of every handle the code
  opens and every folder it lists through a handle, so a name that leads somewhere else is
  seen too, and the forbidden ones are never among them. In the Windows way of reading, a
  folder is listed by path, and the spy can only record that path resolved just before the
  listing, so it cannot see a folder swapped in that moment;
- spelling tricks: case, sort numbers, trailing dots, invisible, full-width and Cyrillic
  letters, compound names, Windows device names;
- links into forbidden folders, links above a root, a root that is a link, hard links, a
  pipe, `..`, backslashes on Linux, network paths, alternate data streams;
- nested sources, other clients in names, titles and text, tickets that contradict
  themselves, labels that would give away a held name;
- broken settings, and errors inside a check.

Every check was also broken on purpose once (mutation testing), to see that a test fails.
Some mutations survive. For each, the reason the tests do not notice it:

- the link checks that overlap on Linux: a link fails both the lstat check and the real-path
  check, so removing one changes nothing there. On Windows each catches cases the other may
  not (junctions, short names), which the Linux tests cannot show;
- the checks after opening a file that repeat the ones before it, and the link flag on a file
  whose type was already checked: they exist for a file swapped between the check and the
  opening, a race the tests do not stage;
- checking every folder on the way, and checking each name on its own: in every case tested,
  either one holds what is below a held folder;
- line breaks allowed in "Bearer" values, which the reading with line breaks as spaces also
  covers;
- name normalisations (trailing dots, a leading space, a date before or after) that other
  name rules cover for every name tested;
- Markdown emphasis allowed inside a few patterns ("**Password**:"), which the reading with
  emphasis taken out also catches;
- the no-calls check on a ticket title, and keeping a title on one line: the title is part of
  the text checked, and a sure sign of a secret holds the whole ticket;
- the digit class in a ticket key already known to be ASCII, and a loop exit in the card check
  that only saves time.

These are guards with a purpose of their own; that the tests cannot tell them apart from
their neighbours is a limit of the tests, not proof that they are redundant.
