"""Checks on the text itself, for what a folder name cannot tell.

A project note can still hold a key, a sick note or a bank account, and an allowed page can
name another client. Such a passage is held back whole; the review page names the file and
the reason, never the text.

These are word lists and patterns, so they hold back too much rather than too little: a
project about a clinic will lose passages, and the review page shows how many.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from html.parser import HTMLParser

from local_call_assistant.live_help.rule import (CallScope, Held, Rule, clean, fold,
                                                 mentions_other_client)

NO_CALLS_TAGS = ("no-calls", "no_calls", "nocalls")

_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_PREFIXES = re.compile(
    r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{10,}"
    r"|rk_live_[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|glpat-[A-Za-z0-9_-]{16,}|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|ya29\.[0-9A-Za-z_-]{20,}"
    r"|plane_api_[A-Za-z0-9]{10,}|lin_api_[A-Za-z0-9]{10,}|shpat_[A-Za-z0-9]{10,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*)")
# "API_KEY=...", "password: ...", "Passwort = ...": a name, then ":" or "=". The name is
# matched whole and then looked into, which keeps the search linear on long runs.
_ASSIGNED = re.compile(r"(?<![\w.-])([\w.-]+)[\"'*`]*\s*[:=]")
# Exempt only this occurrence of "key" in SEO notes. Keep searching the same name
# for another one ("KeywordKey") or a different secret word ("keyword_token").
_SECRET_NAME = re.compile(r"(?i)key(?!word)|token|secret|passw(?:or)?d|passwort|kennwort|senha|pwd"
                          r"|credential|passphrase|passcode")
# A line that is only a secret word, as a label or heading is ("## Password", "API key is",
# "Authorization:"): the value comes next. The parts cannot overlap, so this stays linear.
# A line that ends on a secret word, as a label or heading does ("## Password", "WiFi
# password", "The API key is", "Authorization:"): the value comes next. The tail after the
# word is bounded, so a long line cannot make the search slow.
_LABEL_LINE = re.compile(
    r"(?im)(?<![^\W_])(?:passw(?:or)?ds?|passw[oö]rter|passwort|kennw[oö]rter|kennwort|senhas?"
    r"|pwd|pin|passcodes?|passphrases?|api[ _-]?keys?|access[ _-]?keys?|keys?|tokens?|secrets?"
    r"|authorization|credentials?|zugangsdaten|logins?)"
    r"(?:[^\w\n]|_){0,20}(?:(?:is|ist|lautet|é|sind|são)(?:[^\w\n]|_){0,20})?$")
# "API key is ...", "the token is ...": a secret word, then "is" and anything.
_SECRET_SAID = re.compile(r"(?i)(?<![^\W_])(?:api[ _-]?key|access[ _-]?key|token|secret)s?"
                          r"[\"'*_`]*\s+(?:is|ist|lautet|é)\s+\S")
# A password word followed by "is", ":" or "=" is enough, however short the value.
_PASSWORD_SAID = re.compile(
    r"(?i)(?<![^\W_])(?:passw(?:or)?d|passwort|kennwort|senha|pwd|pin|passcode|passphrase)s?(?![^\W_])"
    r"[\"'*_`]*\s*(?:[:=]|\bis\b|\bist\b|\blautet\b|\bé\b)")
# "Authorization: ..." always; "Basic xyz" or "Bearer xyz" when xyz looks encoded, not a word.
_AUTH_HEADER = re.compile(r"(?i:\b(?:proxy-)?authorization)\s*:")
_AUTH_SCHEME = re.compile(r"\b(?i:basic|bearer)\s+([\w+/.~=-]{8,})")
_URL_LOGIN = re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]*:[^\s/@]*@")
# "/" is left out so that links stay usable; a key cut by one still leaves a long piece.
# Hashes are held back too: they look exactly like hex keys.
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+_=-]{20,}")
# Dashes and underscores split a token into pieces, so that dated names such as
# "2026-08-04-extraction-audit" and ids such as UUIDs stay; a random piece of 20 is kept out.
MIN_RANDOM_PIECE = 20
MIN_TOKEN_ENTROPY = 3.5  # bits per character; long words with a digit stay below

_HEALTH = re.compile(
    r"(?<!\w)(?:krank\w*|\w*krankheit\w*|arzt\w*|ärzt\w*|diagnostiziert"
    r"|diagnosed with|was diagnosed|therap\w*|medikament\w*|klinik\w*|krankenhaus\w*"
    r"|attest(?:e|s)?|reha|psycholog(?:e|in|ist|ists)|psychiat\w*|depressi\w*|schwanger\w*"
    r"|sick\w*|illness\w*|medication\w*|medicine\w*|hospital(?:s|ised|ized|isiert\w*)?"
    r"|clinic\w*|doctor's|(?:my|his|her|the) doctor|prescription\w*"
    r"|surgery|surgeries|disease\w*|injur\w*|pregnan\w*|doente\w*|doença\w*|médic\w*"
    r"|clínica\w*|diagnóstic\w*|baixa médica|gravidez|grávida|medical\w*|medizinisch\w*"
    r"|gesundheit\w*|diabet\w*|asthma\w*|cancer\w*|krebs\w*|tumou?r\w*|allerg\w*"
    r"|migräne\w*|migraine\w*|covid\w*|grippe|burn-?out|chemo\w*|epilep\w*|demenz\w*"
    r"|dementia|alzheimer\w*|herzinfarkt\w*|heart attack|schlaganfall\w*)(?!\w)")
# German capitalises the noun; the English verb "diagnose" is mostly about software.
_HEALTH_NOUN = re.compile(r"(?<!\w)Diagnosen?(?!\w)")
_HEALTH_NOUN_ANY_CASE = re.compile(r"(?i)(?<!\w)diagnosen?(?!\w)")
_KEY_PREFIXES_ANY_CASE = re.compile(_KEY_PREFIXES.pattern, re.IGNORECASE)
_FINANCE = re.compile(
    r"(?<!\w)(?:kontoauszug\w*|kontostand\w*|gehalt\w*|gehälter\w*"
    r"|(?:gehalts|lohn|nebenkosten)abrechnung\w*|steuererklärung\w*|steuerbescheid\w*"
    r"|steuernummer\w*|steuer-id|schulden|hypothek\w*|bank statements?|account balances?"
    r"|payslips?|pay slips?|salary|salaries|tax returns?|mortgages?|extrato bancário"
    r"|salário\w*|declaração de irs|bank accounts?|bankkont\w*|kontonummer\w*"
    r"|account numbers?|miete\w*|mietvertrag\w*|(?:my|our|the) rent|rent is|kredit(?:karte|rate)\w*"
    r"|credit card\w*|darlehen\w*|ersparnisse)(?!\w)")
# A look-ahead, so that every starting point is tried, also inside an earlier match.
_IBAN = re.compile(r"(?<![A-Za-z0-9])(?=([A-Za-z]{2}[0-9]{2}(?:[ ]?[A-Za-z0-9]{4}){2,7}"
                   r"(?:[ ]?[A-Za-z0-9]{1,3})?))")
_DIGIT_RUN = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9]){12,}(?![0-9])")


_BLOCK_TAGS = frozenset({"p", "div", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul",
                         "ol", "dl", "dt", "dd", "tr", "td", "th", "table", "thead", "tbody",
                         "section", "article", "header", "footer", "nav", "aside", "blockquote",
                         "pre", "figure", "figcaption", "main"})
# "Keller**hof**", "Pass`word`", "_Salary_"; underscores only at the edge of a word, so that
# "API_KEY" and "daily_notes" stay as they are.
_MARKDOWN_EMPHASIS = re.compile(r"[*`~]+|(?<![^\W_])_+|_+(?![^\W_])")


class _Visible(HTMLParser):
    """The text of HTML as a browser shows it, with tags as nothing, or blocks as breaks."""

    def __init__(self, break_at: str) -> None:
        super().__init__(convert_charrefs=True)
        self.break_at, self.out, self.attributes = break_at, [], []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._tag(tag)
        self.attributes += [value for _, value in attrs if value]  # alt and title texts show

    def handle_endtag(self, tag: str) -> None:
        self._tag(tag)

    def _tag(self, tag: str) -> None:
        if self.break_at == "every" or (self.break_at == "blocks" and tag in _BLOCK_TAGS):
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        self.out.append(data)

    def handle_comment(self, data: str) -> None:
        # Hidden on screen, but in the text that is sent; it can hold markup of its own.
        self.attributes += [data, visible(data)]


def visible(text: str, break_at: str = "none") -> str:
    """HTML as it reads on screen: tags gone, entities decoded."""
    return _parse(text, break_at)[0]


def _parse(text: str, break_at: str) -> tuple[str, str]:
    """The visible text, and attribute values and comments (hidden, but in the text) per line."""
    if "<" not in text and "&" not in text:
        return text, ""
    parser = _Visible(break_at)
    parser.feed(text)
    parser.close()
    return "".join(parser.out), "\n".join(parser.attributes)


def readings(text: str) -> list[str]:
    """Every way the text can read, each also with Markdown emphasis taken out.

    As written; HTML with tags joined ("Keller<strong>hof</strong>" is "Kellerhof"); with
    every tag as a line break ("<h2>Password</h2><p>x" is a label on its own line); with
    blocks broken and the rest joined ("<p>Client</p><p>Keller<b>hof</b></p>"). All count.
    """
    if not any(mark in text for mark in "<&*`~_"):
        return [text]
    forms = [text]
    if "<" in text or "&" in text:
        joined, attributes = _parse(text, "none")
        forms += [joined, visible(text, "every"), visible(text, "blocks"), attributes]
    forms += [_MARKDOWN_EMPHASIS.sub("", form) for form in forms]
    return list(dict.fromkeys(forms))


def held_in_text(rule: Rule, scope: CallScope, text: str) -> Held | None:
    """The first reason this text may not be used, or None, in every way it can read.

    A credential outranks every other reason, in any reading, so nothing can mask it.
    """
    forms = readings(text)
    if any(_credential_in(form, strong_only=False) for form in forms):
        return Held.CREDENTIALS
    for form in forms:
        held = _private_in(rule, scope, form)
        if held is not None:
            return held
    return None


def has_strong_credential(text: str) -> bool:
    """A sure sign of a secret anywhere: a key prefix, a label, an assignment, a header.

    Such a sign holds the whole file or ticket, since its value can be anywhere near it. A
    random-looking string alone is a weaker sign and holds only its passage.
    """
    return any(_credential_in(form, strong_only=True) for form in readings(text))


def _credential_in(text: str, strong_only: bool) -> bool:
    cleaned = clean(text)
    check = _strong_credential if strong_only else has_credential
    # Also with line breaks read as spaces ("API_KEY\n=demo"). Lines do not exist there, so the
    # checks that look at lines (labels, table columns) are left out of that reading.
    return check(cleaned) or check(" ".join(cleaned.split()), lines=False)


def private_reason(rule: Rule, scope: CallScope, text: str) -> Held | None:
    """Health, money or another client, in any reading, whatever else the text holds.

    Asked on its own, so that a weaker reason (a random-looking string) cannot hide it.
    """
    for form in readings(text):
        held = _private_in(rule, scope, form)
        if held is not None:
            return held
    return None


def _private_in(rule: Rule, scope: CallScope, text: str) -> Held | None:
    folded = " ".join(fold(text).split())  # "Heart\nattack" is a heart attack
    if _HEALTH.search(folded) or _HEALTH_NOUN.search(clean(text)):
        return Held.HEALTH
    if _FINANCE.search(folded) or _has_iban(folded) or _has_card_number(folded):
        return Held.FINANCE
    if mentions_other_client(rule, scope, text):
        return Held.OTHER_CLIENT
    return None


def held_in_name(rule: Rule, scope: CallScope, parts: list[str]) -> Held | None:
    """The text checks on folder and file names: a name can say as much as a page.

    Checked as written, so that a key used as a name keeps its prefix, and with dots, dashes
    and underscores as spaces, so that "Mara-diabetes" reads as words.
    """
    # The whole path one name per line, then each name alone, without its extensions too, and
    # in upper and lower case: a held folder holds whatever follows it ("API key/",
    # "API key.bak.md"), and Windows reads "GHP_..." and "ghp_..." as the same file.
    alone = {spelled for part in parts for stem in _dot_runs(part)
             for spelled in (stem, stem.lower(), stem.upper())}  # Windows ignores case
    for names in [parts, *([name] for name in sorted(alone))]:
        for form in (names, [re.sub(r"[._-]+", " ", n) for n in names]):
            held = held_in_text(rule, scope, "\n".join(form))
            if held is not None:
                return held
            if any(_HEALTH_NOUN_ANY_CASE.search(n) for n in form):  # Windows ignores case
                return Held.HEALTH
            if any(_KEY_PREFIXES_ANY_CASE.search(n) for n in form):  # "aiza...", "GhP_..."
                return Held.CREDENTIALS
    return None


def _dot_runs(name: str) -> set[str]:
    """Every run of dot-separated pieces: "backup.API key.bak.md" holds "API key"."""
    pieces = name.split(".")
    return {".".join(pieces[i:j]) for i in range(len(pieces))
            for j in range(i + 1, len(pieces) + 1)} - {""}


def has_no_calls_tag(text: str) -> bool:
    return any(tag in fold(form) for form in readings(text) for tag in NO_CALLS_TAGS)


def has_credential(text: str, lines: bool = True) -> bool:
    return _strong_credential(text, lines) or any(_looks_random(m.group())
                                                  for m in _LONG_TOKEN.finditer(text))


def _strong_credential(text: str, lines: bool = True) -> bool:
    if lines and _has_secret_column(text):
        return True
    if any(p.search(text) for p in (_PRIVATE_KEY, _KEY_PREFIXES, _PASSWORD_SAID, _SECRET_SAID,
                                     _AUTH_HEADER, _URL_LOGIN)):
        return True
    if lines and any(_is_label(text, m.start()) for m in _LABEL_LINE.finditer(text)):
        return True
    if any(_SECRET_NAME.search(m.group(1)) for m in _ASSIGNED.finditer(text)):
        return True
    return any(_looks_encoded(m.group(1)) for m in _AUTH_SCHEME.finditer(text))


_CELL_BREAK = re.compile(r"[,;|\t]")
_SECRET_WORD = re.compile(
    r"(?i)(?:passw(?:or)?ds?|passw[oö]rter|passwort|kennw[oö]rter|kennwort|senhas?|pwd|pin"
    r"|passcodes?|passphrases?|api[ _-]?keys?|access[ _-]?keys?|secret[ _-]?keys?|keys?"
    r"|tokens?|secrets?|credentials?|zugangsdaten|logins?|authorization)")


def _has_secret_column(text: str) -> bool:
    """A table or CSV line with a column named after a secret: "Service,Password,Owner"."""
    for line in text.splitlines():
        if not _CELL_BREAK.search(line):
            continue
        for cell in _CELL_BREAK.split(line):
            if _SECRET_WORD.fullmatch(" ".join(cell.split()).strip(" *_`'\"#:")):
                return True
    return False


MAX_LABEL_LINE = 30  # "WiFi password", "## Production API key": labels are short
MAX_VALUE_CHARS = 80  # "dummy", "amber birch coral drift ember fern grove hazel iris"


def _is_label(text: str, at: int) -> bool:
    """The line ending on a secret word is a label, not a sentence about one.

    A label is short, or a heading, or the last line of its passage: what follows the
    blank line is then likely its value ("Guest wireless network password", then "dummy").
    """
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    line = text[start:end if end != -1 else len(text)].strip()
    if len(line) <= MAX_LABEL_LINE or line.startswith("#") or end == -1:
        return True
    after = text.find("\n", end + 1)
    following = text[end + 1:after if after != -1 else len(text)].strip()
    # The last line of a passage, or followed by a line as short as a value is.
    return not following or len(following) <= MAX_VALUE_CHARS


def _looks_encoded(value: str) -> bool:
    """ "Basic ZGVtbzpk..." rather than "Basic Configuration": a digit, or a capital mid-word."""
    return (any(ch.isdigit() for ch in value)
            or (any(ch.islower() for ch in value) and any(ch.isupper() for ch in value[1:])))


def _looks_random(token: str) -> bool:
    return any(len(piece) >= MIN_RANDOM_PIECE and _random_piece(piece)
               for piece in re.split(r"[-_]+", token))


def _letters_and_digits(token: str) -> bool:
    return bool(re.search(r"\d", token) and re.search(r"[A-Za-z]", token))


def _random_piece(token: str) -> bool:
    if not _letters_and_digits(token):
        return False
    counts = Counter(token)
    entropy = -sum(n / len(token) * math.log2(n / len(token)) for n in counts.values())
    return entropy >= MIN_TOKEN_ENTROPY


def _has_iban(text: str) -> bool:
    """An account number with a valid check sum, written with or without spaces.

    A match can run on into the next word, so every shorter length is tried as well.
    """
    for match in _IBAN.finditer(text):
        compact = match.group(1).replace(" ", "").upper()
        for end in range(min(len(compact), 34), 14, -1):
            if _iban_ok(compact[:end]):
                return True
    return False


def _iban_ok(compact: str) -> bool:
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


def _has_card_number(text: str) -> bool:
    """13 to 19 digits that pass the card check, in any run of digit groups."""
    return any(_run_has_card(match.group()) for match in _DIGIT_RUN.finditer(text))


def _run_has_card(run: str) -> bool:
    """Every stretch of whole groups with 13 to 19 digits, each checked in constant time.

    The card check doubles every second digit from the right, so which digits are doubled
    depends on where the stretch ends. Running sums by position parity give each stretch's
    total without adding it up again.
    """
    digits = [int(d) for d in run if d.isdigit()]
    bounds, count = [0], 0
    for group in re.split(r"[ -]", run):
        count += len(group)
        bounds.append(count)
    plain, doubled = [[0], [0]], [[0], [0]]  # [parity][prefix]
    for index, digit in enumerate(digits):
        twice = digit * 2 - 9 if digit > 4 else digit * 2
        for parity in (0, 1):
            on = index % 2 == parity
            plain[parity].append(plain[parity][-1] + (digit if on else 0))
            doubled[parity].append(doubled[parity][-1] + (twice if on else 0))
    for first, start in enumerate(bounds):
        for second in range(first + 1, len(bounds)):
            end = bounds[second]
            if end - start > 19:
                break
            if end - start >= 13:
                last = (end - 1) % 2  # the rightmost digit is not doubled, nor those at its parity
                total = (plain[last][end] - plain[last][start]
                         + doubled[1 - last][end] - doubled[1 - last][start])
                if total % 10 == 0:
                    return True
    return False
