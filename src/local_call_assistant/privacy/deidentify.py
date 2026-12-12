"""Surnames, email addresses, phone numbers and postal addresses out; meaning kept.

- People keep their first name: "Anna Müller" becomes "Anna". A surname on its own
  becomes the first name it belongs to in this conversation, or else "[Person 1]".
- Contact details become "[Email 1]", "[Phone 1]", "[Address 1]", "[Link 1]". This
  includes spoken ones: "anna dot mueller at example dot com", "null eins sieben ...".
- The same original always gets the same replacement, so the text still makes sense.

Names are found by a local model (see names.py), everything else by rules. When in
doubt a thing is replaced: a lost detail costs a little meaning, a missed one is sent.
It is still not perfect, which is why the exact text that is sent can be looked at.

What was replaced is kept in ``Replacements``, on this computer only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from local_call_assistant.privacy.first_names import FIRST_NAMES

# Finds people in some lines: for each line the (start, end) of every name in it.
NameFinder = Callable[[list[str]], list[list[tuple[int, int]]]]

# The model reads a changed text a little differently, so it can find something more each
# time. Long transcripts settled after two to five rounds (2026-12-12).
MAX_ROUNDS = 8
LABEL = re.compile(r"\[(?:Person|Email|Phone|Address|Link|Spelling) \d+\]")


class DeidentifyError(RuntimeError):
    """The text could not be cleaned reliably, so it must not be sent."""


# ----- contact details ----------------------------------------------------------

# A written dot and a space before a capital letter end the sentence: "gmx.net. Alles klar".
_DOT = r"(?:\s+(?:punkt|dot|ponto)\s+|\s?\.(?=\S)|\s?\.\s(?-i:(?=[a-z])))"
_JOIN = r"(?:\s+(?:punkt|dot|ponto|minus|bindestrich|unterstrich|underscore|hyphen|dash|hífen)\s+|[.+_-])"
_AT = r"(?:\s+(?:at|ät|ätt|aet|et|arroba|klammeraffe)\s+|\s?@\s?)"
_WORD = r"[^\W_]{1,64}"  # bounded here and below: a long run without spaces would be slow
_WRITTEN_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
_SPOKEN_EMAIL = re.compile(rf"\b{_WORD}(?:{_JOIN}{_WORD}){{0,8}}{_AT}{_WORD}(?:{_JOIN}{_WORD}){{0,8}}(?:{_DOT}{_WORD}(?:-{_WORD})*)+",
                    re.IGNORECASE)
# "meredith at riverside trust dot org": several words before an ending that everyone knows
_SPOKEN_DOMAIN = re.compile(rf"\b{_WORD}(?:{_JOIN}{_WORD}){{0,8}}{_AT}(?:{_WORD}\s+){{1,4}}(?:punkt|dot|ponto)\s+"
                            r"(?:com|org|net|info|de|at|ch|eu|pt|uk|io|edu|gov)\b", re.IGNORECASE)
_WEB_ADDRESS = re.compile(r"\b(?:https?://|www\.)\S+[^\s.,;:!?]", re.IGNORECASE)
_LINK = re.compile(r"\b[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?(?:\.[a-z0-9-]{1,63}){0,6}"
                   r"\.(?:com|org|net|de|at|ch|eu|pt|uk|io|info|biz|app|dev|me)\b(?:/\S*)?", re.IGNORECASE)

_DIGIT_WORDS = (r"null|eins|ein|zwei|zwo|drei|vier|fünf|sechs|sieben|acht|neun|doppel\w+"
                r"|zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple"
                r"|um|uma|dois|duas|três|quatro|cinco|seis|meia|sete|oito|nove")
_SPOKEN_NUMBER = re.compile(rf"\b(?:plus\s+)?(?:(?:{_DIGIT_WORDS})\b[\s,.-]*){{3,}}(?:{_DIGIT_WORDS})\b",
                            re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.,])\+?\(?\d(?:[\s()/.–-]{0,3}\d)+(?![\w])")
_DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}")
_AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_CURRENCY = re.compile(r"\s*(?:euros?|eur|€|dollars?|usd|\$|pfund|pounds?|gbp|£|franken|chf)\b", re.IGNORECASE)
_PHONE_CUE = re.compile(r"(?:telefon|handy|mobil|contact|conta[c]?to|durchwahl|nummer|phone|mobile|cell|extension|number|call me|"
                        r"reach me|telem[oó]vel|n[uú]mero|ligue)\D{0,30}$", re.IGNORECASE)
LOOK_BACK = 60  # characters before something; the whole text each time would be slow
PHONE_DIGITS = 7
SPOKEN_DIGITS = 6
PHONE_DIGITS_AFTER_CUE = 4
PHONE_DIGITS_WITH_DOTS = 9  # "912.345.678" can be a phone number, "1.250.000" cannot

_CAP = r"[A-ZÄÖÜÀ-Þ][\w'’-]*"
_HOUSE = (r"\s*(?:,\s*)?(?:(?:nr|nummer|number|n[uú]mero|no|n)\.?\s*º?\s*)?(?:\d+[a-zA-Z]?|"
          r"[a-zäöüß]*(?:eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|zig|ßig|hundert))\b"
          r"(?!\s+(?:Kilo)?[Mm]eter|\s+(?:Blöcke|Häuser|Minuten|[Kk]m|m)\b)")  # a distance
_ADDRESSES = (
    # Lindenstraße 14, Goethestr. 5, Berliner Straße (with or without a number), but not
    # "die Straße" or "Straßenbahn"
    re.compile(rf"\b{_CAP}(?:straße|strasse|str\.|gasse|allee|chaussee|-Straße|-Strasse|-Str\.|-Allee|-Gasse)(?!\w)(?:{_HOUSE})?"),
    re.compile(rf"\b(?!(?:Die|Der|Das|Eine|Einer|Diese|Dieser|Jede|Welche|Keine|Zur|An|Auf|In)\b){_CAP}\s+"
               rf"(?:Straße|Strasse|Str\.|Gasse|Allee|Chaussee)(?!\w)(?:{_HOUSE})?"),
    # Birkenweg 3, Am Alten Markt 7 (these words need a number)
    re.compile(rf"\b(?:(?:Am|An der|An den|Im|In der|Zum|Zur|Auf dem)\s+)?(?:{_CAP}\s+)?"
               rf"{_CAP}?(?:weg|Weg|platz|Platz|ring|Ring|ufer|Ufer|damm|Damm|steig|stieg|markt|Markt|hof|Hof|berg|"
               rf"kai|Kai|winkel|grund|feld|bogen|park|brücke|tor|twiete)"
               rf"\s+\d+[a-zA-Z]?\b"),
    re.compile(rf"\b\d+[A-Za-z]?\s+(?:{_CAP}\s+){{1,4}}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Court|Way|"
               rf"Place|Square|Boulevard|Blvd|Terrace|Close|Crescent|Gardens|Parkway)\b\.?"),
    re.compile(rf"\b(?:Rua|Avenida|Av\.|Travessa|Largo|Praça|Estrada|Caminho|Beco|Ladeira|Canada)\s+"
               rf"(?:d[aeo]s?\s+)?{_CAP}(?:\s+(?:d[aeo]s?\s+|e\s+)?{_CAP}){{0,4}}(?:{_HOUSE})?"),
    re.compile(r"\b(?:P\.?\s?O\.?\s?Box|Postfach|Apartado)\s+\d+", re.IGNORECASE),
    # Anything that looks like a street and number right before a postal code
    re.compile(rf"\b{_CAP}(?:[ -]{_CAP}){{0,3}}\s+[1-9]\d{{0,3}}[a-zA-Z]?(?=,?\s+(?:in\s+)?\d{{4,5}}\b)"),
    # or that is announced as an address
    re.compile(rf"(?:(?<=wohne )|(?<=wohnen )|(?<=wohnt )|(?<=live at )|(?<=lives at )|(?<=moro na )|(?<=mora na ))"
               rf"(?:in der |in |am |an der )?{_CAP}(?:\s+{_CAP}){{0,3}}\s+\d+[a-zA-Z]?\b"),
    # Postal codes, with the town that follows or the state before
    re.compile(rf"\b\d{{4}}-\d{{3}}\b(?:\s+{_CAP}(?:\s+{_CAP})?)?"),
    re.compile(rf"\b(?:[A-Z]-)?\d{{5}}\s+{_CAP}"),
    re.compile(rf"(?<=[A-Za-z],\s){_CAP}\s+\d{{5}}(?:-\d{{4}})?\b"),
    # British ones, but not "q3 2nd"
    re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d(?!(?-i:st|nd|rd|th)\b)[A-Z]{2}\b", re.IGNORECASE),
)


def _after_cue(text: str, match: re.Match[str]) -> bool:
    return _PHONE_CUE.search(text, max(0, match.start() - LOOK_BACK), match.start()) is not None


def _is_spoken_phone(text: str, match: re.Match[str]) -> bool:
    words = len(re.findall(r"[^\W\d_]+", match.group()))
    return words >= (PHONE_DIGITS_AFTER_CUE if _after_cue(text, match) else SPOKEN_DIGITS)


def _is_phone(text: str, match: re.Match[str]) -> bool:
    found = match.group()
    digits = sum(c.isdigit() for c in found)
    cue = _after_cue(text, match)
    if _DATE.fullmatch(found) or _CURRENCY.match(text, match.end()):
        return False
    if _AMOUNT.fullmatch(found):
        return digits >= PHONE_DIGITS_WITH_DOTS and (cue or found[0] in "29")  # as in Portugal
    return digits >= (PHONE_DIGITS_AFTER_CUE if cue else PHONE_DIGITS)


# ----- people ---------------------------------------------------------------------

_TITLE = re.compile(r"(?:\b(?:herrn?|frau|fräulein|familie|dr|prof|professor(?:in)?|doktor|doctor|rechtsanw[aä]lt(?:in)?|"
                    r"mr|mrs|ms|miss|mister|sir|madam|senhora?|sr|sra|doutora?)\b\.?\s*)+$", re.IGNORECASE)
_TITLE_WORD = re.compile(r"(?:herrn?|frau|familie|dr|prof|professor(?:in)?|doktor|doctor|rechtsanw[aä]lt(?:in)?|"
                         r"mr|mrs|ms|miss|senhora?|sr|sra|doutora?|dona?)\.?", re.IGNORECASE)
# "Herrn von Bergen", "Mrs. Lindqvist": a name follows a form of address, whatever the model
# says. Not every spelling: "MS Teams" is no lady.
_ADDRESSED = re.compile(rf"\b(?:[Hh]errn?|[Ff]rau|[Ff]amilie|[Mm]rs?|Ms|[Ss]enhora?|[Ss]ra?|[Dd]r|[Pp]rof)\b\.?\s+"
                        rf"(?:(?i:Dr|Prof|Professor(?:in)?|Doktor)\b\.?\s+)*"
                        rf"(?P<name>(?:(?:von|van|de|der|den|da|do|dos|du|zu|al|el)\s+)*{_CAP})")
# The same in small letters, only after words that are nothing else: not "meine frau kommt".
_ADDRESSED_SMALL = re.compile(r"\b(?:mrs?|herrn|sra?|dr|prof)\b\.?\s+(?:dr\b\.?\s+)?(?P<name>[^\W\d_][\w'’-]+)")
# A name spelled letter by letter: K-O-W-A-L, "K, O, W, A".
_SPELLED = (re.compile(r"\b(?:[A-ZÄÖÜ](?:\s*[-,.]\s*|\s+)){3,}[A-ZÄÖÜ]\b"),
            re.compile(r"\b(?:[a-zäöü]-){3,}[a-zäöü]\b"))
# The model sometimes takes a greeting for a name.
_GREETINGS = frozenset("hallo hi hey hello olá ola oi danke thanks obrigado obrigada tschüss bye ja yes sim "
                       "guten schönen tag abend good morning sorry bom boa dia tarde klar okay".split())
# Parts of a surname that are no name by themselves and stay as they are elsewhere.
_PARTICLES = frozenset("von van de der den da das do dos du di del della la le zu zur af al el bin ibn e und y".split())


@dataclass
class Replacements:
    """Originals by replacement. Stays on this computer."""

    by_kind: dict[str, dict[str, str]] = field(default_factory=dict)  # kind -> original -> replacement
    originals: dict[str, str] = field(default_factory=dict)  # replacement -> original

    def label(self, kind: str, original: str) -> str:
        known = self.by_kind.setdefault(kind, {})
        key = " ".join(original.split()).casefold()
        if key not in known:
            known[key] = f"[{kind} {len(known) + 1}]"
            self.originals[known[key]] = " ".join(original.split())
        return known[key]

    def restore(self, text: str) -> str:
        """Put contact details back, for text that stays on this computer.

        First names are left as they are: they read well, and which of two people is
        meant should not be guessed.
        """
        return LABEL.sub(lambda m: self.originals.get(m.group(), m.group()), text)


def deidentify(text: str, find_names: NameFinder) -> tuple[str, Replacements]:
    """Clean a transcript, or raise DeidentifyError if something is still found afterwards.

    One line per spoken segment. Contact details are looked for across line ends, since
    a pause in the middle of a phone number starts a new segment.
    """
    replacements, people = Replacements(), _People()
    for _ in range(MAX_ROUNDS):
        lines = _contacts(text, replacements).split("\n")
        cleaned = "\n".join(people.shorten(lines, find_names, replacements))
        if cleaned == text:
            return text, replacements
        text = cleaned
    raise DeidentifyError("names or contact details were still found after cleaning")


def with_capitals(text: str) -> str:
    """For a text without any capital letters, as some speech models write it: every word
    with one, since names and streets are known by them. Any other text as it is."""
    said = LABEL.sub("", text)
    if said != said.lower():
        return text
    return "".join(c.upper() if (i == 0 or not text[i - 1].isalnum()) and len(c.upper()) == 1 else c
                   for i, c in enumerate(text))


def _known_by_capitals(kind: str, pattern: re.Pattern[str], text: str,
                       replacements: Replacements) -> str:
    done, parts = 0, []
    # It has the same length, so places in it are places in the text.
    for match in pattern.finditer(with_capitals(text)):
        parts += [text[done:match.start()], replacements.label(kind, text[match.start():match.end()])]
        done = match.end()
    return "".join(parts) + text[done:]


def _contacts(text: str, replacements: Replacements) -> str:
    # In this order: "look at www.example.com" is no email address, and the name in
    # "mueller at example.com" must go together with what follows.
    for kind, pattern in (("Email", _WRITTEN_EMAIL), ("Link", _WEB_ADDRESS),
                          ("Email", _SPOKEN_EMAIL), ("Email", _SPOKEN_DOMAIN), ("Link", _LINK)):
        text = pattern.sub(lambda m: replacements.label(kind, m.group()), text)
    for pattern in _ADDRESSES:
        text = _known_by_capitals("Address", pattern, text, replacements)
    text = _NUMBER.sub(lambda m: replacements.label("Phone", m.group())
                       if _is_phone(text, m) else m.group(), text)
    for pattern in _SPELLED:
        text = _known_by_capitals("Spelling", pattern, text, replacements)
    return _SPOKEN_NUMBER.sub(lambda m: replacements.label("Phone", m.group())
                              if _is_spoken_phone(text, m) else m.group(), text)


@dataclass
class _People:
    """What is known about names in this conversation. Kept from one round to the next."""

    first_of: dict[str, set[str]] = field(default_factory=dict)  # surname -> first names
    firsts: set[str] = field(default_factory=set)  # first names seen together with a surname
    titled: set[str] = field(default_factory=set)  # the same, after a title: "Dr. Petra Vogelsang"

    def shorten(self, lines: list[str], find_names: NameFinder,
                replacements: Replacements) -> list[str]:
        found = [_merged([*((a, b) for a, b in spans if not _inside_label(line, a, b)),
                          *(m.span("name") for pattern in (_ADDRESSED, _ADDRESSED_SMALL)
                            for m in pattern.finditer(line))])
                 for line, spans in zip(lines, find_names(lines), strict=True)]
        for line, spans in zip(lines, found, strict=True):
            for start, end in spans:
                self._learn(*self._split(line, start, end))
        cleaned = []
        for line, spans in zip(lines, found, strict=True):
            new = []  # in reading order, so that people are numbered as they appear
            for start, end in spans:
                first, last = self._split(line, start, end)
                new.append(first or self._stand_in(last, replacements))
            for (start, end), name in reversed(list(zip(spans, new, strict=True))):
                line = line[:start] + name + line[end:]
            cleaned.append(self._surnames_elsewhere(line, replacements))
        return cleaned

    def _learn(self, first: str, last: str) -> None:
        if first and last:
            self.firsts.add(first.casefold())
        for part in _surname_parts(last):
            self.first_of.setdefault(part, set()).update({first} if first else set())

    def _split(self, line: str, start: int, end: int) -> tuple[str, str]:
        """First name and surname of what the model found. Either can be empty."""
        titled = _TITLE.search(line, max(0, start - LOOK_BACK), start) is not None
        named = [w for w in line[start:end].split() if not _TITLE_WORD.fullmatch(w)]
        words = [w for w in named if w.strip(".,!?").casefold() not in _GREETINGS]
        if titled and not words:
            words = named  # "Herr Klar" is a name
        if not words:
            return line[start:end], ""  # only a title or a greeting
        usual = [w for w in words if w.casefold() in FIRST_NAMES]
        if len(words) == 1:
            word = words[0]
            # With a title it is a surname, unless it is what is left of "Dr. Petra Vogelsang".
            is_first = (word.casefold() in self.titled if titled
                        else bool(usual) or word.casefold() in self.firsts)
            return (word, "") if is_first else ("", word)
        if words[0] not in usual and (titled or words[0].casefold() in _PARTICLES):
            return "", " ".join(words)  # "Herr Nguyen Van Minh", "van der Berg"
        first = words[0] if words[0] in usual or not usual else usual[0]  # "Müller Anna"
        rest = list(words)
        rest.remove(first)
        if titled:
            self.titled.add(first.casefold())
        return first, " ".join(rest)

    def _stand_in(self, surname: str, replacements: Replacements) -> str:
        parts = _surname_parts(surname)
        if not any(self.first_of.get(p) for p in parts):  # "Baumgartners Meinung"
            parts = [p.removesuffix("s") for p in parts]
        firsts = {f for part in parts for f in self.first_of.get(part, set())}
        if len(firsts) != 1:  # two people with this surname: do not guess who is meant
            return replacements.label("Person", surname)
        first = next(iter(firsts))
        self.titled.add(first.casefold())  # "Frau Vogelsang" may have become "Frau Petra"
        return first

    def _surnames_elsewhere(self, line: str, replacements: Replacements) -> str:
        """Also where the model missed one, as in "die Unterlagen von Brandt"."""
        # Not where it is somebody's first name: "Martin Kurz" next to "Herr Martin".
        surnames = self.first_of.keys() - self.firsts
        if not surnames:
            return line
        names = "|".join(sorted(map(re.escape, surnames), key=len, reverse=True))
        all_small = line == line.lower()

        def replace(match: re.Match[str]) -> str:
            # "Koch" is a name here, "ich koche" and "koch" are not.
            if not (all_small or match.group()[0].isupper()):
                return match.group()
            return self._stand_in(match.group("name"), replacements)

        # Not inside a label such as "[Person 1]".
        return re.sub(rf"(?<![\w\[])(?P<name>{names})(?:['’]?s)?(?!\w)", replace, line,
                      flags=re.IGNORECASE)


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def _inside_label(line: str, start: int, end: int) -> bool:
    return line.rfind("[", 0, end) > line.rfind("]", 0, start + 1) and "]" in line[start:]


def _surname_parts(surname: str) -> list[str]:
    """What to look for elsewhere: the surname's words, and the halves of a double name."""
    parts = [p.strip("'’.,") for word in surname.split() for p in (word, *word.split("-"))]
    return [p.casefold() for p in dict.fromkeys(parts)
            if len(p) > 1 and p.casefold() not in _PARTICLES and p[0].isalpha()]

