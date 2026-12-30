# The package for a call

Before a call you pick who it is with and which of your sources to bring. The page reads
them through the never-list (see `live-help-rule.md`), shows you everything it found with its
size and date, and lets you untick what should stay out. After Start you can search the
package during the call. Packing, Search everything and `lca package` may request tickets
and comments from Plane with your key, workspace and project IDs. Cloud storage may
fetch files. These requests contain no call text. [Ask](live-help-cards.md) can send
filtered passages and titles to Claude with permission.

The package and its search index live in the page server's
memory only, so there is no folder to delete afterwards. A package ends when you press "End
and forget the package", when a recording is saved, when you make a new one, when the page
server stops, or 12 hours after it was made.

## Turning it on

Under **Settings** on the page, or in `config.toml` on the laptop, which also has the other choices.
Open **Live help → Clients and sources** on this computer to set up
[the list](live-help-rule.md). On Windows you can choose a folder or several files in a window.
On any system you can type the full path in Settings. The page shows the ID each client goes by when you
pack. Sort each source before using it. Removing a client leaves their sources hidden
and stops checking for their names in other pages.

Save the list and check the results under **Check live help**. The next package reads the
file again. Restart if Settings says the program still uses older settings. The switch
only offers live help:
every call still starts with it off and asks for a yes.

```toml
[live_help]
enabled = true
# rule_file = "C:/Users/you/AppData/Local/local-call-assistant/live-help.toml"   # the default
# For tickets from Plane (read only), both of these, and the key in an environment variable:
# plane_origin = "https://api.plane.so"
# plane_workspace = "my-workspace"
# plane_key_env = "PLANE_API_KEY"      # the default name
# plane_comments = true                # one request more per ticket
# plane_projects = { NOR = "0b8f2f5e-5f3a-4b7b-9f43-2a3c4d5e6f70" }   # each project's Plane id
```

The rule file lists the clients and the sources (its format is in `live-help-rule.md`). A
tracker source names a Plane project by its key, such as `SSG`, and `plane_projects` gives that
project's Plane id. The workspace's list of projects is therefore never read: it would hold the
names of the private to-dos and of other clients' projects. The project is fetched by its id and
must carry the key from the settings, and every ticket must name that project as its own, or the
source stops. The Plane key is read from the environment when a package is made. It is sent only to `plane_origin`, as the `X-API-Key`
header; redirects are refused, so it cannot be carried to another host, and no error or log
names it.

The package works only on the computer itself. From the phone or any other device the page
answers 403, like the recorder.

## On the page

1. **Who is the call with?** Your own call, or one of the clients in the rule file. Only the
   client ids are listed, and only before a package exists: once one is made, no other
   client's name is on the screen. The list of recordings is hidden too while a package is
   open, because recording names can name other clients.
2. **Sources:** yours and that client's. Another client's sources are not listed at all, and
   sources without a client label are only counted. A source whose own name mentions another
   client or something on the never-list is shown as "source 3".
3. **Pack.** Folders are walked through the reader; tickets are fetched from Plane. The
   private to-dos (ME) and every project on the never-list are refused before any request.
   A ticket's stored HTML is checked as well as the text made from it, because the conversion
   can join or drop words the checks look for (an image's alt text, a password split across two
   pieces of markup). Ending the package stops packing at once: no file more is read and no
   request more is made.
4. **Review:** every page and ticket with its title, where it is, its date and its number of
   passages. What was held back is shown only as a count per reason ("1 health, 2 looked like
   a password or key"), never by name. Untick what should stay out.
5. **Start.** Only the ticked pages become searchable.
6. **Search the package:** type words. The best five passages appear with their source, place,
   date and passage number. "Hide results" empties the words and the list at once, for example
   before you share your screen.

Each package has a number, and every action from the page names it. A tab that still shows an
older package can therefore never choose, start, search or end a newer one, and when the
package changes, words and results of the old one are cleared. Start carries the final ticks,
so an untick just before Start always counts.

## Adding context by hand

Select **My own call** or a client. Tick any saved sources to include, then use
**Choose folder** or **Choose files**. During recording, open **Package and search**.
Without a package the same steps work during a call. With a running package use
**Add folder** or **Add files**. Windows opens in Documents, even if you last
chose another client's folder. Elsewhere enter full paths, one per line.
Reading a cloud-only file downloads it. A folder includes its subfolders.

**For this call only** is the default. The selection stays in memory and ends
with the package. **Keep for this client** (or **Keep for my calls**) adds sources
to the saved list when you press Start or Use. The choice follows the call's
client, including the choices for names and sending. A search-only choice stays
on this computer. Ask still needs everyone's permission.

Reading runs separately from recording. Cancel stops before the next file.
Review shows usable pages, counts by reason for anything held back, and any
limit reached. Untick pages to leave them out of the package. **Start** makes
the first package searchable. **Use** adds the reviewed pages in one step.
Until then the running package stays as it was.

**Remove from call** also keeps those pages out of Search everything, even
through another folder. To bring them back, choose the same file or folder again
and review it. **Use** clears search results and keeps earlier cards available
for follow-ups. **Remove from call** clears results, cards and follow-ups.
Neither changes the original 12-hour end time. A kept choice
is still on the list for future calls. Use **Remove source** in Settings to
take it off the saved list. The files stay where they are.

There is no drag and drop because the browser gives the contents without the
location needed to check the folders.

## Word, Excel and PDF

Choose a `.docx`, `.xlsx` or `.pdf` file just like a text file. You can also
choose a folder that contains them. Each document counts as one file.
Review counts PDF pages that could not be read, including pages without
text. You can use the other pages. A scan can supply its own text layer.
The reader does no image recognition.

Excel rows stay with their sheet's first visible row. Dates use year-month-day
order. You get the result last saved with a formula, which can be out of date.
The reader never runs the formula. Cells without a saved result appear
empty. Review shows how many there were.

Old `.doc` and `.xls` files, slides, password-protected files and scans with
no text stay out. A document can also be held because of a comment or another
[part checked only for privacy](live-help-rule.md#document-checks).

Windows setup includes the PDF reader. For a Python installation, include
the `documents` extra, for example `python -m pip install ".[documents]"`
from the project folder. Without it, only PDF support is missing.

## Search everything

Once the package is started, "Also read everything of mine and this client's" reads every
source that is your own or this call's client's, through the same rule, without picking or
ticks: the never-list, the private to-dos and every other client stay out exactly as for a
package. When it is ready, the search box can search "the package" or "everything". Results
stay on your screen until you tick passages and press Ask with live help enabled.

It ends with the package. The plan had this index kept on the laptop between calls; it is in
memory only instead, read again for each call (the technical wiki above took 8 s), so there is no copy of your
pages on disk to delete.

In the rule, "everything" differs from a package only in that a source need not be picked.
Since every eligible source is picked here, the two modes read the same, and a fault that
swaps one mode for the other is not caught by any test: that is expected, not a gap.

## The same from the command line

```
lca package --client nordlicht --source pkg --source plane --search "Wann kommen die Fotos?"
```

prints what the package holds, what was held back by reason, and the hits, with how long
packing, indexing and each search took. `--json` gives the same as data.

## Search

SQLite full-text search (FTS5) in memory. Words are folded to lower case, filler words in
German and English are dropped, and each word is quoted, so nothing typed can act as a search
operator. Words longer than four letters also match other endings ("Fotos" finds "Foto",
"Bildern" finds "Bilder"). A ticket number such as `NOR-5` is one term. Titles count three
times as much as the text.

Keyword search does not find a German question in English pages (0 hits for "Prüfung
Freigabe" on the technical wiki). That is what meaning search is for: pull request 3, which waits for its
decision (the half-gigabyte model).

## Measured, 25 December 2026, home server

| What | Result |
|---|---|
| The invented Nordlicht package (13 pages, 8 tickets) | 19 pages and tickets kept, 60 of 73 passages, the 4 pages that must stay out held back, as in `test_live_help_package.py` |
| A real technical wiki of the owner's, read through the rule | 34 pages, 652 passages kept; 24 files held whole (17 looked like a key, 5 not text, 1 health, 1 raw notes) and 2 passages; packing **8.1 s**, index **0.02 s** |
| A search on that wiki | **1 to 3.5 ms** |

Packing is slow because every passage goes through every check of the rule; it happens
before the call. Plane was not measured: the code was written against Plane's own source
code (read on 25 December) and tested with invented answers, not against a real workspace.
Plane may limit how many requests a key makes per minute (not checked); the fetcher waits once
when Plane says "too many requests". A project with many tickets and comments can take
minutes to pack.

## Tests

`tests/test_live_help_desk.py`: packing through the rule and what the review shows (held
pages never by name or word), titles and dates, never-listed folders inside a source, files
in two sources, tickets held by the rule, limits, only ticked pages searchable, search words
that can never be operators, Plane (pages, comments, labels, dates; the to-dos and other
clients never requested; odd answers; the key only to the API and never in an error; no
redirects), the desk (pick to search to end, other clients refused, a package ended or
replaced while packing, the 12-hour end, broken settings, the end with the recording), the
settings, the command and the whole way through the page. `tests/test_page.py` checks that
the live help routes answer only on the computer itself.

42 hand-made faults were put into the code one at a time, each a guard removed or weakened
(the never-list before a tracker is asked, the project check of each ticket, labels, the raw
HTML check, ending and generations, the 12-hour timer, the local-only routes and more). The
tests catch all 42, and the run names the test that catches each one. For Search everything
and the second round, 20 more: 18 caught; the two left are a fault that swaps the reading mode
(both read the same there, see above) and one that removes only the closing of an orphaned
index.

## Review

One review by Codex (gpt-6.3-astra, high) of the finished state on 25 December found 8 high, 5
medium and 3 low problems, all fixed with tests: Plane's HTML conversion could hide what the
checks look for; tickets were not checked against their project; labels in an odd form were
dropped; results of an older package could stay on screen; the recordings list could name other
clients; an untick just before Start could be overtaken; ending a package did not stop its
reading; source names were not checked; the workspace's list of projects was read; actions were
not tied to the package shown; the 12-hour end needed a page to ask; broken settings could stop
a recording's processing; ticket keys with digits were split; the note about the quotes above
was wrong; the test settings broke on Windows paths; and the laptop script did not ask for the
graphics card's libraries.

A second round (the same model) on the fixes and on Search everything found 8 of the 16 fixed
and 8 only partly, plus new problems. All are fixed with tests, not reviewed a third time:

- The 12-hour timer held the whole package after End. It now holds only the package's number
  and is cancelled when the package ends.
- Search everything re-read the settings, so a change during the call could weaken the rule. It
  now uses the rule the package was made with.
- A tab in the background could show old results when it came back. Hiding the tab now
  empties the panel, and nothing of the package shows again until the state has been asked
  for. Only the newest state answer counts.
- Recording names could show for a moment while the page loaded, and in the upload form. Both
  stay hidden until the page knows whether a package is open.
- A late answer could undo an untick. The ticks now live in the page and go with Start, which
  must name them.
- Ending a package could still let one file or one Plane retry through. The folder walk and
  every Plane attempt, retries and their waits included, now check first.
- A source called "blue-river-archive" passed for a client named "Blue River", and a tracker
  key could be a client's name. Both are now checked as file names are.
- A ticket's title or label in an odd form was dropped silently. It now stops the source.
- A stale picker could replace a newer package. Pack now names the state the page saw.
- Switching between "the package" and "everything" left the other's results on screen.
- Everything could still be indexed after End.
- An empty search of everything said "Nothing in the package".

## Not done here

- Cards from Claude, and live help as its own consent question: they wait for decisions 3 and
  4.
- Meaning search across German and English: decision 2.
- See [cards and web search](live-help-cards.md) for what leaves the computer.
