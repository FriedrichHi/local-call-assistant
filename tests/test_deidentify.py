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
    begun = time.monotonic()
    clean(piece * (200_000 // len(piece)))
    assert time.monotonic() - begun < 20  # it took minutes when patterns looked back without bounds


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
