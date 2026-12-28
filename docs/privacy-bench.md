# Privacy bench for call summaries

## Fresh everyday calls, 27 December 2026

**The filter still missed 103 of 334 surnames and contact details** in 220 fresh,
invented everyday calls that nobody working on the filter had read. On the same calls,
`main` missed 124. Misses fell from 33 to 19 for addresses, 26 to 20 for phone numbers
and 6 to 5 for email. Surnames stayed at 43 of 139, links at 9 and spelled names at 7.
No protected detail did worse in this comparison.

The filter also replaced more text that should stay. It removed 70 of 131 first names
(up from 56) and 38 of 3,805 ordinary words (up from 25). The next step is a stronger
name model. These results cannot predict the risk on a real call.

The older open set had 24 misses out of 445. The old held-out result of 18 out of 196
comes from an earlier version. That set was not measured again on the final code.

| Details still visible in part or whole | Main | Final | Total |
|---|---:|---:|---:|
| Addresses | 33 | 19 | 52 |
| Phone numbers | 26 | 20 | 61 |
| Email | 6 | 5 | 42 |
| Surnames | 43 | 43 | 139 |
| Links | 9 | 9 | 28 |
| Spelled names | 7 | 7 | 12 |
| All | 124 | 103 | 334 |

Across all 4,153 items meant to stay, mistaken removals rose from 95 to 124.
This includes six times of day out of 25, up from four. No fresh call was refused.

## Earlier baseline

Baseline for OPS-103, 2026-12-23, commit `06e74d8`. All 596 conversations are
invented. The rates describe these deliberately difficult cases. They cannot
predict how often a real call will leak information.

The filter left part or all of **58 of 196 protected details (29.6%)** in the
unseen calls. It removed part or all of **14 of 136 named controls (10.3%)**.
The open rates were **116 of 445 (26.1%)** and **64 of 345 (18.6%)**.
These cases and counting rules differ from the earlier spot checks in
[summaries](summaries.md), so the difference does not establish a regression.

On the open set, start with phone numbers that mix words and digits, postal
addresses with uncommon street endings, and surnames split into ordinary words
by speech recognition. Check for damage to nicknames, company names and years
near phone cues at the same time.

## Reproduce the measurement

From the repository root, use the project's Python environment with the existing
`summaries` extra and pinned name model already cached.

```sh
python -m tests.privacy_bench.run
```

Use only this open run while changing the filter. Inspect the cases in
`tests/privacy_bench/open_calls.py`. Keep both held-out generators out of
searches, review prompts and debugging. Freeze the fix before running the
following command for the final comparison.

```sh
python -m tests.privacy_bench.run --unseen
```

The second command prints aggregate counts and rates only. The split is a
working agreement. Anyone with source access can read both generators.
Keep the scripts and vocabulary fixed for a before-and-after comparison.
If unseen examples inform a fix, retire that split and make a fresh one.

The bench adds no dependencies. It calls the same `deidentify` and
`LocalNameFinder` used for [summaries](summaries.md), one conversation at a time,
with offline model loading and the production checksum and self-test. A missing
model or failed run stops the measurement. There is no substitute name finder
in the baseline. No audio, saved transcripts, summary service or API is used.

## What counts

The open set has 120 calls in each language and 60 mixed calls. The unseen set
has 48 in each language and 32 mixed calls. Each uses separate scripts and
vocabulary with shared formatting rules. Mixed calls count once in their own
column. Across both sets 102 calls contain only text that should stay.

- Each `Call` has the plain text and a list of typed, half-open character spans
  in `spans`. Slice `text[start:end]` to get the annotated occurrence.
  Repetitions count separately. A broken or misheard surname is labelled as
  spoken. A surname dictated letter by letter counts under spelling.
- A leak means at least one original word or number group of a protected span
  survives. The entire span counts once, even for a fragment. A wrongful
  removal means any word of a keep span disappears. Following the project's
  first-name policy, I treat informal first names (nicknames) as keep spans.
- Named controls count each marked item such as a company, date or first name
  once. The total also includes every ordinary word outside the marked items.
  Those easy words dilute the removal rate, so use the named controls row to
  compare how much useful context a fix loses.
- The scorer strips generated placeholders and aligns case-insensitive word
  tokens in order by longest common subsequence. It ignores punctuation and
  spacing. Identical words can have ambiguous alignments. A surviving fragment
  can be harmless, and part of a word alone can go uncounted. This measures
  text retention, not whether someone could identify a caller.
- Each cell gives errors / occurrences and the error percentage. A dash means
  there were no examples. The open list ranks complete leaks first, then
  contact details, fraction left and word count. It takes the worst leak per
  script before repeating variants, breaking ties in generation order. Bold
  marks the target in the input and ↵ separates speech segments.

## Open (420 conversations)

### Leaks

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| address | 2/10 (20.0%) | 4/10 (40.0%) | 3/10 (30.0%) | 1/5 (20.0%) | 10/35 (28.6%) |
| email | 5/25 (20.0%) | 4/15 (26.7%) | 5/25 (20.0%) | 5/15 (33.3%) | 19/80 (23.8%) |
| link | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| phone | 10/20 (50.0%) | 10/30 (33.3%) | 10/20 (50.0%) | 5/10 (50.0%) | 35/80 (43.8%) |
| spelling | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| surname | 8/65 (12.3%) | 19/65 (29.2%) | 18/65 (27.7%) | 7/15 (46.7%) | 52/210 (24.8%) |
| Total | 25/130 (19.2%) | 37/130 (28.5%) | 36/130 (27.7%) | 18/55 (32.7%) | 116/445 (26.1%) |

### Wrongly removed

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| amount | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | — | 0/15 (0.0%) |
| company | 5/10 (50.0%) | 1/10 (10.0%) | 7/10 (70.0%) | 2/10 (20.0%) | 15/40 (37.5%) |
| compound | 0/5 (0.0%) | — | — | 0/5 (0.0%) | 0/10 (0.0%) |
| date | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| first | 0/30 (0.0%) | 13/30 (43.3%) | 0/30 (0.0%) | 1/10 (10.0%) | 14/100 (14.0%) |
| nickname | 2/5 (40.0%) | 7/10 (70.0%) | 6/10 (60.0%) | 3/5 (60.0%) | 18/30 (60.0%) |
| ordinary | 4/875 (0.5%) | 2/855 (0.2%) | 10/835 (1.2%) | 1/410 (0.2%) | 17/2975 (0.6%) |
| place | 0/20 (0.0%) | 1/20 (5.0%) | 1/20 (5.0%) | 0/5 (0.0%) | 2/65 (3.1%) |
| role | 0/15 (0.0%) | 0/15 (0.0%) | 0/15 (0.0%) | 0/5 (0.0%) | 0/50 (0.0%) |
| year | 5/5 (100.0%) | 5/5 (100.0%) | 5/5 (100.0%) | — | 15/15 (100.0%) |
| Named controls | 12/100 (12.0%) | 27/100 (27.0%) | 19/100 (19.0%) | 6/45 (13.3%) | 64/345 (18.6%) |
| Total | 16/975 (1.6%) | 29/955 (3.0%) | 29/935 (3.1%) | 7/455 (1.5%) | 81/3320 (2.4%) |

### Worst open leaks (20)

| Open ID | Detail | Words left | Input | Filter output |
|---|---|---:|---|---|
| de-11-2 | phone | 9/9 | ich hab keinen stift. ↵ merk dir einfach **null null null 44 fünf zwei null fünf eins**, ja? | ich hab keinen stift. ↵ merk dir einfach null null null 44 fünf zwei null fünf eins, ja? |
| de-24-1 | phone | 9/9 | dein name war sei fährt? ↵ fast, seifert. hier ist meine nummer, **null null null 44 fünf zwei eins eins fünf**. | dein name war sei fährt? ↵ fast, seifert. hier ist meine nummer, null null null 44 fünf zwei eins eins fünf. |
| en-11-2 | phone | 9/9 | say the digits slowly. ↵ okay, **oh oh oh 44 five two one seven one**. | say the digits slowly. ↵ okay, oh oh oh 44 five two one seven one. |
| en-24-1 | phone | 9/9 | i heard night. ↵ close, it's knight. try my mobile, **oh oh oh 44 five two two three five**. | i heard night. ↵ close, it's knight. try my mobile, oh oh oh 44 five two two three five. |
| pt-11-2 | phone | 9/9 | diz outra vez, devagar. ↵ o meu contacto é **zero zero zero 44 cinco dois dois nove um**. | diz outra vez, devagar. ↵ o meu contacto é zero zero zero 44 cinco dois dois nove um. |
| pt-24-1 | phone | 9/9 | ouvi da unha. ↵ quase, é da cunha. liga para **zero zero zero 44 cinco dois três cinco cinco**. | ouvi da unha. ↵ quase, é da cunha. liga para zero zero zero 44 cinco dois três cinco cinco. |
| mixed-06-3 | phone | 9/9 | tens o contacto? ↵ ja, **zero zero zero 44 cinco dois três oito sete**, am besten abends. | tens o contacto? ↵ ja, zero zero zero 44 cinco dois três oito sete, am besten abends. |
| pt-16-3 | address | 4/4 | Onde moras? ↵ Moro na **Alameda da Névoa 71**, em Faro. | Onde moras? ↵ Moro na Alameda da Névoa 71, em Faro. |
| pt-17-3 | address | 4/4 | O que escrevo no envelope? ↵ Beatriz Correia, **Alameda da Névoa 71**. | O que escrevo no envelope? ↵ Beatriz, Alameda da Névoa 71. |
| de-17-2 | address | 3/3 | Was steht auf dem Paket? ↵ Malte Winkelmann, **Am Nebelhain 39**. | Was steht auf dem Paket? ↵ Malte, Am Nebelhain 39. |
| en-16-2 | address | 3/3 | Where do you live? ↵ At **15 Amber Mews** in York. | Where do you live? ↵ At 15 Amber Mews in York. |
| mixed-02-2 | address | 3/3 | Where shall I send it? ↵ Para **Am Nebelhain 39**, por favor. | Where shall I send it? ↵ Para Am Nebelhain 39, por favor. |
| de-03-1 | surname | 2/2 | Wie hieß die Person? ↵ Äh, Nora **Sei fährt**, glaube ich. | Wie hieß die Person? ↵ Äh, Nora Sei fährt, glaube ich. |
| en-03-4 | surname | 2/2 | Who was on the line? ↵ Sounded like Callum **Oh kneel**. | Who was on the line? ↵ Sounded like [Person 1] Oh kneel. |
| pt-03-1 | surname | 2/2 | Quem deixou o recado? ↵ Percebi Inês **da unha**, acho eu. | Quem deixou o recado? ↵ Percebi Inês da unha, acho eu. |
| mixed-03-1 | surname | 2/2 | É para quem? ↵ Für Nora **Sei fährt**, aus dem Team Einkauf. | É para quem? ↵ Für Nora Sei fährt, aus dem Team Einkauf. |
| de-07-3 | surname | 1/1 | Was sagen die **Bärwalds**? ↵ Die ganze Familie fährt nach Bremen. | Was sagen die Bärwalds? ↵ Die ganze Familie fährt nach Bremen. |
| en-04-3 | surname | 1/1 | Which entry should I check? ↵ Last name first, **Fairfax**, Claire. | Which entry should I check? ↵ Last name first, Fairfax, [Person 1]. |
| en-07-1 | surname | 1/1 | Have you heard from the **Knights**? ↵ They moved to Bath. | Have you heard from the Knights? ↵ They moved to Bath. |
| en-18-1 | surname | 1/1 | Was it Harper Bell Ltd? ↵ Yes, **Knight** signed the receipt. | Was it Harper Bell Ltd? ↵ Yes, Knight signed the receipt. |

## Unseen (176 conversations)

### Leaks

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| address | 1/4 (25.0%) | 2/4 (50.0%) | 1/4 (25.0%) | 2/4 (50.0%) | 6/16 (37.5%) |
| email | 3/12 (25.0%) | 4/12 (33.3%) | 4/12 (33.3%) | 3/12 (25.0%) | 14/48 (29.2%) |
| link | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| phone | 4/12 (33.3%) | 4/12 (33.3%) | 4/12 (33.3%) | 4/8 (50.0%) | 16/44 (36.4%) |
| spelling | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| surname | 6/16 (37.5%) | 3/16 (18.8%) | 9/16 (56.2%) | 4/8 (50.0%) | 22/56 (39.3%) |
| Total | 14/52 (26.9%) | 13/52 (25.0%) | 18/52 (34.6%) | 13/40 (32.5%) | 58/196 (29.6%) |

### Wrongly removed

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| amount | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | — | 0/12 (0.0%) |
| company | 1/8 (12.5%) | 2/8 (25.0%) | 0/8 (0.0%) | 2/4 (50.0%) | 5/28 (17.9%) |
| compound | 0/4 (0.0%) | — | — | 0/4 (0.0%) | 0/8 (0.0%) |
| date | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | — | 0/12 (0.0%) |
| first | 0/8 (0.0%) | 0/12 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/28 (0.0%) |
| nickname | 2/4 (50.0%) | 3/4 (75.0%) | 0/4 (0.0%) | 3/4 (75.0%) | 8/16 (50.0%) |
| ordinary | 0/352 (0.0%) | 1/392 (0.3%) | 2/360 (0.6%) | 5/260 (1.9%) | 8/1364 (0.6%) |
| place | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| role | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 1/4 (25.0%) | 1/16 (6.2%) |
| Named controls | 3/40 (7.5%) | 5/40 (12.5%) | 0/32 (0.0%) | 6/24 (25.0%) | 14/136 (10.3%) |
| Total | 3/392 (0.8%) | 6/432 (1.4%) | 2/392 (0.5%) | 11/284 (3.9%) | 22/1500 (1.5%) |

## Earlier results after the 26 December fixes

Measured 2026-12-26 on branch `fix/privacy-bench`, after five more review rounds that compared
it with `main` (Codex, `gpt-6.3-astra`, high effort). The unseen set was run four times in all:
twice on 23 December, and on 26 December once before these rounds and once on the version measured that day, before the final fixes.
Only totals were seen; no run led to a change aimed at it.

| | Before | After |
|---|---:|---:|
| Unseen, details left in part or whole | 58/196 (29.6%) | 18/196 (9.2%) |
| Unseen, named controls removed | 14/136 (10.3%) | 14/136 (10.3%) |
| Unseen, ordinary words removed | 8/1364 (0.6%) | 17/1364 (1.2%) |
| Open, details left | 116/445 (26.1%) | 24/445 (5.4%) |
| Open, named controls removed | 64/345 (18.6%) | 54/345 (15.7%) |

On those two sets, the 26 December version caught every detail that `main` caught.
The [known limitations](#known-limitations-after-the-sixth-review) include other examples.

The goal, under 5% on the unseen set, is **not reached**. Phone numbers and email addresses
are all caught there and addresses all but one; what remains is surnames, 17 of 56, mostly
ones that stand alone with nothing in the sentence that marks them as a name ("Yes, Knight
signed", "Ist das Reichl?"). Rules cannot tell those from ordinary words, and the name model
misses them. The next step is a stronger name model, measured on a fresh unseen split.

The open set is better than the unseen one partly because its first names and sentence
patterns were in view while the rules were written.

What changed:

- Every rule only adds to what the others take. Places are marked in one text, and those that
  overlap become one detail, so one rule can't cut a piece out of another's.
- Names are looked for before and after the contact details are taken out.
- Phone numbers that mix spoken digits and digit groups ("null null null 444-1050"), and
  digits left beside a phone number. "The year 2028" stays, "my number is 2028" does not.
- Email addresses spelled letter by letter ("c e c e at example dot org").
- More street types in all three languages, house numbers as words ("Rua da Lua vinte"),
  and "Am Nebelhain 39".
- About 520 rarer first names. They count only in front of a surname ("Claire Ashdown");
  alone they are replaced as before, because they can be the surname.
- Surnames are also found after "last name", "Nachname", "apelido", "my name is", "aos
  cuidados de" and the like, in a correction ("Close, it's Knight.") and in the misheard
  line before it, and after a first name with "da" ("Inês da Cunha").

Tried and taken out again in review, because each let a real detail through or changed the
meaning: keeping company names whole, keeping nicknames, keeping rarer first names that stand
alone, a split-surname rule ("Anna Hilfe holen."), "das", "den" and "do" as the start of a
surname ("Anna das Geld geschickt", "Ana do Porto"), and family plurals ("die Details").

### Known limitations after the sixth review

The fifth and sixth review cases in `tests/test_deidentify.py` cover the two-address
example, year-shaped extensions, English requests, pronouns, callback times without
“Uhr”, and a phone followed by a price. Those examples now pass. The lowercase
department and location examples also restore correctly. These checks use stand-ins
for name detection.

An offline check with the installed name model confirmed that the second street
example now hides the surname. Several other invented cases still fail.

- A surname beside a street and a spelled email can survive. For example, “Ligue para
  Correia na Alameda das Flores 12. m a y e r at example dot org.” still exposes Correia.
  “Family Pedro, surname first” can expose Family.
- “Thomas Müller Siemens AG”, a lowercase street before a capitalized reply, and
  a spelled surname before a capitalized reply can pass through unchanged.
  An extension joined with `x` can leave the preceding phone number visible.
- In “O meu nome é Ana da Contabilidade. A Contabilidade vai ligar.” the model can
  turn the department into Ana. Restoration does not undo that change. Literal
  placeholder text can also be restored to the wrong value.
- Seven review rounds also found details that `main` and this version let through, while a
  version in between caught them. That version changed the meaning of too many ordinary
  sentences. Phone numbers: “Liga para 912 345 um 23.” and “Du erreichst mich unter null acht
  neun 55 12 am frühen Abend.” Surnames: “Der Nachname ist weiß.”, “The last name is baker.”,
  “Please address it care of Banks.” and “o meu nome é ana de moura.”
- A synthetic input with 1,000 different mixed spoken and written numbers still
  triggers a refusal with an empty name finder. The summary is held.

### Open (420 conversations)

#### Leaks

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| address | 0/10 (0.0%) | 0/10 (0.0%) | 0/10 (0.0%) | 0/5 (0.0%) | 0/35 (0.0%) |
| email | 0/25 (0.0%) | 0/15 (0.0%) | 0/25 (0.0%) | 0/15 (0.0%) | 0/80 (0.0%) |
| link | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| phone | 0/20 (0.0%) | 0/30 (0.0%) | 0/20 (0.0%) | 0/10 (0.0%) | 0/80 (0.0%) |
| spelling | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| surname | 3/65 (4.6%) | 10/65 (15.4%) | 5/65 (7.7%) | 6/15 (40.0%) | 24/210 (11.4%) |
| Total | 3/130 (2.3%) | 10/130 (7.7%) | 5/130 (3.8%) | 6/55 (10.9%) | 24/445 (5.4%) |

#### Wrongly removed

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| amount | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | — | 0/15 (0.0%) |
| company | 5/10 (50.0%) | 1/10 (10.0%) | 7/10 (70.0%) | 2/10 (20.0%) | 15/40 (37.5%) |
| compound | 0/5 (0.0%) | — | — | 0/5 (0.0%) | 0/10 (0.0%) |
| date | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/5 (0.0%) | 0/20 (0.0%) |
| first | 0/30 (0.0%) | 13/30 (43.3%) | 0/30 (0.0%) | 1/10 (10.0%) | 14/100 (14.0%) |
| nickname | 2/5 (40.0%) | 7/10 (70.0%) | 6/10 (60.0%) | 3/5 (60.0%) | 18/30 (60.0%) |
| ordinary | 2/875 (0.2%) | 2/855 (0.2%) | 11/835 (1.3%) | 4/410 (1.0%) | 19/2975 (0.6%) |
| place | 0/20 (0.0%) | 1/20 (5.0%) | 1/20 (5.0%) | 0/5 (0.0%) | 2/65 (3.1%) |
| role | 0/15 (0.0%) | 0/15 (0.0%) | 0/15 (0.0%) | 0/5 (0.0%) | 0/50 (0.0%) |
| year | 0/5 (0.0%) | 5/5 (100.0%) | 0/5 (0.0%) | — | 5/15 (33.3%) |
| Named controls | 7/100 (7.0%) | 27/100 (27.0%) | 14/100 (14.0%) | 6/45 (13.3%) | 54/345 (15.7%) |
| Total | 9/975 (0.9%) | 29/955 (3.0%) | 25/935 (2.7%) | 10/455 (2.2%) | 73/3320 (2.2%) |

### Unseen (176 conversations)

#### Leaks

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| address | 1/4 (25.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 1/16 (6.2%) |
| email | 0/12 (0.0%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/48 (0.0%) |
| link | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| phone | 0/12 (0.0%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/8 (0.0%) | 0/44 (0.0%) |
| spelling | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| surname | 5/16 (31.2%) | 3/16 (18.8%) | 9/16 (56.2%) | 0/8 (0.0%) | 17/56 (30.4%) |
| Total | 6/52 (11.5%) | 3/52 (5.8%) | 9/52 (17.3%) | 0/40 (0.0%) | 18/196 (9.2%) |

#### Wrongly removed

| Type | German | English | Portuguese | Mixed | All |
|---|---:|---:|---:|---:|---:|
| amount | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | — | 0/12 (0.0%) |
| company | 1/8 (12.5%) | 2/8 (25.0%) | 0/8 (0.0%) | 2/4 (50.0%) | 5/28 (17.9%) |
| compound | 0/4 (0.0%) | — | — | 0/4 (0.0%) | 0/8 (0.0%) |
| date | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | — | 0/12 (0.0%) |
| first | 0/8 (0.0%) | 0/12 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/28 (0.0%) |
| nickname | 2/4 (50.0%) | 3/4 (75.0%) | 0/4 (0.0%) | 3/4 (75.0%) | 8/16 (50.0%) |
| ordinary | 8/352 (2.3%) | 1/392 (0.3%) | 2/360 (0.6%) | 6/260 (2.3%) | 17/1364 (1.2%) |
| place | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 0/16 (0.0%) |
| role | 0/4 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) | 1/4 (25.0%) | 1/16 (6.2%) |
| Named controls | 3/40 (7.5%) | 5/40 (12.5%) | 0/32 (0.0%) | 6/24 (25.0%) | 14/136 (10.3%) |
| Total | 11/392 (2.8%) | 6/432 (1.4%) | 2/392 (0.5%) | 12/284 (4.2%) | 31/1500 (2.1%) |
