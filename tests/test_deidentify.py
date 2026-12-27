"""Surnames and contact details out, meaning kept. The rules, with a stand-in for the model."""

import os
import re
import time

import pytest
from conftest import knows

from local_call_assistant.privacy import names as names_module
from local_call_assistant.privacy.deidentify import DeidentifyError, deidentify
from local_call_assistant.privacy.names import LocalNameFinder


def clean(text: str, *names: str) -> str:
    return deidentify(text, knows(*names)())[0]


# ----- people -------------------------------------------------------------------

def test_people_keep_their_first_name_everywhere() -> None:
    text = ("Anna Müller is here. Müller agrees, and so does Thomas Brandt-Vogel.\n"
            "Brandt's plan. Vogel's plan. The brandt on the hill. MÜLLER.")
    assert clean(text, "Anna Müller", "Thomas Brandt-Vogel") == (
        "Anna is here. Anna agrees, and so does Thomas.\n"
        "Thomas plan. Thomas plan. The brandt on the hill. Anna.")


def test_an_unknown_surname_gets_the_same_placeholder_every_time() -> None:
    cleaned, replaced = deidentify("Brandt called. Kaya too. Did Brandt say why?",
                                   knows("Brandt", "Kaya")())
    assert cleaned == "[Person 1] called. [Person 2] too. Did [Person 1] say why?"
    assert replaced.originals == {"[Person 1]": "Brandt", "[Person 2]": "Kaya"}


def test_two_people_with_one_surname_are_not_mixed_up() -> None:
    assert clean("Anna Weber and Paul Weber. Weber pays.", "Anna Weber", "Paul Weber", "Weber") == (
        "Anna and Paul. [Person 1] pays.")


@pytest.mark.parametrize("text, names, expected", [
    ("Frau Dr. Petra Vogelsang kommt.", ["Petra Vogelsang"], "Frau Dr. Petra kommt."),
    ("Hallo Herr Martin.", ["Martin"], "Hallo Herr [Person 1]."),
    ("Martin Kurz ist da. Guten Tag, Herr Martin.", ["Martin Kurz", "Martin"],
     "Martin ist da. Guten Tag, Herr [Person 1]."),
    ("Verena Stock ist da. Frau Stock, bitte.", ["Verena Stock", "Stock"], "Verena ist da. Frau Verena, bitte."),
    ("Jan Baumgartner. Baumgartners Plan.", ["Jan Baumgartner", "Baumgartners"], "Jan. Jan Plan."),
    ("Olá, Mariana. Olá Rui Nogueira.", ["Olá", "Mariana", "Olá Rui Nogueira"], "Olá, Mariana. Rui."),
    ("Frau Dr. Anna Berger, danke. Danke auch!", ["Anna Berger, danke"], "Frau Dr. Anna. Danke auch!"),
    ("Müller Anna", ["Müller Anna"], "Anna"),
    ("Herr Nguyen Van Minh", ["Nguyen Van Minh"], "Herr [Person 1]"),
    ("ask peter klein, klein knows", ["peter klein"], "ask peter, peter knows"),
])
def test_order_titles_and_small_letters(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_a_street_name_does_not_swallow_the_distance() -> None:
    assert clean("Die Hauptstraße zweihundert Meter weiter") == "Die [Address 1] zweihundert Meter weiter"
    assert clean("Die Hauptstraße 200 Meter weiter") == "Die [Address 1] 200 Meter weiter"


def test_small_words_in_front_belong_to_the_surname() -> None:
    assert clean("Das hat mir van der Berg bestätigt. Berg meldet sich.", "van der Berg", "Berg") == (
        "Das hat mir [Person 1] bestätigt. [Person 2] meldet sich.")


def test_a_surname_that_is_also_a_word() -> None:
    # Decided on purpose: rather a strange sentence than a name that is sent.
    assert clean("Anna Koch ist da. Ich koche.\nder koch kocht", "Anna Koch") == (
        "Anna ist da. Ich koche.\nder Anna kocht")


@pytest.mark.parametrize("text", ["mr. henderson will call", "ich schicke den herrn lindemann",
                                  "that was mr. Henderson", "die unterlagen von frau Lindemann"])
def test_small_letters_after_a_form_of_address(text: str) -> None:
    assert clean(text).split("[Person 1]")[0] == re.split("(?i)henderson|lindemann", text)[0]


@pytest.mark.parametrize("text", ["Das sagt Herr Przybylski.", "Mrs. Lindqvist agreed.",
                                  "Danke, Frau Dr. von der Heide!", "Hier ist Herr Klar.", "O Sr. Figueiredo disse."])
def test_a_name_after_a_form_of_address_goes_even_if_the_model_misses_it(text: str) -> None:
    cleaned = clean(text)
    assert "[Person 1]" in cleaned
    assert not any(name in cleaned for name in ("Przybylski", "Klar", "Lindqvist", "Heide", "Figueiredo"))


# ----- contact details --------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Write to anna.mueller+x@mail.example.com.", "Write to [Email 1]."),
    ("anna punkt mueller ät example punkt de", "[Email 1]"),
    ("u punkt neumann ät gmx punkt net.\nAlles klar. Gut.", "[Email 1].\nAlles klar. Gut."),
    ("anna at example. com", "[Email 1]"),
    ("It's j dot smith at example dot co dot uk, thanks", "It's [Email 1], thanks"),
    ("to me, at meredith at riverside trust dot org?", "to me, at [Email 1]?"),
    ("Look at www.mueller-bau.example/kontakt.", "Look at [Link 1]."),
    ("See mueller-bau.de for that", "See [Link 1] for that"),
    ("Ruf an: +49 (0)171 555-1234.", "Ruf an: [Phone 1]."),
    ("Call 020 7946 0958 now", "Call [Phone 1] now"),
    ("null eins sieben eins fünf fünf fünf", "[Phone 1]"),
    ("meine Durchwahl ist 4711", "meine Durchwahl ist [Phone 1]"),
    ("Lindenstraße 14, 10115 Berlin", "[Address 1], [Address 2]"),
    ("Ich wohne in der Torstraße einundzwanzig.", "Ich wohne in der [Address 1]."),
    ("In der Königsberger Chaussee 7 oder Berliner Straße", "In der [Address 1] oder [Address 2]"),
    ("Friedrich-Ebert-Straße 112 in Kassel", "[Address 1] in Kassel"),
    ("Goethestr. 5, zweiter Stock", "[Address 1], zweiter Stock"),
    ("Meine Durchwahl ist vier drei zwei eins.", "Meine Durchwahl ist [Phone 1]."),
    ("My number is 912.345.678", "My number is [Phone 1]"),
    ("Ligue-me, 912.345.678, obrigado", "Ligue-me, [Phone 1], obrigado"),
    ("ich wohne in der hauptstraße 14, 90762 fürth, und du", "ich wohne in der [Address 1], [Address 2], und du"),
    ("it is 42 baker street, london nw1 6xe", "it is [Address 1], london [Address 2]"),
    ("er heißt k o w a l", "er heißt [Spelling 1]"),
    ("Man schreibt es k-o-w-a-l.", "Man schreibt es [Spelling 1]."),
    ("rua das flores 12, lisboa", "[Address 1], lisboa"),
    ("42 Baker Street, London NW1 6XE", "[Address 1], London [Address 2]"),
    ("Rua das Flores 12, 1200-195 Lisboa", "[Address 1], [Address 2]"),
    ("PO Box 1182", "[Address 1]"),
    ("Das schreibt man K-O-W-A-L.", "Das schreibt man [Spelling 1]."),
])
def test_contact_details_are_replaced(text: str, expected: str) -> None:
    assert clean(text) == expected


def test_a_detail_split_over_two_segments_is_found() -> None:
    # A pause while speaking starts a new line of the transcript.
    assert clean("Meine Nummer ist 0171\n555 1234, bitte.") == "Meine Nummer ist [Phone 1], bitte."
    assert clean("anna punkt mueller\nät example punkt de") == "[Email 1]"
    assert clean("null eins sieben\neins fünf fünf fünf") == "[Phone 1]"


@pytest.mark.parametrize("text", [
    "The budget is 1.250.000 Euro, 30 percent of it in 2026.", "On 14.03.2026 at 15:30 in room 204.",
    "We need 15 people and 8,000 dollars.", "Der Koch kocht klein und fein.",
    "One, two, three, go.", "One two three four and go.", "Gehen Sie die Straße runter zur Straßenbahn.",
    "Ich schicke es per MS Teams, oder in MS Word.", "ich wohne in der straße, die allee ist schön",
    "The q3 2nd half and the Q4 1st week.",
    "Wohnst du noch in der Allee?", "Die Straße ist gesperrt.", "Call me about the 1.250.000 budget.",
    "Meine Frau kommt, die frau geht.", "Wir treffen uns am Markt.", ""])
def test_ordinary_text_stays(text: str) -> None:
    assert clean(text) == text


def test_same_detail_same_placeholder_and_the_way_back() -> None:
    cleaned, replaced = deidentify("Mail a@b.example or c@d.example. Yes, A@B.example. Ask Brandt.",
                                   knows("Brandt")())
    assert cleaned == "Mail [Email 1] or [Email 2]. Yes, [Email 1]. Ask [Person 1]."
    assert replaced.restore("- [Person 1]: write to [Email 2], not [Email 9]") == (
        "- Brandt: write to c@d.example, not [Email 9]")


def test_text_that_never_settles_is_refused() -> None:
    def always_something(lines: list[str]) -> list[list[tuple[int, int]]]:
        return [[m.span() for m in re.finditer(r"\b[a-z]{3}\b", line)][:1] for line in lines]

    with pytest.raises(DeidentifyError, match="still found"):
        deidentify("aaa bbb ccc ddd eee fff ggg hhh iii jjj", always_something)


def test_placeholders_are_not_taken_for_names() -> None:
    assert clean("Ask Brandt about it.", "Brandt", "Person") == "Ask [Person 1] about it."


@pytest.mark.parametrize("piece", ["Meine Nummer ist 12 34, ", "a.b-c", "Anna Berta ", "1.2.3.", "x"])
def test_a_very_long_text_is_cleaned_in_reasonable_time(piece: str) -> None:
    wall_start = time.monotonic()
    begun = time.process_time()
    clean(piece * (200_000 // len(piece)))
    assert time.monotonic() - wall_start < 120  # allow shared CI hosts, still catch stalls
    assert time.process_time() - begun < 20  # it took minutes when patterns looked back without bounds


# ----- the model ------------------------------------------------------------------------

def test_a_model_that_finds_nothing_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    finder = object.__new__(LocalNameFinder)
    monkeypatch.setattr(LocalNameFinder, "_in_text", lambda self, text: [])
    with pytest.raises(DeidentifyError, match="does not work on this computer"):
        finder._self_test()


def test_a_changed_or_missing_model_file_is_refused(tmp_path, monkeypatch) -> None:
    hub = pytest.importorskip("huggingface_hub")
    wrong = tmp_path / "model"
    wrong.write_bytes(b"something else")
    monkeypatch.setattr(hub, "hf_hub_download", lambda *args, **kwargs: str(wrong))
    with pytest.raises(DeidentifyError, match="not the expected file"):
        names_module._fetch("config.json", names_module.FILES["config.json"])

    def offline(*args: object, **kwargs: object) -> str:
        raise ConnectionError("secret proxy address")

    monkeypatch.setattr(hub, "hf_hub_download", offline)
    with pytest.raises(DeidentifyError, match="could not be downloaded") as refused:
        names_module._fetch("config.json", names_module.FILES["config.json"])
    assert "secret" not in str(refused.value)


def test_word_pieces_become_whole_names() -> None:
    text = "Rachel Adeyemi's report, O'Brien, Karl-Heinz"
    at = text.index
    pieces = [(0, 3), (7, 9), (10, 12), (at("Brien"), at("Brien") + 2), (at("Heinz"), at("Heinz") + 1)]
    found = [text[a:b] for a, b in names_module._whole_names(text, pieces)]
    assert found == ["Rachel Adeyemi", "O'Brien", "Karl-Heinz"]
    text = "Anna Weber. Schönen Tag"
    pieces = [(0, 4), (5, 10), (10, 11), (12, 19)]  # the model also marked the full stop
    assert [text[a:b] for a, b in names_module._whole_names(text, pieces)] == ["Anna Weber", "Schönen"]


@pytest.mark.skipif(os.environ.get("LCA_TEST_NAME_MODEL") != "1",
                    reason="downloads 355 MB; set LCA_TEST_NAME_MODEL=1")
def test_the_real_model_on_made_up_calls() -> None:
    finder = LocalNameFinder()
    text = "\n".join([
        "Guten Morgen, hier ist Jana Wischnewski aus der Buchhaltung.", "Hallo Jana, hier ist Emre",
        "Aksoy. Haben Sie die Nummer von Frau Kaczmarek?", "Ja, das ist die 0171",
        "555 1234. Oder schreiben Sie an t punkt kaczmarek ät example punkt de.",
        "Bauer meldet sich bis Mittwoch.", "Das Budget liegt bei 45.000 Euro.",
        "thanks, this is linda from the school", "Siobhan Gallagher said the board meets in June."])
    cleaned, _ = deidentify(text, finder)
    for gone in ("Wischnewski", "Aksoy", "Kaczmarek", "kaczmarek", "0171", "555", "Bauer", "Gallagher"):
        assert gone not in cleaned, cleaned
    for kept in ("Jana", "Emre", "Buchhaltung", "Mittwoch", "45.000 Euro", "linda", "Siobhan", "June"):
        assert kept in cleaned, cleaned
    # Some speech models write no capital letters at all.
    small = "hallo von draußen hier ist silke behrendt\nich schicke den herrn lindemann\nnull eins fünf zwei drei drei vier"
    assert deidentify(small, finder)[0] == (
        "hallo von draußen hier ist silke\nich schicke den herrn [Person 1]\n[Phone 1]")
    # A very long line is read in parts, and a name at the end is still found.
    long = "Das ist ein ganz normaler Satz ohne Namen. " * 120 + "Das sagt Jana Wischnewski."
    assert "Wischnewski" not in deidentify(long, finder)[0]


# ----- OPS-103: rules measured with the privacy bench (tests/privacy_bench) ------------
# Made-up sentences of their own, not cases from the bench.

@pytest.mark.parametrize("text, expected", [
    ("Notier dir null acht neun 731-2264, bitte.", "Notier dir [Phone 1], bitte."),
    ("ring oh seven seven 912 four four eight one.", "ring [Phone 1]."),
    ("O meu é 0 9 1 dois três quatro cinco seis.", "O meu é [Phone 1]."),
    ("Handy: 0151 sechs sieben acht neun", "Handy: [Phone 1]"),
])
def test_numbers_that_mix_spoken_digits_and_digit_groups(text: str, expected: str) -> None:
    assert clean(text) == expected


@pytest.mark.parametrize("text", [
    "Das Jahr 2029 wird knapp, sagt die Nummer zwei.", "We open in 2034.", "um 15 Uhr in Raum 4",
    "three of us, 25 people and 1999 euros",
])
def test_years_times_and_amounts_stay(text: str) -> None:
    assert clean(text) == text


def test_a_year_right_after_a_word_for_a_number_is_one() -> None:
    assert clean("Meine Durchwahl ist 2031.") == "Meine Durchwahl ist [Phone 1]."


@pytest.mark.parametrize("text, expected", [
    ("It's r o s a at mailbox dot net, okay?", "It's [Email 1], okay?"),
    ("É t o z é arroba correio ponto pt.", "É [Email 1]."),
    # Without capitals a dot and a space may continue the address: the safe mistake takes "hast".
    ("e l k e ät post punkt de. hast du das?", "[Email 1] du das?"),
])
def test_an_email_address_spelled_letter_by_letter(text: str, expected: str) -> None:
    assert clean(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("Wir wohnen Am Lindenhain 12, gleich hinten.", "Wir wohnen [Address 1], gleich hinten."),
    ("ich wohne in der zollernstraße zwölf.", "ich wohne in der [Address 1]."),
    ("Send it to 40 Heron Quay, please.", "Send it to [Address 1], please."),
    ("Fica na Calçada do Moinho 8, em Tavira.", "Fica na [Address 1], em Tavira."),
    ("Moro na Rua do Sol vinte e dois.", "Moro na [Address 1]."),
])
def test_less_usual_street_names(text: str, expected: str) -> None:
    assert clean(text) == expected


@pytest.mark.parametrize("text", [
    "Am Montag 15 Uhr passt.", "Im Jahr 2030 ziehen wir um.", "Siehe Anhang 2 und die Kopfzeile.",
    "Die Firewall blockiert den Dateipfad.", "Wir landen auf Platz zwei.", "Am Ende 3 Punkte.",
])
def test_ordinary_german_that_looks_like_an_address_stays(text: str) -> None:
    assert clean(text) == text


@pytest.mark.parametrize("text, names, expected", [
    # A person found is replaced, also in a company's name: the safe mistake (review, round 4).
    ("Wir liefern an Bruno Haas GmbH. Haas hat unterschrieben.", ["Bruno Haas"],
     "Wir liefern an Bruno GmbH. Bruno hat unterschrieben."),
    ("It was Tess Monroe Ltd, and Monroe paid.", ["Tess Monroe"], "It was Tess Ltd, and Tess paid."),
    ("Thomas Müller Siemens AG", ["Thomas Müller"], "Thomas Siemens AG"),
    ("Please call Sir Smith Acme Ltd.", ["Smith"], "Please call Sir [Person 1] Acme Ltd."),
    # A word the model finds stays only if it is a known first name: a nickname is replaced
    # (the safe mistake), and so is a surname somebody is called by or one like a first name.
    ("Fipsi, hörst du mich?\nJa, hier ist Philipp Ebner.", ["Fipsi", "Philipp Ebner"],
     "[Person 1], hörst du mich?\nJa, hier ist Philipp."),
    ("Tanja ist da. Tang hat angerufen.", ["Tang"], "Tanja ist da. [Person 1] hat angerufen."),
    ("Danke Müller.", ["Müller"], "Danke [Person 1]."),
    ("Müller, sind Sie da?", ["Müller"], "[Person 1], sind Sie da?"),
    ("Ist Koch da? Konrad ist hier.", ["Koch"], "Ist [Person 1] da? Konrad ist hier."),
    ("herr müller ist bei der ag.", ["müller"], "herr [Person 1] ist bei der ag."),
    ("Please ask Schmidt and Acme Ltd.", ["Schmidt"], "Please ask [Person 1] and Acme Ltd."),
    ("Frag Herrn Müller und Siemens AG.", ["Müller"], "Frag Herrn [Person 1] und Siemens AG."),
    ("Hier ist Herr Müller Siemens AG.", ["Müller"], "Hier ist Herr [Person 1] Siemens AG."),
    ("Bitte Herrn Müller Abteilung Siemens AG informieren.", ["Müller"],
     "Bitte Herrn [Person 1] Abteilung Siemens AG informieren."),
    ("Bestellt bei Weber & Söhne GmbH.", ["Weber"], "Bestellt bei [Person 1] & Söhne GmbH."),
    # Two words without a first name: all of it may be a surname.
    ("Es war Gruber Sepp.", ["Gruber Sepp"], "Es war [Person 1]."),
])
def test_people_in_companies_and_nicknames_are_replaced(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


@pytest.mark.parametrize("text, expected", [
    # A surname with its particle after a first name, also as speech recognition splits it.
    ("Foi a Marta da Silveira, acho.", "Foi a Marta [Person 1], acho."),
    ("foi a marta da silva, acho.", "foi a marta [Person 1], acho."),
    # A cue says what comes next.
    ("Surname first, Okafor, Grace.", "Surname first, [Person 1], Grace."),
    ("Mein Name ist Wenzel.", "Mein Name ist [Person 1]."),
    ("Entregue aos cuidados de Albuquerque.", "Entregue aos cuidados de [Person 1]."),
    ("A família Tavares vem.", "A família [Person 1] vem."),
])
def test_surnames_the_model_may_miss(text: str, expected: str) -> None:
    assert clean(text) == expected


def test_a_misheard_name_and_its_correction() -> None:
    assert clean("I heard Bright.\nClose, it's Brightwell.") == "I heard [Person 1].\nClose, it's [Person 2]."
    assert clean("Ouvi Moura.\nQuase, é Moreira.") == "Ouvi [Person 1].\nQuase, é [Person 2]."


@pytest.mark.parametrize("text", [
    "Ich habe Anna Bescheid gesagt.", "Nora kommt morgen.", "Ask Laura today.", "Fast, alles fertig.",
    "Die Teams und die Tickets sind da.", "the year we open", "We met the Germans.",
    "Anna Unterlagen schicken.", "Fale com a Ana do trabalho.", "Die Details fehlen.",
    "Let us review the Options.", "Anna Hilfe holen.", "Open the Windows settings.", "Ask the Sales team.",
    "Die Unterlagen von Anna liegen da.", "Close the door, please.",
])
def test_ordinary_text_around_first_names_stays(text: str) -> None:
    assert clean(text, "Anna", "Nora", "Laura") == text


def test_a_particle_goes_with_its_surname() -> None:
    assert clean("Fale com o senhor da Rocha. O da Rocha sabe.", "Rocha") == (
        "Fale com o senhor [Person 1]. O [Person 1] sabe.")


@pytest.mark.parametrize("text", ["e " * 5000, "1 " * 3000 + "x", "a " * 3000 + "at", "null " * 2000 + "1" * 50,
                                  "1" * 5000 + "x", "1" * 5000 + " Telefon 0171 5551234", "1 " * 4000 + "euros",
                                  "Acme Ltd. " * 4000, "A-" * 80 + "x", "My surname is Müller. " * 4000])
def test_long_runs_of_letters_and_digits_stay_fast(text: str) -> None:
    start = time.process_time()
    clean(text)
    assert time.process_time() - start < 3  # 7 s before the letter run was bounded


@pytest.mark.parametrize("text, expected", [
    # Found by review (Codex, 2026-12-23): each was removed before the first round of fixes.
    ("Telefon bitte 2028.", "Telefon bitte [Phone 1]."),
    ("call me on 2028.", "call me on [Phone 1]."),
    ("Ligue 2028.", "Ligue [Phone 1]."),
    ("Meine Durchwahl ist\n2028.", "Meine Durchwahl ist\n[Phone 1]."),
    ("Telefon Nr. 2028.", "Telefon Nr. [Phone 1]."),
    ("My phone number ends in 2028.", "My phone number ends in [Phone 1]."),
    # Near a word for a phone number only "year", "Jahr" or "ano" keeps a year: the safe mistake.
    ("Call me about 2034.", "Call me about [Phone 1]."),
    # Round 3.
    ("zero 123 456–7890, bitte.", "[Phone 1], bitte."),
    ("O meu número termina em 2028.", "O meu número termina em [Phone 1]."),
    ("Die Durchwahlen gehen bis 2028.", "Die Durchwahlen gehen bis [Phone 1]."),
    ("Our address is Hauptstraße 14\nHouses nearby are empty.", "Our address is [Address 1]\nHouses nearby are empty."),
    ("Hauptstraße 14 houses our office.", "[Address 1] houses our office."),
    # Round 5: an opening quote is no apostrophe.
    ("die adresse ist 'hauptstraße 14'.", "die adresse ist '[Address 1]'."),
    ("moro na 'rua do sol 12'.", "moro na '[Address 1]'."),
    # Round 7: long words are taken whole.
    ("A" + "a" * 80 + "straße 12.", "[Address 1]."),
    ("Herr A" + "a" * 65 + ".", "Herr [Person 1]."),
    ("Geheimrat-Professor-Doktor-Johann-Christoph-Friedrich-von-Schiller-Straße 12.", "[Address 1]."),
    # Round 8: a street after a small prefix in one word.
    ("Adresse: alt-Hauptstraße 14.", "Adresse: alt-[Address 1]."),
    ("Adresse: d'Hauptstraße 14.", "Adresse: d'[Address 1]."),
    ("a at example. solutions", "[Email 1]"),
    ("Am Robert Boschring 7.", "[Address 1]."),
    ("Moro na Rua do Sol vinte e amanhã volto.", "Moro na [Address 1] e amanhã volto."),
    # "blocks" can be a verb: only German units count as a distance, the safe mistake (round 4).
    ("Wir laufen die Hauptstraße twenty blocks weiter.", "Wir laufen die [Address 1] blocks weiter."),
    ("The building at Hauptstraße 14 blocks the sunlight.", "The building at [Address 1] blocks the sunlight."),
])
def test_what_the_first_round_of_fixes_let_through(text: str, expected: str) -> None:
    assert clean(text) == expected


@pytest.mark.parametrize("text, names, expected", [
    ("My surname is Beck.", ["Beck"], "My surname is [Person 1]."),
    ("My surname is Grace.", ["Grace"], "My surname is [Person 1]."),
])
def test_a_surname_after_a_cue_even_if_it_is_a_first_name(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_many_names_in_one_line_stay_fast() -> None:
    text = "Anna Müller sagt ja. " * 2000
    start = time.process_time()
    assert "Müller" not in clean(text, "Anna Müller")
    assert time.process_time() - start < 6  # 3.4 s for _spans alone when it searched the whole line


def test_a_label_does_not_make_small_letters_count_as_capitals() -> None:
    # "[Phone 1]" has capitals; before, it let "koch" through on its line.
    assert clean("anna koch ist da\nruf 0171 5551234 an, sagt koch", "anna koch") == (
        "anna ist da\nruf [Phone 1] an, sagt anna")
    assert clean("i heard bright.\nclose, it's brightwell. or 0171 5551234.") == (
        "i heard [Person 1].\nclose, it's [Person 2]. or [Phone 1].")


def test_a_year_named_as_one_stays() -> None:
    assert clean("O número do ano é 2028?") == "O número do ano é 2028?"


@pytest.mark.parametrize("text, names, expected", [
    # Review of 2026-12-26: each of these was removed before this branch and came through on it.
    # A word that is only sometimes a first name, after an unknown one: both go.
    ("My name is Zuri Elmar.", ["Zuri Elmar"], "My name is [Person 1]."),
    ("My name is Zuri Arnold.", ["Zuri Arnold"], "My name is [Person 1]."),
    ("o meu nome é dinis miranda", ["dinis miranda"], "o meu nome é [Person 1]"),
    # The sentence goes on after the surname.
    ("My surname is Connor and I live here.", ["Connor"], "My surname is [Person 1] and I live here."),
    ("mein nachname ist arnold und ich komme aus berlin", [], "mein nachname ist [Person 1] und ich komme aus berlin"),
    ("O meu apelido é Berta e o meu nome é Pedro.", [], "O meu apelido é [Person 1] e o meu nome é Pedro."),
    ("My surname is Grace by the way.", ["Grace"], "My surname is [Person 1] by the way."),
    ("My surname is Good.", [], "My surname is [Person 1]."),
    ("My surname is Family.", [], "My surname is [Person 1]."),
    ("Mr. Family called.", [], "Mr. [Person 1] called."),
    ("Ask Family about it.", ["Family"], "Ask [Person 1] about it."),
    ("Um 15 Uhr\nFrau Dr. Seifert.", [], "Um 15 Uhr\nFrau Dr. [Person 1]."),
    ("Herr Doktor, kommen Sie?", [], "Herr Doktor, kommen Sie?"),
    # "ist" is one word, not "is" and a "t".
    ("Nachname ist Meier. Herr Meier.", [], "Nachname ist [Person 1]. Herr [Person 1]."),
    ("Nachname ist Klar.", [], "Nachname ist [Person 1]."),
])
def test_surnames_that_came_through_once(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


@pytest.mark.parametrize("text, gone", [
    # A rule must not cut a piece out of another detail and leave the rest of it.
    ("Am Handy 912 345 678", "912 345 678"),
    ("one two three four five six\nGreen Park.", "one two five six"),
    ("one two three ... four five six 7890123", "one two three 7890123"),
    ("eins zwei drei ... vier fünf sechs 7890123", "eins zwei drei 7890123"),
    ("123 456 7\nm at example dot org", "123 456 7 example"),
    ("M-A-Y E R\nj at example dot org", "M-A-Y E R example"),
    ("m-a-y e r\nj at example dot org", "m-a-y e r example"),
    ("Email me at my work dot dev at example mail dot org", "work example mail"),
    ("Look at the site dot dev.com/private", "dev com private"),
    ("Look at our new dot me.com/alice", "com alice"),
    ("1200-195 Lisboa\nHandy 9 3125", "9 3125"),
    ("Ja, k l a r@example mail dot app", "k l a r example mail app"),
    ("My extension last year was 2028.", "2028"), ("Die Durchwahl für dieses Jahr ist 2028.", "2028"),
    ("An der Alten Deichtwiete 3.", "Alten Deichtwiete 3"), ("am alten holztwiete 7", "alten holztwiete 7"),
    ("Am Roten Mühlengraben 3, 12345 Berlin", "Roten Mühlengraben 3 12345 Berlin"),
    ("Am Alten Nordseedeich 3, 12345 Berlin", "Alten Nordseedeich 3 12345 Berlin"),
])
def test_a_detail_goes_as_a_whole(text: str, gone: str) -> None:
    left = re.findall(r"\w+", re.sub(r"\[\w+ \d+\]", " ", clean(text)))
    assert not set(re.findall(r"\w+", gone)) & set(left), left


def test_what_is_left_beside_a_number_comes_back_with_it() -> None:
    text = "Phone 5551234—123. Phone 5551234—456."
    cleaned, replaced = deidentify(text, knows()())
    assert cleaned == "Phone [Phone 1]. Phone [Phone 2]."
    assert replaced.restore(cleaned) == text
    assert clean("[Phone 1] 42") == "[Phone 1] 42"  # said or typed like that, nothing was taken
    assert clean("1234567" + "—1" * 150) == "[Phone 1]"


def test_a_surname_cue_and_a_long_word_stay_fast() -> None:
    start = time.process_time()
    clean("surname " + "is" * 8000 + " 1")
    clean("surname " + "is " * 8000 + " 1")
    assert time.process_time() - start < 3


@pytest.mark.parametrize("text, names, expected", [
    # Second review of 2026-12-26.
    ("Rosenhang 12, 12345 Berlin", [], "[Address 1], [Address 2]"),
    ("Vila Nova de Gaia Rua de São João da Ponte 12", [], "[Address 1] [Address 2]"),
    ("n'avenida da liberdade 24", [], "n'[Address 1]"),
    ("My surname is\nAllison. Allison called.", ["Allison"], "My surname is\n[Person 1]. [Person 1] called."),
    ("My name is Zuri Siobhan.", ["Zuri Siobhan"], "My name is [Person 1]."),
    ("[Mr. Brown]: Hello", [], "[Mr. [Person 1]]: Hello"),
    ("my surname is b e c k\nHauptstraße 12", [], "my surname is [Spelling 1]\n[Address 1]"),
    ("My direct dial number last year was 2028.", [], "My direct dial number last year was [Phone 1]."),
    ("My number last year was 2028.", [], "My number last year was [Phone 1]."),
    ("Meine Büronummer letztes Jahr war 2028.", [], "Meine Büronummer letztes Jahr war [Phone 1]."),
    ("Ref A42—5551234. Ref A43—5551234.", [], "Ref A42—[Phone 1]. Ref A43—[Phone 1]."),
    ("Phone 1234567—42. 7 euros.", [], "Phone [Phone 1]. 7 euros."),
    # Two people, not a first name and a surname.
    ("Anna und Peter. Peter ruft an.", [], "Anna und Peter. Peter ruft an."),
    ("Ana e Pedro. Pedro vem.", [], "Ana e Pedro. Pedro vem."),
    ("Anna und Peter und Maria und Thomas und Eva und Lisa und Paul und Lukas und Max.", [],
     "Anna und Peter und Maria und Thomas und Eva und Lisa und Paul und Lukas und Max."),
])
def test_what_the_second_review_found(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_a_name_after_an_apostrophe_has_its_capital_for_the_model() -> None:
    assert names_module.with_capitals("o'connor called") == "O'Connor Called"


def test_many_different_surnames_stay_fast() -> None:
    start = time.process_time()
    assert "Winter" not in clean("\n".join(f"Surname: Winter{i}." for i in range(2000)))
    assert time.process_time() - start < 4  # 11 s when every line built its own expression


@pytest.mark.parametrize("text, names, expected", [
    # Third review of 2026-12-26. A rarer first name alone can be the surname.
    ("My name is John\nAllison.", ["Allison"], "My name is John\n[Person 1]."),
    ("Allison is my surname.", ["Allison"], "[Person 1] is my surname."),
    ("Claire Ashdown is here. Ask Claire.", ["Claire Ashdown", "Claire"], "Claire is here. Ask Claire."),
    ("Matias João, apelido primeiro.", ["Matias João"], "[Person 1], apelido primeiro."),
    ("My work number this year: 2028. Call me there.", [], "My work number this year: [Phone 1]. Call me there."),
    ("In der Alten Mühlbrücke 7", [], "[Address 1]"),
    ("Call 5551234 10am is fine.", [], "Call [Phone 1] 10am is fine."),
    # Names and places after "and" or "from" are not the speaker's surname.
    ("My name is Anna and Peter\nwill join us later. Peter is here.", [],
     "My name is Anna and Peter\nwill join us later. Peter is here."),
    ("My name is Anna from Berlin. Berlin is in Germany.", [], "My name is Anna from Berlin. Berlin is in Germany."),
    ("Ich heiße Anna und Peter und Maria und Thomas und Eva und Lisa und Paul und Lukas und Max.", [],
     "Ich heiße Anna und Peter und Maria und Thomas und Eva und Lisa und Paul und Lukas und Max."),
    ("Anna von " * 8 + "Anna.", [], "Anna von " * 8 + "Anna."),
])
def test_what_the_third_review_found(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_a_department_after_a_name_can_be_filled_in_again() -> None:
    for text in ("eu sou a ana da contabilidade", "Ana da Contabilidade. A Contabilidade ajuda.", "Ana da Cruz Vermelha."):
        cleaned, replaced = deidentify(text, knows()())
        assert "ontabil" not in cleaned and "Cruz" not in cleaned
        assert replaced.restore(cleaned) == text


@pytest.mark.parametrize("text, names, expected", [
    # Fourth review of 2026-12-26.
    ("hauptstraße 12\nherr Elmar Koch", ["Elmar Koch"], "[Address 1]\nherr [Person 1]"),
    ("O meu apelido é Seifert Im Holzhain 14, Lisboa", [], "O meu apelido é [Person 1] [Address 1], Lisboa"),
    ("my surname is b e c k\nClaire, thanks.", ["Claire"], "my surname is [Spelling 1]\n[Person 1], thanks."),
    ("My name is Zuri Allison and my manager is Allison Jones.", ["Zuri Allison", "Allison Jones"],
     "My name is [Person 1] and my manager is Allison."),
    ("My office number for the rest of the year is 2028.", [], "My office number for the rest of the year is [Phone 1]."),
    ("O meu número para o resto do ano é 2028.", [], "O meu número para o resto do ano é [Phone 1]."),
    ("Ich habe Anna das Geld geschickt.", [], "Ich habe Anna das Geld geschickt."),
    ("Gib Anna das Buch. Das Buch ist neu.", [], "Gib Anna das Buch. Das Buch ist neu."),
    ("Ich bringe Anna zur Arbeit.", [], "Ich bringe Anna zur Arbeit."),
    ("Ana do Porto. Vou ao Porto.", [], "Ana do Porto. Vou ao Porto."),
    ("My name is Anna not Emma. Emma is away.", [], "My name is Anna not Emma. Emma is away."),
    ("My name is Anna Smith with Acme. Acme will call.", ["Anna Smith"],
     "My name is Anna with Acme. Acme will call."),
    ("Call me at 5551234 — 10:30 is fine.", [], "Call me at [Phone 1] — 10:30 is fine."),
    ("Phone one two three four five six seven. 10:30 is fine.", [], "Phone [Phone 1]. 10:30 is fine."),
])
def test_what_the_fourth_review_found(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_a_name_known_only_by_the_address_beside_it() -> None:
    def only_with_the_street(lines: list[str]) -> list[list[tuple[int, int]]]:
        return [[m.span() for m in re.finditer("Correia", line)] if "Flores" in line else [] for line in lines]

    text = "Olá,\nrua azul 5 e 0171 5551234.\nLigue para Correia na Alameda das Flores 12, Correia!\nCorreia?"
    assert deidentify(text, only_with_the_street)[0] == (
        "Olá,\nrua azul 5 e [Phone 1].\nLigue para [Person 1] na [Address 1], [Person 1]!\n[Person 1]?")


@pytest.mark.parametrize("text, names, expected", [
    # Fifth review.
    ("His work number for the rest of the year is 2028.", [], "His work number for the rest of the year is [Phone 1]."),
    ("Ihre Nummer für den Rest des Jahres ist 2028.", [], "Ihre Nummer für den Rest des Jahres ist [Phone 1]."),
    ("my name is anna but emma\nwill call. emma is here.", ["anna", "emma"],
     "my name is anna but emma\nwill call. emma is here."),
    ("my name is anna please call. please call tomorrow.", [], "my name is anna please call. please call tomorrow."),
    ("my name is anna seifert please call", ["anna seifert"], "my name is anna please call"),
    ("Ruf mich unter 5551234 um 10 Uhr an. Ruf mich unter 5551234 um 11 Uhr an.", [],
     "Ruf mich unter [Phone 1] um 10 Uhr an. Ruf mich unter [Phone 1] um 11 Uhr an."),
    ("Ruf mich unter 5551234 um acht Uhr an.", [], "Ruf mich unter [Phone 1] um acht Uhr an."),
    ("Call me at 5551234 — 10 am is fine.", [], "Call me at [Phone 1] — 10 am is fine."),
    ("Phone one two three four five six seven. 10 am is fine.", [], "Phone [Phone 1]. 10 am is fine."),
    ("null acht neun 55 51 12 am besten abends", [], "[Phone 1] am besten abends"),
    ("null acht neun sieben vier drei eins am Montag", [], "[Phone 1] am Montag"),
    ("Phone 1234567. 42 euros.", [], "Phone [Phone 1]. 42 euros."),  # came through before, too
])
def test_what_the_fifth_review_found(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


def test_a_name_known_only_while_the_street_stands_and_the_number_is_gone() -> None:
    def only_beside_a_street(lines: list[str]) -> list[list[tuple[int, int]]]:
        text = "\n".join(lines)
        known = "Bairro Alto" in text and "912345678" not in text
        return [[m.span() for m in re.finditer("Correia", line)] if known else [] for line in lines]

    for end in ("Alto. Telefone 912345678.", "Alto.\n912345678."):
        text = "Olá 0171 5551234.\nLigue para Correia no Bairro " + end
        assert deidentify(text, only_beside_a_street)[0] == (
            "Olá [Phone 1].\nLigue para [Person 1] no [Address 1]" + end[4:].replace("912345678", "[Phone 2]"))


@pytest.mark.parametrize("text, names, expected", [
    # Sixth review.
    ("The reception number for the rest of the year is 2028.", [], "The reception number for the rest of the year is [Phone 1]."),
    ("Die Nummer für den Rest des Jahres ist 2028.", [], "Die Nummer für den Rest des Jahres ist [Phone 1]."),
    ("I'll take care of Anna tomorrow. Tomorrow is fine.", [], "I'll take care of Anna tomorrow. Tomorrow is fine."),
    ("Please take care of the invoice.", [], "Please take care of the invoice."),
    ("Please pay attention to this.", [], "Please pay attention to this."),
    ("my name is anna do you\nknow me", [], "my name is anna do you\nknow me"),
    ("My name is Anna You can\ncall me. You have my number.", [], "My name is Anna You can\ncall me. You have my number."),
    ("My name is Anna Smith I'm calling\ntomorrow. I'm busy.", ["Anna Smith"],
     "My name is Anna I'm calling\ntomorrow. I'm busy."),
    ("Ruf mich unter 5551234 um 8 an.", [], "Ruf mich unter [Phone 1] um 8 an."),
    ("Ruf mich unter 5551234 um acht an. Ruf mich unter 5551234 um neun an.", [],
     "Ruf mich unter [Phone 1] um acht an. Ruf mich unter [Phone 1] um neun an."),
    ("Call me at 5551234 — 10 am sounds good.", [], "Call me at [Phone 1] — 10 am sounds good."),
    ("Liga 912 345 um dois três.", [], "Liga [Phone 1]."),  # one, two, three
    ("The surname is missing.", [], "The surname is missing."),
])
def test_what_the_sixth_review_found(text: str, names: list[str], expected: str) -> None:
    assert clean(text, *names) == expected


@pytest.mark.parametrize("text", [
    "o meu nome é ana da contabilidade. a contabilidade vai ligar.", "o meu nome é ana do porto. vou ao porto.",
    "My name is Anna Marketing. Marketing will call.",
])
def test_what_only_a_rule_takes_for_a_surname_can_be_filled_in_again(text: str) -> None:
    cleaned, replaced = deidentify(text, knows()())
    assert replaced.restore(cleaned) == text


def test_a_name_known_only_as_the_first_rules_leave_the_text() -> None:
    def only_then(lines: list[str]) -> list[list[tuple[int, int]]]:
        text = "\n".join(lines)
        known = "Bairro Alto" in text and "912345678" not in text and "Rua Azul" not in text
        return [[m.span() for m in re.finditer("Correia", line)] if known else [] for line in lines]

    text = "Ligue para Correia no Bairro Alto. Telefone: 912345678.\nRua Azul 12."
    assert deidentify(text, only_then)[0] == (
        "Ligue para [Person 1] no [Address 1]. Telefone: [Phone 1].\n[Address 2].")
