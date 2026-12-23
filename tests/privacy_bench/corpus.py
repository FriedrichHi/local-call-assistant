"""Build occurrence-level annotations before the filter sees any text."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from string import Formatter

LANGUAGES = ("de", "en", "pt", "mixed")
REMOVE = {
    "surname": "surname", "asr": "surname", "family": "surname", "spelling": "spelling",
    "phone": "phone", "spoken": "phone", "broken": "phone",
    "email": "email", "dictated": "email", "letters": "email",
    "address": "address", "link": "link",
}
KEEP = ("first", "nickname", "company", "place", "compound", "date", "year", "amount", "role")
# One vocabulary row per variant. ASR is a plausible mishearing of the surname.
FIELDS = ("first", "surname", "asr", "nickname", "company", "place", "address", "role")
DIGITS = {
    "de": "null eins zwei drei vier fünf sechs sieben acht neun",
    "en": "oh one two three four five six seven eight nine",
    "pt": "zero um dois três quatro cinco seis sete oito nove",
}
SEPARATORS = {"de": ("punkt", "ät"), "en": ("dot", "at"), "pt": ("ponto", "arroba")}
WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int
    remove: bool


@dataclass(frozen=True)
class Call:
    language: str
    key: str
    text: str
    spans: tuple[Span, ...]


def render(language: str, key: str, template: str, values: dict[str, str], lower: bool) -> Call:
    text = ""
    spans = []
    for literal, field, _, _ in Formatter().parse(template):
        if lower:
            literal = literal.lower()
        for word in WORD.finditer(literal):
            spans.append(Span("ordinary", len(text) + word.start(), len(text) + word.end(), False))
        text += literal
        if field is None:
            continue
        if field not in REMOVE and field not in KEEP:
            raise ValueError("unclassified benchmark field")
        value = values[field].lower() if lower else values[field]
        spans.append(Span(REMOVE.get(field, field), len(text), len(text) + len(value), field in REMOVE))
        text += value
    return Call(language, key, text, tuple(spans))


def vocabulary(row: str, lang: str, serial: int, compound: str) -> dict[str, str]:
    data = dict(zip(FIELDS, row.split("|"), strict=True))
    dot, at = SEPARATORS[lang]
    words = DIGITS[lang].split()
    tail = f"{serial:04}"
    digits = "000555" + f"{serial + 1000:04}"
    spoken = [words[int(n)] for n in digits]
    phones = (f"000 555 {tail}", f"(000) 555-{tail}", f"000555{tail}", f"000 555\n{tail}")
    alias = data["nickname"].lower()
    surname = data["surname"]
    mixed = (
        " ".join(spoken[:3]) + " 444 " + " ".join(spoken[6:]),
        "000 444 " + " ".join(spoken[6:]),
        " ".join(spoken[:3]) + f" 444-{tail}",
        " ".join(spoken[:3]) + " 44 " + " ".join(spoken[5:]),
    )
    currency = f"{serial:,}" if lang == "en" else f"{serial:,}".replace(",", ".")
    data.update(
        family=surname + ("es" if lang == "en" and surname.endswith("x") else "s"),
        spelling="-".join(c.upper() for c in surname if c.isalpha()),
        phone=phones[serial % len(phones)],
        spoken=" ".join(spoken[:5]) + "\n" + " ".join(spoken[5:]),
        broken=mixed[serial % len(mixed)],
        email=f"{alias}.{tail}@example.org",
        dictated=f"{alias} {dot} {tail}\n{at} example {dot} org",
        letters=f"{' '.join(alias)} {at} example {dot} org",
        link=f"https://example.org/u/{alias}-{tail}",
        compound=compound, year=str(2027 + serial % 12),
        date=f"{10 + serial % 18}.03.2027", amount=f"{currency} euros",
    )
    return data


def generate(scripts: dict[str, tuple[str, ...]], rows: dict[str, tuple[str, ...]],
             compounds: tuple[str, ...], start: int) -> Iterator[Call]:
    serial = start
    for language in LANGUAGES:
        for index, template in enumerate(scripts[language], 1):
            for variant, compound in enumerate(compounds):
                lang = language if language != "mixed" else ("de", "en", "pt")[(index + variant) % 3]
                values = vocabulary(rows[lang][variant], lang, serial, compound)
                key = f"{language}-{index:02}-{variant + 1}"
                yield render(language, key, template, values, (index + variant) % 4 == 0)
                serial += 1
