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

from local_call_assistant.privacy.first_names import FIRST_NAMES, RARER_FIRST_NAMES

# Finds people in some lines: for each line the (start, end) of every name in it.
NameFinder = Callable[[list[str]], list[list[tuple[int, int]]]]

# The model reads a changed text a little differently, so it can find something more each
# time. Long transcripts settled after two to five rounds (2026-12-12).
MAX_ROUNDS = 8
# (what is left to search, the whole text) -> places in it
_Finder = Callable[[str, str], list[tuple[int, int]]]
_Detail = tuple[int, int, str]  # start, end, kind

LABEL = re.compile(r"\[(?:Person|Email|Phone|Address|Link|Spelling) \d+\]")

LABEL_LENGTH = 20


class DeidentifyError(RuntimeError):
    """The text could not be cleaned reliably, so it must not be sent."""


# ----- contact details ----------------------------------------------------------

# A written dot and a space before a capital letter end the sentence: "gmx.net. Alles klar".
_DOT = r"(?:\s+(?:punkt|dot|ponto)\s+|\s?\.(?=\S)|\s?\.\s(?-i:(?=[a-z])))"
_JOIN = r"(?:\s+(?:punkt|dot|ponto|minus|bindestrich|unterstrich|underscore|hyphen|dash|hífen)\s+|[.+_-])"
_AT = r"(?:\s+(?:at|ät|ätt|aet|et|arroba|klammeraffe)\s+|\s?@\s?)"
_WORD = r"[^\W_]{1,64}"  # bounded here and below: a long run without spaces would be slow
# "c e c e at example dot org": the name letter by letter. Each letter stands alone, so
# not the s of "it's"; and a capital É, E, A, O or I before small ones is the word itself.
_LETTER = r"(?<![^\s])[^\W\d_](?=\s|@)"
SPELLED_LETTERS = 40  # bounded: unbounded, a long run of single letters took seconds
_LETTERS = rf"(?:(?!(?-i:[ÉEAOIÀ])\s+(?-i:[a-zà-ÿ])\s){_LETTER}\s+){{1,{SPELLED_LETTERS}}}"
_LOCAL = rf"{_WORD}(?:{_JOIN}{_WORD}){{0,8}}"
_WRITTEN_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
_SPOKEN_HOST = rf"{_AT}{_WORD}(?:{_JOIN}{_WORD}){{0,8}}(?:{_DOT}{_WORD}(?:-{_WORD})*)+"
_SPOKEN_EMAIL = re.compile(rf"\b{_LOCAL}{_SPOKEN_HOST}", re.IGNORECASE)
_LETTERS_EMAIL = re.compile(rf"\b{_LETTERS}{_LETTER}{_SPOKEN_HOST}", re.IGNORECASE)
# "meredith at riverside trust dot org": several words before an ending that everyone knows
_SPOKEN_DOMAIN, _LETTERS_DOMAIN, _RARER_DOMAIN = (
    re.compile(rf"\b{local}{_AT}(?:{_WORD}\s+){{1,4}}(?:punkt|dot|ponto)\s+(?:{endings})\b", re.IGNORECASE)
    for local, endings in ((_LOCAL, "com|org|net|info|de|at|ch|eu|pt|uk|io|edu|gov"),
                           (_LETTERS + _LETTER, "com|org|net|info|de|at|ch|eu|pt|br|uk|io|edu|gov|biz|app|dev|me"),
                           (_LOCAL, "br|biz|app|dev|me")))
_WEB_ADDRESS = re.compile(r"\b(?:https?://|www\.)\S+[^\s.,;:!?]", re.IGNORECASE)
_LINK = re.compile(r"\b[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?(?:\.[a-z0-9-]{1,63}){0,6}"
                   r"\.(?:com|org|net|de|at|ch|eu|pt|uk|io|info|biz|app|dev|me)\b(?:/\S*)?", re.IGNORECASE)

_DIGIT_WORDS = (r"null|eins|ein|zwei|zwo|drei|vier|fünf|sechs|sieben|acht|neun|doppel\w+"
                r"|zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple"
                r"|um|uma|dois|duas|três|quatro|cinco|seis|meia|sete|oito|nove")
_SPOKEN_NUMBER = re.compile(rf"\b(?:plus\s+)?(?:(?:{_DIGIT_WORDS})\b[\s,.-]*){{3,}}(?:{_DIGIT_WORDS})\b",
                            re.IGNORECASE)
# "null null null 444-1050", "000 444 zwei null fünf drei": both kinds in one number
# "5551234 um 10 Uhr", "um acht an", "10 am": a time beside a number is no part of it. "um" is
# Portuguese for one, and "am" is also German: "12 am besten".
_HOUR = r"(?:(?<!\d)\d{1,2}(?:[:.]\d\d)?(?!\d)|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf)"
_TIME = (rf"(?:um\s+{_HOUR}(?!\w)(?![\s,.-]*(?:\d|(?:{_DIGIT_WORDS})\b))"
         rf"|(?:{_HOUR}|(?:{_DIGIT_WORDS}|ten|eleven|twelve|dez|onze|doze)(?=\s))\s*(?:uhr|horas?|o['’]?clock|[ap]\.m\.?|pm)(?!\w)"
         rf"|(?<!\d)\d{{1,2}}(?:[:.]\d\d)?\s*am(?!\w)(?!\s+(?:besten|telefon|apparat|handy|stück|anfang|ende|wochenende|"
         rf"\w*tag|\w*woch|\w*abend|\w*morgen|\w*mittag|\d)))")
_DIGIT_PART = rf"(?!{_TIME})(?:(?:{_DIGIT_WORDS})\b|\d++(?![^\W\d_]|:\d))"
_MIXED_NUMBER = re.compile(rf"\b(?:plus\s+)?{_DIGIT_PART}(?:[\s,.()/–—-]{{1,3}}{_DIGIT_PART}){{2,}}", re.IGNORECASE)
# Digits left beside a phone number belong to it: "0171 5551234–42".
_PHONE_GAP = r"[\s()/.–—-]"
# Not over the end of a sentence, and not a part of "A42" or "10am".
_DIGITS = re.compile(rf"(?<!\w)(?!{_TIME})\d++(?!\w|:\d)(?:(?:(?!\.\s){_PHONE_GAP}){{1,3}}(?!{_TIME})\d++(?!\w|:\d))*", re.IGNORECASE)
_ONLY_GAP = re.compile(rf"(?:(?!\.\s){_PHONE_GAP}){{0,3}}")
_DIGIT_WORD = re.compile(rf"\b(?:{_DIGIT_WORDS})\b", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.,])\+?\(?\d(?:[\s()/.–-]{0,3}\d)+(?![\w])")
# The same within a sentence: "Phone 1234567. 42 euros."
_NUMBER_IN_SENTENCE = re.compile(r"(?<![\w.,])\+?\(?\d(?:(?:(?!\.\s)[\s()/.–-]){0,3}\d)+(?![\w])")
_DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}")
_AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_CURRENCY = re.compile(r"\s*(?:euros?|eur|€|dollars?|usd|\$|pfund|pounds?|gbp|£|franken|chf)\b", re.IGNORECASE)
_PHONE_CUE = re.compile(r"(?:telefon|handy|mobil|contact|conta[c]?to|durchwahl|nummer|phone|mobile|cell|extension|number|call me|"
                        r"reach me|telem[oó]vel|n[uú]mero|ligue)\D{0,30}$", re.IGNORECASE)
# These say plainly that a phone number follows, even in "my extension last year was 2028".
_OWN_NUMBER = re.compile(r"\b(?:his|her|their|your|work|sein|seine|ihr|ihre|dele|dela|seu|sua)\b|\bmy\b|\bour\b|\bmeine?\b|\bunsere?\b|\bmeu\b|\bminha\b|\bnosso\b|office|büro|telefon|contact|kontakt|direct|rufnummer|handy|mobil|durchwahl|phone|mobile|\bcell|extension|telem[oó]vel|call me|reach me|ligue",
                         re.IGNORECASE)
_YEAR = re.compile(r"(?:19|20)\d\d")
# "das Jahr 2028", "O número do ano é 2028", but not "my number this year: 2028"
_YEAR_WORD = re.compile(r"\b(?:(?:das|dem|im|the|o|no|do)\s+(?:jahre?|year|ano)"
                        r"|n[uú]mero do ano (?:é|era))\s+$", re.IGNORECASE)
TAKEN = "\0"  # stands for each character that a rule has taken, so that places stay the same
TAKEN_BACK = 240
LOOK_BACK = 60  # characters before something; the whole text each time would be slow
PHONE_DIGITS = 7
SPOKEN_DIGITS = 6
PHONE_DIGITS_AFTER_CUE = 4
PHONE_DIGITS_WITH_DOTS = 9  # "912.345.678" can be a phone number, "1.250.000" cannot

# Neither bounded nor kept from starting inside a word: both let streets and surnames
# through ("alt-Hauptstraße 14"). So thousands of hyphenated capitals, "A-" * 4000, still
# take seconds in the address patterns; no transcript holds that.
_CAP = r"[A-ZÄÖÜÀ-Þ][\w'’-]*"
_NUMBER_WORDS = (r"(?i:[a-zäöüß]*(?:eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|zig|ßig|hundert)"
                 r"|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?"
                 r"|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen"
                 r"|(?:vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa|cento)"
                 r"(?: e (?:um|uma|dois|duas|três|quatro|cinco|seis|sete|oito|nove))?"
                 r"|dois|três|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|catorze|quinze|dezasseis"
                 r"|dezassete|dezoito|dezanove|cem)")
_HOUSE = (r"\s*(?:,\s*)?(?:(?:nr|nummer|number|n[uú]mero|no|n)\.?\s*º?\s*)?(?:\d+[a-zA-Z]?|"
          rf"{_NUMBER_WORDS})\b"
          r"(?![ \t]+(?:Kilo)?[Mm]eter|[ \t]+(?:Blöcke|Häuser|Minuten|[Kk]m|m)\b)")  # a distance
# Anything that looks like a street and number right before a postal code
_BEFORE_POSTAL_CODE = re.compile(rf"\b{_CAP}(?: {_CAP}){{0,3}}\s+[1-9]\d{{0,3}}[a-zA-Z]?(?=,?\s+(?:in\s+)?\d{{4,5}}\b)")
_RUA = r"Rua|Avenida|Av\.|Travessa|Largo|Praça|Estrada|Caminho|Beco|Ladeira|Canada"
# "Am Nebelhain 39", "An der Alten Mühle 4": Am and its kin, a name and a number. Not
# "am Montag 15 Uhr" or "im Jahr 2030".
_AM_STREET = re.compile(rf"\b(?:Am|An der|An den|Im|Zum|Zur|Auf dem|Auf der|Hinter dem|Unter den|Vor dem)\s+"
           rf"(?!(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonnabend|Sonntag|Wochenende|"
           rf"Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|"
           rf"Jahr|Ende|Anfang|Tag|Abend|Morgen|Mittag|Nachmittag|Vormittag|Moment|Telefon|Platz|"
           rf"Stück|Prinzip|Schluss|Rand|Rande|Ganzen|Team|Durchschnitt|Schnitt|Kapitel|Abschnitt|"
           rf"Punkt|Termin|Raum|Büro|Haus|Standort|Werk|Lager)\b)"
           rf"(?:{_CAP}\s+){{0,2}}{_CAP}\s+[1-9]\d{{0,2}}[a-zA-Z]?\b(?!\s*(?:Uhr|%|Prozent|Euro|€|Minuten|Stunden|Tage|Leute|Personen|Stück|Mal)\b)")
# Not on into the next street: "Vila Nova de Gaia Rua de São João"
_PLACE_IN_PORTUGAL = re.compile(rf"\b(?:Alameda|Calçada|Rotunda|Quinta|Urbanização|Bairro|Viela|Escadinhas|Escadas|Azinhaga|Praceta|"
           rf"Parque|Passeio|Cais|Terreiro|Rampa|Vila|Pátio|Jardim|Lugar|Recanto)\s+"
           rf"(?:d[aeo]s?\s+)?(?!(?:{_RUA})(?!\w)){_CAP}"
           rf"(?:\s+(?:d[aeo]s?\s+|e\s+)?(?!(?:{_RUA})(?!\w)){_CAP}){{0,4}}(?:{_HOUSE})?")
_NEWER_STREETS = (_AM_STREET, _PLACE_IN_PORTUGAL)
_STREETS = (
    # Lindenstraße 14, Goethestr. 5, Berliner Straße (with or without a number), but not
    # "die Straße" or "Straßenbahn"
    # (Not "-zeile", "-wall", "-pfad" or "-terrasse": Kopfzeile, Firewall, Dateipfad.)
    re.compile(rf"\b{_CAP}(?:straße|strasse|str\.|gasse|allee|chaussee|-Straße|-Strasse|-Str\.|-Allee|-Gasse|"
               rf"promenade|graben|deich|kamp|koppel|twiete)(?!\w)(?:{_HOUSE})?"),
    re.compile(rf"\b(?!(?:Die|Der|Das|Eine|Einer|Diese|Dieser|Jede|Welche|Keine|Zur|An|Auf|In)\b){_CAP}\s+"
               rf"(?:Straße|Strasse|Str\.|Gasse|Allee|Chaussee)(?!\w)(?:{_HOUSE})?"),
    # Birkenweg 3, Am Alten Markt 7 (these words need a number)
    re.compile(rf"\b(?:(?:Am|An der|An den|Im|In der|Zum|Zur|Auf dem|Auf der)\s+)?(?:{_CAP}\s+)?"
               rf"{_CAP}?(?:weg|Weg|platz|Platz|ring|Ring|ufer|Ufer|damm|Damm|steig|stieg|markt|Markt|hof|Hof|berg|"
               rf"kai|Kai|winkel|grund|feld|bogen|park|brücke|tor|twiete|"
               # Only joined to a name, "Nebelhain 39": not "siehe Anhang 2" or "Kapital 5"
               rf"hain|wiese|garten|höhe|heide|weide|busch|holz|siedlung|wald|bach|graben|hagen|lohe|kamp|"
               rf"deich|koppel|promenade|"
               rf"weiler|stiege)"
               rf"\s+(?:\d+[a-zA-Z]?|{_NUMBER_WORDS})\b"),
    _AM_STREET,
    re.compile(rf"\b(?:\d+[A-Za-z]?|{_NUMBER_WORDS})\s+(?:{_CAP}\s+){{1,4}}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|"
               rf"Drive|Court|Ct|Way|Place|Pl|Square|Sq|Boulevard|Blvd|Terrace|Close|Crescent|Gardens|Parkway|"
               # Not "Dr": "2028, Frau Dr. Seifert"
               rf"Mews|Quay|Row|Walk|Hill|Rise|Grove|Green|View|Yard|Wharf|Parade|Circus|Vale|Gate|Mount|Park|"
               rf"Hollow|Meadow|Meadows|Field|Fields|Heights|Approach|Chase|Croft|End|Lea|Path|Ridge|Wynd|"
               rf"Embankment|Crossing|Circle|Trail|Pike|Highway|Hwy|Alley)\b\.?"),
    re.compile(rf"\b(?:{_RUA})\s+(?:d[aeo]s?\s+)?{_CAP}(?:\s+(?:d[aeo]s?\s+|e\s+)?{_CAP}){{0,4}}(?:{_HOUSE})?"),
    _PLACE_IN_PORTUGAL,
    re.compile(r"\b(?:P\.?\s?O\.?\s?Box|Postfach|Apartado)\s+\d+", re.IGNORECASE),
)
_OTHER_ADDRESSES = (
    # A street and number that is announced as an address
    re.compile(rf"(?:(?<=wohne )|(?<=wohnen )|(?<=wohnt )|(?<=live at )|(?<=lives at )|(?<=moro na )|(?<=mora na )"
               rf"|(?<=moro no )|(?<=mora no )|(?<=moro em )|(?<=mora em ))"
               rf"(?:in der |in |am |an der )?(?P<address>{_CAP}(?:\s+(?:d[aeo]s?\s+)?{_CAP}){{0,3}}\s+"
               rf"(?:\d+[a-zA-Z]?|{_NUMBER_WORDS})\b)"),
    # Postal codes, with the town that follows or the state before
    re.compile(rf"\b\d{{4}}-\d{{3}}\b(?:\s+{_CAP}(?:\s+{_CAP})?)?"),
    re.compile(rf"\b(?:[A-Z]-)?\d{{5}}\s+{_CAP}"),
    re.compile(rf"(?<=[A-Za-z],\s){_CAP}\s+\d{{5}}(?:-\d{{4}})?\b"),
    # British ones, but not "q3 2nd"
    re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d(?!(?-i:st|nd|rd|th)\b)[A-Z]{2}\b", re.IGNORECASE),
)


def _after_cue(text: str, whole: str, match: re.Match[str]) -> bool:
    # In the whole text too: another rule may have taken the cue, "1200-195 Lisboa\nHandy".
    return any(_PHONE_CUE.search(_said_before(t, match)) for t in (text, whole))


def _said_before(text: str, match: re.Match[str]) -> str:
    """Without what is taken already: the number in "Nummer, [Phone 1] zwei eins" would hide the cue."""
    before = text[max(0, match.start() - TAKEN_BACK):match.start()]
    return LABEL.sub("", before).replace(TAKEN, "")[-LOOK_BACK:]


def _is_spoken_phone(text: str, whole: str, match: re.Match[str]) -> bool:
    words = len(re.findall(r"[^\W\d_]+", match.group()))
    return words >= (PHONE_DIGITS_AFTER_CUE if _after_cue(text, whole, match) else SPOKEN_DIGITS)


def _is_mixed_phone(text: str, whole: str, match: re.Match[str]) -> bool:
    found = match.group()
    words = len(_DIGIT_WORD.findall(found))
    groups = re.findall(r"\d+", found)
    if not words or not groups or _CURRENCY.match(text, match.end()):
        return False  # one kind only: the rules below
    digits = words + sum(map(len, groups))
    return digits >= (PHONE_DIGITS_AFTER_CUE if _after_cue(text, whole, match) else PHONE_DIGITS)


def _is_phone(text: str, whole: str, match: re.Match[str]) -> bool:
    found = match.group()
    digits = sum(c.isdigit() for c in found)
    cue = _after_cue(text, whole, match)
    if _DATE.fullmatch(found) or _CURRENCY.match(text, match.end()):
        return False
    if _YEAR.fullmatch(found):  # "das Jahr 2028", but "Telefon Nr. 2028", "termina em 2028"
        before = _said_before(whole, match)
        return cue and (_YEAR_WORD.search(before) is None or _OWN_NUMBER.search(before) is not None)
    if _AMOUNT.fullmatch(found):
        return digits >= PHONE_DIGITS_WITH_DOTS and (cue or found[0] in "29")  # as in Portugal
    return digits >= (PHONE_DIGITS_AFTER_CUE if cue else PHONE_DIGITS)


# ----- people ---------------------------------------------------------------------

_TITLE = re.compile(r"(?:\b(?:herrn?|frau|fräulein|familie|família|family|dr|prof|professor(?:in)?|doktor|doctor|rechtsanw[aä]lt(?:in)?|"
                    r"mr|mrs|ms|miss|mister|sir|madam|senhora?|sr|sra|doutora?)\b\.?\s*)+$", re.IGNORECASE)
_TITLE_WORD = re.compile(r"(?:herrn?|frau|familie|família|family|dr|prof|professor(?:in)?|doktor|doctor|rechtsanw[aä]lt(?:in)?|"
                         r"mr|mrs|ms|miss|senhora?|sr|sra|doutora?|dona?)\.?", re.IGNORECASE)
# "Herrn von Bergen", "Mrs. Lindqvist": a name follows a form of address, whatever the model
# says. Not every spelling: "MS Teams" is no lady.
_ADDRESSED = re.compile(rf"\b(?:[Hh]errn?|[Ff]rau|[Ff]amilie|[Ff]amília|[Mm]rs?|Ms|[Ss]enhora?|[Ss]ra?|[Dd]r|[Pp]rof)\b\.?\s+"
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
# The ones that start a surname: "da Cunha", "von Bergen". Not "und" or "e".
_SURNAME_START = r"(?:von|van|de|der|den|da|das|do|dos|du|di|del|della|la|le|zu|zur|af|al|el)"
# After a first name only these: "Anna das Geld schicken", "Ana do Porto", "Anna von Siemens".
_AFTER_FIRST_NAME = frozenset({"da", "dos", "van", "del", "della", "di"})
_NAME_WORD = r"[^\W\d_][\w'’-]*"


# Not the b of "my surname is b e c k", which is spelled.
_NO_LETTER = r"(?!\w(?![\w'’]))"
# "Anna und Peter", "Anna from Berlin": the name is Anna.
_MORE_NAME = (rf"(?:\s+(?!(?i:and|und|e|from|aus|here|hier|aqui|speaking|not|nicht|não|with|mit|com|at|bei|in|em|"
              rf"but|aber|mas|i|you|we|he|she|they|it|ich|du|sie|wir|er|es|eu|você|nós|ele|ela|"
              rf"\w+['’](?:m|s|re|ll|ve|d))\b){_NAME_WORD})")

# A surname right after a first name, as speech recognition may hear it: "Nora Sei fährt",
# "Claire Fair facts", "Inês da unha". It ends where the sentence or clause does.
_AFTER_FIRST = re.compile(rf"\b(?P<first>{_NAME_WORD})\s+(?P<rest>(?:{_SURNAME_START}\s+)?{_NAME_WORD}"
                          rf"(?:\s+{_NAME_WORD})?)(?=\s*(?:[,.;:!?)]|$))")
# What follows a first name without being a name: "Anna Bescheid sagen", "ask Maya today."
_NOT_AFTER_FIRST = frozenset("""
bescheid danke dankeschön grüße bitte heute morgen gestern jetzt auch nicht noch schon mal gerne gern
today tomorrow yesterday now too again please later soon here there instead first thanks
hoje amanhã ontem agora também obrigado obrigada depois aqui ali já
monday tuesday wednesday thursday friday saturday sunday montag dienstag mittwoch donnerstag freitag
samstag sonntag segunda terça quarta quinta sexta sábado domingo
""".split())

# For whom something is: "aos cuidados de Pereira", "zu Händen von Frau Koch", "c/o Mason".
_CARE_OF = re.compile(rf"(?i:\b(?:aos cuidados d[aeo]s?|ao cuidado d[aeo]s?|zu h(?:ä|ae)nden(?: von)?|z\.\s?hd\.?|"
                      rf"c/o|attn\.?|à atenção d[aeo]s?)\s+)"
                      rf"(?P<name>(?:{_SURNAME_START}\s+)?{_NAME_WORD}(?:\s+{_NAME_WORD})?)(?=\s*(?:[,.;!?]|$))")

# Names that people give or correct: "my name is ...", "Close, it's Knight." And what was
# misheard just before a correction: "I heard Night." The name ends with the clause.
_NAME_END = r"(?=\s*(?:[,.;:!?\[]|$|\s(?:and|und|e|from|aus|here|hier|aqui|speaking|am apparat)\b))"
_NAME_WORDS = rf"(?P<name>(?:{_SURNAME_START}\s+)?{_NO_LETTER}{_NAME_WORD}{_MORE_NAME}{{0,2}}){_NAME_END}"
# The surname after "last name", "Nachname", "apelido": "Last name first, Fairfax, Claire."
_CUE = (r"\b(?:last name|surname|family name|nachname|familienname|zuname|apelido|sobrenome|apellido)s?\b"
        r"(?:\s*(?:(?:first|is|ist|lautet|é|primeiro|please|bitte)\b|[:,–-])){0,6}\s*")
_SURNAME_CUE = re.compile(rf"{_CUE}(?!(?:first|is|ist|lautet|é|primeiro|please|bitte)\b)"
                          rf"(?P<name>(?:{_SURNAME_START}\s+)?{_NO_LETTER}{_NAME_WORD}{_MORE_NAME}?){_NAME_END}",
                          re.IGNORECASE)
_AFTER_CUE = re.compile(rf"{_CUE}$", re.IGNORECASE)
_INTRODUCED = re.compile(rf"(?i:\b(?:my name is|my name's|my surname is|mein name ist|ich heiße|mein nachname ist|"
                         rf"o meu nome é|chamo-me|me chamo|o meu apelido é|your name was|dein name war|ihr name war|"
                         rf"o seu nome era|o teu nome era)\s+){_NAME_WORDS}")
_CORRECTION = re.compile(r"(?i:^\W*(?:close|almost|nearly|not quite|fast|beinahe|nicht ganz|quase|quase isso)\s*,\s+"
                         r"(?:(?:it's|it is|it was|es ist|das ist|ich bin|é|era|sou)\s+)?)"
                         rf"(?P<name>(?:{_SURNAME_START}\s+)?{_NAME_WORD}{_MORE_NAME}?){_NAME_END}")
_MISHEARD = re.compile(rf"(?i:^\W*(?:i heard|i understood|i got|ich habe|ich hab|ich hörte|verstanden|ouvi|percebi|"
                       rf"entendi|was it|war das|war es|your name was|dein name war|ihr name war|era)\s+"
                       rf"(?:(?:verstanden|gehört)\s+)?){_NAME_WORDS}")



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


def deidentify(text: str, find_names: NameFinder | None) -> tuple[str, Replacements]:
    """Clean a transcript, or raise DeidentifyError if something is still found afterwards.

    With no finder, repeat only the contact rules.
    One line per spoken segment. Contact details are looked for across line ends, since
    a pause in the middle of a phone number starts a new segment.
    """
    replacements, people = Replacements(), _People()
    for _ in range(MAX_ROUNDS):
        without = _contacts(text, replacements)
        cleaned = without.text
        if find_names is not None:
            # The model may know a name only by what stood beside it: "Correia na Alameda das Flores 12".
            known = _names_that_stay(without, find_names) if without.text != text else None
            cleaned = "\n".join(people.shorten(without.text.split("\n"), find_names, replacements, known))
        if cleaned == text:
            return text, replacements
        text = cleaned
    raise DeidentifyError("names or contact details were still found after cleaning")


@dataclass(frozen=True)
class _Cleaned:
    """A text with labels in place of its details, and the way between the two."""

    original: str
    details: list[tuple[int, int, str]]  # start and end in the original, label
    newer: frozenset[int] = frozenset()  # starts of the details that only newer rules find
    text: str = field(init=False)

    def __post_init__(self) -> None:
        parts, done = [], 0
        for start, end, label in self.details:
            parts += [self.original[done:start], label]
            done = end
        object.__setattr__(self, "text", "".join(parts) + self.original[done:])

    def by_first_rules(self) -> _Cleaned:
        return _Cleaned(self.original, [d for d in self.details if d[0] not in self.newer])

    def before(self, places: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Places in the text, in order, as places in the original. Not those that touch a label."""
        result, i, moved = [], 0, 0  # moved: how much longer the original is up to here
        for start, end in places:
            while i < len(self.details) and self.details[i][0] - moved + len(self.details[i][2]) <= start:
                moved += self.details[i][1] - self.details[i][0] - len(self.details[i][2])
                i += 1
            if i == len(self.details) or end <= self.details[i][0] - moved:
                result.append((start + moved, end + moved))
        return result

    def after(self, places: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """The other way round. Not those that touch a detail: it goes anyway."""
        result, i, moved = [], 0, 0
        for start, end in places:
            while i < len(self.details) and self.details[i][1] <= start:
                moved += len(self.details[i][2]) - (self.details[i][1] - self.details[i][0])
                i += 1
            if i == len(self.details) or end <= self.details[i][0]:
                result.append((start + moved, end + moved))
        return result


def _names_that_stay(without: _Cleaned, find_names: NameFinder) -> list[list[tuple[int, int]]]:
    """Names found while the contact details, or only those that newer rules find, were still
    there: by line and place in the text without them. The model may know a name only by what
    stands beside it, so no rule may take that away unseen."""
    names = _places_of_names(without.original, find_names)
    fewer = without.by_first_rules()
    if len(fewer.details) not in (0, len(without.details)):
        names += fewer.before(_places_of_names(fewer.text, find_names))
    lines = without.text.split("\n")
    result: list[list[tuple[int, int]]] = [[] for _ in lines]
    row, begin = 0, 0
    for start, end in without.after(sorted(set(names))):
        while start > begin + len(lines[row]):
            begin += len(lines[row]) + 1
            row += 1
        result[row].append((start - begin, end - begin))
    return result


def _places_of_names(text: str, find_names: NameFinder) -> list[tuple[int, int]]:
    names, begin = [], 0
    lines = text.split("\n")
    for line, spans in zip(lines, find_names(lines), strict=True):
        names += [(begin + start, begin + end) for start, end in sorted(spans) if not _inside_label(line, start, end)]
        begin += len(line) + 1
    return names


def _has_capitals(text: str) -> bool:
    """Whether the words have any capitals. Labels do not count: "[Phone 1]" in a line
    without capitals must not make "koch" look like an ordinary word."""
    said = LABEL.sub("", text)
    return said != said.lower()


def with_capitals(text: str) -> str:
    """For a text without any capital letters, as some speech models write it: every word
    with one, since names and streets are known by them. Any other text as it is."""
    return text if _has_capitals(text) else _capitalized(text)


def _capitalized(text: str) -> str:
    return "".join(c.upper() if (i == 0 or not text[i - 1].isalnum()) and len(c.upper()) == 1 else c
                   for i, c in enumerate(text))


_finder_of: dict[re.Pattern[str], _Finder] = {}


def _places(pattern: re.Pattern[str], accept: Callable[[str, str, re.Match[str]], bool] | None = None) -> _Finder:
    group = "address" if "address" in pattern.groupindex else 0  # what is around it stays

    def find(text: str, whole: str) -> list[tuple[int, int]]:
        return [m.span(group) for m in pattern.finditer(text) if accept is None or accept(text, whole, m)]

    _finder_of[pattern] = find
    return find


# Takes up to three words before the number, so only from what is left: "Ich wohne in der [Address 1]".
_street_before_postal_code = _places(_BEFORE_POSTAL_CODE)

# In this order: "look at www.example.com" is no email address, and the name in
# "mueller at example.com" must go together with what follows.
_WRITTEN_RULES = (("Email", _places(_WRITTEN_EMAIL)), ("Link", _places(_WEB_ADDRESS)),
                  ("Email", _places(_SPOKEN_EMAIL)), ("Email", _places(_SPOKEN_DOMAIN)),
                  ("Link", _places(_LINK)), ("Email", _places(_RARER_DOMAIN)))
_OTHER_RULES = (("Email", _places(_LETTERS_EMAIL)), ("Email", _places(_LETTERS_DOMAIN)),
                *(("Address", _places(p)) for p in _STREETS), ("Address", _street_before_postal_code),
                *(("Address", _places(p)) for p in _OTHER_ADDRESSES),
                ("Phone", _places(_NUMBER, _is_phone)), ("Phone", _places(_NUMBER_IN_SENTENCE, _is_phone)), ("Phone", _places(_MIXED_NUMBER, _is_mixed_phone)),
                *(("Spelling", _places(p)) for p in _SPELLED),
                ("Phone", _places(_SPOKEN_NUMBER, _is_spoken_phone)))


_NEWER = [find for pattern in (_RARER_DOMAIN, _LETTERS_EMAIL, _LETTERS_DOMAIN, _MIXED_NUMBER, _NUMBER_IN_SENTENCE,
                               *_NEWER_STREETS)
          for find in (_finder_of[pattern],)]


def _contacts(text: str, replacements: Replacements) -> _Cleaned:
    """Every rule only adds to what the ones before it took. One that ran first and cut a
    piece out of a phone number must not leave the rest of it standing."""
    first: list[tuple[int, int]] = []  # what the rules that are not in _NEWER took
    rest, taken = text, []  # rest: the text with TAKEN for every character already taken
    for kind, find in _WRITTEN_RULES:
        found = find(rest, text)
        first += [] if find in _NEWER else found
        rest = _take(rest, kind, found, taken)
    whole, looked_at = text, ""
    for kind, find in _OTHER_RULES:
        # Streets and spelled names are known by their capitals. The length is the same, so
        # places in the one text are places in the other.
        if whole is text and rest != looked_at and not _has_capitals(rest.replace(TAKEN, "")):
            whole = _capitalized(text)
            rest = _take(whole, "", [(start, end) for start, end, _ in taken], [])
        looked_at = rest
        cut = [] if find is _street_before_postal_code or not taken else [
            (start, end) for start, end in find(whole, whole) if _is_cut(rest[start:end])]
        found = find(rest, whole) + cut
        first += [] if find in _NEWER else found
        rest = _take(rest, kind, found, taken)
    details = [(start, end, replacements.label(kind, text[start:end]))
               for start, end, kind in _with_digits_beside(rest, _joined(taken))]
    return _Cleaned(text, details, frozenset(start for start, end, _ in details
                                             if not any(start < b and a < end for a, b in first)))


def _take(rest: str, kind: str, found: list[tuple[int, int]], taken: list[_Detail]) -> str:
    parts, done = [], 0
    for start, end in _merged(found):
        parts += [rest[done:start], TAKEN * (end - start)]
        done = end
    taken += [(start, end, kind) for start, end in found]
    return "".join(parts) + rest[done:]


def _is_cut(rest: str) -> bool:
    """Whether a part of it is taken and a part with letters or digits is not."""
    return TAKEN in rest and any(c.isalnum() for c in rest)


def _joined(taken: list[_Detail]) -> list[_Detail]:
    """Details that overlap become one, called after the longest."""
    result: list[_Detail] = []
    longest = 0
    for start, end, kind in sorted(taken, key=lambda detail: (detail[0], -detail[1])):
        if result and start < result[-1][1]:
            first, last, known = result[-1]
            result[-1] = first, max(last, end), kind if end - start > longest else known
            longest = max(longest, end - start)
        else:
            result.append((start, end, kind))
            longest = end - start
    return result


def _with_digits_beside(rest: str, details: list[_Detail]) -> list[_Detail]:
    """Phone numbers with the digits left right beside them: "0171 5551234–42"."""
    runs = [m.span() for m in _DIGITS.finditer(rest) if not _CURRENCY.match(rest, m.end())]
    result, i = [], 0
    for start, end, kind in details:
        while i < len(runs) and runs[i][1] <= start:
            i += 1
        if kind == "Phone":
            if i and _ONLY_GAP.fullmatch(rest, runs[i - 1][1], start):
                start = runs[i - 1][0]
            if i < len(runs) and _ONLY_GAP.fullmatch(rest, end, runs[i][0]):
                end = runs[i][1]
        if result and start < result[-1][1]:  # the digits between two numbers
            start = result[-1][1]
        result.append((start, end, kind))
    return result


@dataclass
class _People:
    """What is known about names in this conversation. Kept from one round to the next."""

    first_of: dict[str, set[str]] = field(default_factory=dict)  # surname -> first names
    firsts: set[str] = field(default_factory=set)  # first names seen together with a surname
    titled: set[str] = field(default_factory=set)  # the same, after a title: "Dr. Petra Vogelsang"
    seen: set[str] = field(default_factory=set)  # first names said in this call
    particled: set[str] = field(default_factory=set)  # surnames heard after "von", "da": "von Bergen"

    def shorten(self, lines: list[str], find_names: NameFinder,
                replacements: Replacements, known: list[list[tuple[int, int]]] | None = None) -> list[str]:
        self.seen = {w.casefold() for line in lines for w in re.findall(_NAME_WORD, line)
                     if w.casefold() in FIRST_NAMES or w.casefold() in self.firsts}
        heard = [False, *(_MISHEARD.search(line) is not None for line in lines[:-1])]
        corrections = [_correction(line, after) for line, after in zip(lines, heard, strict=True)]
        corrected = [*(c is not None for c in corrections[1:]), False]
        found, forced = [], []
        by_model = find_names(lines)
        if known is not None:
            by_model = [_merged([*now, *earlier]) for now, earlier in zip(by_model, known, strict=True)]
        before = ""
        for line, model, after, correction in zip(lines, by_model, corrected, corrections, strict=True):
            spans, cues = self._spans(line, model, misheard=after, correction=correction)
            if _AFTER_CUE.search(before, max(0, len(before) - LOOK_BACK)):  # "My surname is\nAllison."
                cues += [self._with_particle(line, a, b) for a, b in model if not line[:a].strip()]
            before = line
            found.append(spans)
            forced.append(_containing(spans, cues))
        for line, spans, sure in zip(lines, found, forced, strict=True):
            for start, end in spans:
                self._learn(*self._split(line, start, end, (start, end) in sure))
        elsewhere = self._elsewhere()
        cleaned = []
        for line, spans, sure in zip(lines, found, forced, strict=True):
            new = []  # in reading order, so that people are numbered as they appear
            for start, end in spans:
                first, last = self._split(line, start, end, (start, end) in sure)
                new.append(first or self._stand_in(last, replacements))
            parts, done = [], 0
            for (start, end), name in zip(spans, new, strict=True):
                parts += [line[done:start], name]
                done = end
            cleaned.append(self._surnames_elsewhere("".join(parts) + line[done:], elsewhere, replacements))
        return cleaned

    def _spans(self, line: str, model: list[tuple[int, int]], misheard: bool,
               correction: re.Match[str] | None) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """Where the names in a line are: the model's, and those the rules find. If the next
        line corrects a name, this one holds what was misheard. Also the places where a cue
        says a surname is ("My surname is Beck"): those are surnames even if they could be
        first names."""
        spans = list(model)
        cues = [m.span("name") for pattern in (_SURNAME_CUE, *((_MISHEARD,) if misheard else ()))
                for m in pattern.finditer(line)]
        if cues and _has_capitals(line):  # not "The surname is missing."
            cues = [(a, b) for a, b in cues if any(w[0].isupper() for w in line[a:b].split())]
        cues += [correction.span("name")] if correction else []
        cues += [(a, b) for a, b in model if _AFTER_CUE.search(line, max(0, a - LOOK_BACK), a)]
        spans += cues
        spans += [m.span("name") for pattern in (_ADDRESSED, _ADDRESSED_SMALL) for m in pattern.finditer(line)]
        said = [m.span("name") for pattern in (_INTRODUCED, _CARE_OF) for m in pattern.finditer(line)]
        capitals = bool(said) and _has_capitals(line)
        for a, b in said:
            first, more = self._beyond_first(line, *_name_only(line, a, b, capitals), model)
            spans += first
            spans += more
            cues += more
        # "Ana da Cunha" that only this rule found can be "Ana da Contabilidade": a placeholder,
        # which can be filled in again, and Ana stays.
        guessed = [(a, b) for a, b in self._after_first(line) if not any(c < b and a < d for c, d in spans)]
        spans += guessed
        cues += guessed
        merged = _merged([self._with_particle(line, a, b) for a, b in spans if not _inside_label(line, a, b)])
        return merged, [self._with_particle(line, a, b) for a, b in cues]

    def _beyond_first(self, line: str, start: int, end: int, model: list[tuple[int, int]]
                      ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """A name that a rule found, as the part to read as usual and the part that only the rule
        takes for a surname. That one gets a placeholder, which can be filled in again, and
        never becomes another word for the person: it may be "Anna Marketing"."""
        known = [(a, b) for a, b in model if a < end and start < b]
        if known:
            begin = max(b for _, b in known)
        else:
            word = re.match(_NAME_WORD, line[start:end])
            if word is None or word.group().casefold() not in FIRST_NAMES:
                return [(start, end)], []
            begin = start + word.end()
        more = re.search(r"\S", line[begin:end])
        return [] if known else [(start, begin)], [(begin + more.start(), end)] if more else []

    def _with_particle(self, line: str, start: int, end: int) -> tuple[int, int]:
        """"foi da Cunha" where the model found only "Cunha". In Portuguese a name after
        "da" that is not a first name is a surname; "von" and the like only once the
        surname was heard with it: "die Unterlagen von Brandt" keeps its "von"."""
        while (title := re.match(r"\S+\s+", line[start:end])) and _TITLE_WORD.fullmatch(title.group().strip()):
            start += title.end()
        before = re.search(rf"\b(?P<particle>{_SURNAME_START})\s+$", line[max(0, start - LOOK_BACK):start])
        word = line[start:end].split()[0].casefold() if line[start:end].split() else ""
        if before is None or word in self.seen or word in FIRST_NAMES or word in _PARTICLES:
            return start, end
        particle = before.group("particle")
        if particle in {"da", "do", "dos", "das"} or word in self.particled:
            return max(0, start - LOOK_BACK) + before.start(), end
        return start, end

    def _after_first(self, line: str) -> list[tuple[int, int]]:
        """The surname with its particle after a first name, also as speech recognition splits
        it: "Inês da Cunha", "inês da unha". In text with capitals the word after the
        particle has one: not "Ana do trabalho". (A capitalised word and a small one, "Nora
        Sei fährt", is not taken: it is as often "Anna Hilfe holen.")"""
        mixed = _has_capitals(line)
        spans = []
        for word in re.finditer(_NAME_WORD, line):
            match = _AFTER_FIRST.match(line, word.start())
            if match is None:
                continue
            first, rest = match.group("first"), match.group("rest").split()
            if first.casefold() not in self.seen or (mixed and not first[0].isupper()):
                continue
            if any(w.casefold() in FIRST_NAMES or w.casefold() in self.seen for w in rest) or rest[0].casefold() in _NOT_AFTER_FIRST:
                continue  # "Anna Maria", "Maya today"
            if (rest[0].casefold() in _AFTER_FIRST_NAME and rest[0].islower() and len(rest) > 1
                    and (not mixed or rest[1][0].isupper())):
                spans.append(match.span("rest"))
        return spans

    def _learn(self, first: str, last: str) -> None:
        if first and last:
            self.firsts.add(first.casefold())
        words = last.casefold().split()
        if len(words) > 1 and words[0] in _PARTICLES:
            self.particled.update(words[1:])
        for part in _surname_parts(last):
            self.first_of.setdefault(part, set()).update({first} if first else set())

    def _split(self, line: str, start: int, end: int, surname: bool = False) -> tuple[str, str]:
        """First name and surname of what the model found. Either can be empty."""
        titled = _TITLE.search(line, max(0, start - LOOK_BACK), start) is not None
        named = [w for w in line[start:end].split() if not _TITLE_WORD.fullmatch(w)]
        if surname or not named:
            # "My surname is Beck", "Close, it's Miles."; "Mr. Family" is a name, "Herr Doktor" is not
            sure = named or [w for w in line[start:end].split() if w.casefold() in {"family", "família"}]
            if sure:
                return "", " ".join(sure)
        words = [w for w in named if w.strip(".,!?").casefold() not in _GREETINGS]
        if titled and not words:
            words = named  # "Herr Klar" is a name
        if not words:
            return line[start:end], ""  # only a title or a greeting
        usual = [w for w in words if w.casefold() in FIRST_NAMES or w.casefold() in self.firsts]
        if len(words) == 1:
            word = words[0]
            # With a title it is a surname, unless it is what is left of "Dr. Petra Vogelsang".
            is_first = (word.casefold() in self.titled if titled
                        else bool(usual))
            return (word, "") if is_first else ("", word)
        common = [w for w in words if w.casefold() in FIRST_NAMES]
        if words[0] in usual or (words[0].casefold() in RARER_FIRST_NAMES and not common and not titled):
            first = words[0]
        elif words[0].casefold() in RARER_FIRST_NAMES or not common or titled or words[0].casefold() in _PARTICLES:
            # "Matias João" can be either way round, "Winkel Mann" has no first name, and
            # "Herr Nguyen Van Minh" and "van der Berg" start with the surname: all of it goes.
            return "", " ".join(words)
        else:
            first = common[0]  # "Müller Anna"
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

    def _elsewhere(self) -> re.Pattern[str] | None:
        """Every surname learned so far, once per round: per line it was slow with many names."""
        # Not where it is somebody's first name: "Martin Kurz" next to "Herr Martin".
        surnames = self.first_of.keys() - self.firsts
        if not surnames:
            return None
        names = "|".join(sorted(map(re.escape, surnames), key=len, reverse=True))
        # Not inside a label such as "[Person 1]".
        return re.compile(rf"(?<![\w\[])(?:(?P<particle>{_SURNAME_START})\s+)?(?P<name>{names})(?:['’]?s)?(?!\w)",
                          re.IGNORECASE)

    def _surnames_elsewhere(self, line: str, surnames: re.Pattern[str] | None, replacements: Replacements) -> str:
        """Also where the model missed one, as in "die Unterlagen von Brandt"."""
        if surnames is None:
            return line
        all_small = not _has_capitals(line)

        def replace(match: re.Match[str]) -> str:
            # "Koch" is a name here, "ich koche" and "koch" are not.
            if not (all_small or match.group("name")[0].isupper()):
                return match.group()
            name = self._stand_in(match.group("name"), replacements)
            particle = match.group("particle")
            # "o da Rocha" once "da Rocha" was heard; "der Koch" keeps its "der".
            if particle and match.group("name").casefold() not in self.particled:
                return f"{particle} {name}"
            return name

        return surnames.sub(replace, line)


def _correction(line: str, after_heard: bool) -> re.Match[str] | None:
    """"Close, it's Wright." With capitals the name has one; without, only right after a
    line that says what was heard. Not "Fast, alles fertig." """
    match = _CORRECTION.search(line)
    if match is None:
        return None
    if _has_capitals(line):
        name = match.group("name").split()
        first = name[1] if len(name) > 1 and name[0].casefold() in _PARTICLES else name[0]
        return match if first[0].isupper() else None
    return match if after_heard else None


def _name_only(line: str, start: int, end: int, capitals: bool) -> tuple[int, int]:
    """Without the words after it that are none: "My name is Anna calling again". In small
    letters nothing tells a surname from "my name is anna please call", so there only the
    model adds one."""
    words = list(re.finditer(r"\S+", line[start:end]))
    for word, after in zip(words, words[1:]):
        if not capitals or (after.group()[0].islower() and after.group() not in _PARTICLES
                            and word.group() not in _PARTICLES):
            return start, start + word.end()
    return start, end


def _containing(spans: list[tuple[int, int]], inner: list[tuple[int, int]]) -> set[tuple[int, int]]:
    """The spans that contain one of the inner ones. Both in order: linear, not quadratic."""
    inner = sorted(inner)
    result, i = set(), 0
    for start, end in sorted(spans):
        while i < len(inner) and inner[i][0] < start:
            i += 1
        j = i
        while j < len(inner) and inner[j][0] < end:
            if inner[j][1] <= end:
                result.add((start, end))
                break
            j += 1
    return result


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def _inside_label(line: str, start: int, end: int) -> bool:
    """Not every bracket: "[Mr. Brown]: Hello" names a speaker."""
    return any(m.start() < end and start < m.end()
               for m in LABEL.finditer(line, max(0, start - LABEL_LENGTH), end + LABEL_LENGTH))


def _surname_parts(surname: str) -> list[str]:
    """What to look for elsewhere: the surname's words, and the halves of a double name."""
    parts = [p.strip("'’.,") for word in surname.split() for p in (word, *word.split("-"))]
    return [p.casefold() for p in dict.fromkeys(parts)
            if len(p) > 1 and p.casefold() not in _PARTICLES and p[0].isalpha()]

