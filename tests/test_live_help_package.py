"""The reading filter on an invented client package: what the strict rule keeps and holds.

Everything here is made up: client "Nordlicht Reisen", project "Website relaunch". The package
is shaped like a real one (offer, timeline, meeting notes, decisions, tickets, people pages)
and holds four pages that must stay out. These numbers are the bar a narrower rule would have
to beat, while still passing every leak test in test_live_help_rule.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from local_call_assistant.live_help.reader import (TrackerItem, _passages, read_file,
                                                   read_item, walk_source)
from local_call_assistant.live_help.rule import Held, Mode, call_scope, parse_rule

PAGES = {
    "project/offer.md": """# Angebot Website-Relaunch

Festpreis 14.600 € netto für Design, Umsetzung und Umzug der Inhalte.

Änderungen nach der Abnahme rechnen wir mit 95 € pro Stunde ab.

Zahlung: 40% bei Auftrag, 60% nach dem Start.""",
    "project/timeline.md": """# Zeitplan

Texte bis 15. Februar 2027.

Testphase ab 1. März, mit zwei Runden Feedback.

Start am 22. März 2027, vor der Ostersaison.""",
    "project/meeting-2026-12-10.md": """# Call 10. Dezember

Lena möchte die Reiseangebote nach Region sortieren, nicht nach Datum.

Die Buchung bleibt beim bestehenden Anbieter; wir verlinken nur.

Offen: wer die Fotos der Lofoten-Touren liefert.""",
    "project/meeting-2026-12-17.md": """# Call 17. Dezember

Fotos kommen von Lena bis Ende Januar, 40 Stück.

Newsletter-Anmeldung soll auf jede Seite.

Lena fragt nach einer englischen Version; Angebot dafür folgt.""",
    "project/decisions.md": """# Entscheidungen

Schrift: Source Sans, wegen der Lesbarkeit auf dem Handy.

Kein Cookie-Banner nötig, solange keine Tracker laufen.

Karten mit OpenStreetMap statt Google Maps.""",
    "project/requirements.md": """# Anforderungen

Seiten: Start, Reisen, Reise-Detail, Über uns, Kontakt, Impressum, Datenschutz.

Jede Reise hat Termine, Preis ab, Dauer und eine Karte.

Die Seite muss mit dem Screenreader bedienbar sein.""",
    "project/hosting.md": """# Hosting

Die Seite läuft bei einem Hoster in Frankfurt.

Deploy über GitHub Actions; der Zugang liegt im Passwortmanager, nicht hier.

Backups täglich um 3 Uhr, 30 Tage aufbewahrt.""",
    "project/hosting-setup.md": """# Einrichtung

SSH-Zugang für den Deploy:

## SSH key

Liegt im Passwortmanager unter "Nordlicht Deploy".

Die Domain zeigt per A-Record auf den Server.""",
    "project/translation.md": """# Englische Version

Lena will die englische Version erst nach dem Start.

Übersetzung macht eine Agentur; wir bauen nur die Sprachumschaltung.""",
    "project/newsletter.md": """# Newsletter

Anbieter bleibt Brevo, die Liste hat etwa 2.300 Kontakte.

Das Formular braucht Double-Opt-in.""",
    "project/invoice-notes.md": """# Rechnungen

Erste Rechnung (40%) ging am 12. Dezember raus.

Zahlung auf das Konto DE89 3704 0044 0532 0130 00.""",
    "project/staff.md": """# Team bei Nordlicht

Lena leitet das Marketing und entscheidet über Inhalte.

Jonas ist ab Januar in Elternzeit; Vertretung ist Lena.""",
    "project/sick-call.md": """# Notiz

Jonas war am 16. Dezember krank, der Call fiel aus.""",
    "project/other-client.md": """# Vergleich

Bei Kellerhof haben wir die Karten genauso gelöst.

Das spart hier etwa zwei Tage.""",
    "people/lena.md": """# Lena

Mag kurze Calls, am liebsten vormittags.

Antwortet schnell per Mail, selten am Telefon.""",
}
TICKETS = [
    ("NOR-1", "Startseite umsetzen", "Hero mit Bild der Lofoten, darunter drei Reisen.\n\nTexte kommen von Lena."),
    ("NOR-2", "Reise-Detailseite", "Termine als Tabelle, Preis ab, Dauer, Karte.\n\nBuchen-Knopf verlinkt zum Anbieter."),
    ("NOR-3", "Fotos einbinden", "40 Fotos bis Ende Januar.\n\nGröße höchstens 300 KB pro Bild."),
    ("NOR-4", "Newsletter-Formular", "Brevo-Formular mit Double-Opt-in auf jede Seite."),
    ("NOR-5", "Deploy einrichten", "GitHub Actions auf den Hoster.\n\nDEPLOY_TOKEN kommt als Secret ins Repository."),
    ("NOR-6", "Barrierefreiheit prüfen", "Mit Screenreader und Tastatur durchgehen."),
    ("NOR-7", "Impressum und Datenschutz", "Texte vom Anwalt der Firma."),
    ("NOR-8", "Karten", "OpenStreetMap, ohne Cookies."),
]


@pytest.fixture
def package(tmp_path: Path):
    for relative, text in PAGES.items():
        path = tmp_path / "nordlicht" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    root = tmp_path / "nordlicht"
    rule = parse_rule({
        "clients": [{"id": "nordlicht", "names": ["Nordlicht", "Nordlicht Reisen"]},
                    {"id": "kellerhof", "names": ["Kellerhof"]}],
        "sources": [{"id": "pkg", "kind": "folder", "client": "nordlicht", "path": str(root)},
                    {"id": "plane", "kind": "tracker", "client": "nordlicht", "project": "NOR"}]})
    return root, rule, call_scope(rule, "nordlicht", {"pkg", "plane"})


def test_what_the_strict_rule_keeps_of_a_client_package(package) -> None:
    root, rule, scope = package
    readings = list(walk_source(rule, scope, Mode.ASK, "pkg"))
    readings += [read_item(rule, scope, Mode.ASK, TrackerItem("plane", "NOR", key, title, text))
                 for key, title, text in TICKETS]
    total = sum(len(_passages(text)) for text in PAGES.values())
    total += sum(1 + len(_passages(text)) for _, title, text in TICKETS)
    kept = sum(len(r.passages) for r in readings)
    assert (kept, total) == (60, 73)
    held = {relative: read_file(rule, scope, Mode.ASK, str(root / relative)).held_back
            for relative in PAGES}
    whole = {relative: h[0].held for relative, h in held.items() if h}
    assert whole == {"project/hosting-setup.md": Held.CREDENTIALS,  # only says where the key is
                     "project/invoice-notes.md": Held.FINANCE,
                     "project/other-client.md": Held.OTHER_CLIENT,
                     "project/sick-call.md": Held.HEALTH}
