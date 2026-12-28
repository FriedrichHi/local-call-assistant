"""Evaluation only. Keep this file and its generated calls out of filter tuning and review."""

from collections.abc import Iterator

from .corpus import Call, generate

_ROWS = {
    "de": (
        "Luisa|Waldner|Walt ner|Lulu|Erika Faust GmbH|Aachen|Eulenrain 21|Planung",
        "Deniz|Schönfeld|schön fällt|Deni|Karl Mai KG|Dresden|Flinkgasse 4|Montage",
        "Oskar|Neubert|Neu Bert|Ossi|Paula Specht AG|Hagen|Goldstauballee 31|Beratung",
        "Hanna|Dreher|Dreh er|Hanni|Meyer & Winter OHG|Trier|Kleeplatz 7|Verwaltung",
    ),
    "en": (
        "Nathan|Howell|How well|Nate|Ellen Gray Ltd|Derby|61 Cedar Way|design",
        "Elizabeth|Steele|Steal|Liz|Bailey Fox Inc|Chester|37 Finch Walk|billing",
        "Dominic|Fowler|Foul her|Dom|Clark and Lee Ltd|Preston|51 Ginger Court|finance",
        "Isabelle|Hughes|Hues|Izzy|Lily Brooks PLC|Dover|4 Topaz Row|engineering",
    ),
    "pt": (
        "Leonor|Carvalho|Car valho|Nonô|Tomás Reis Lda|Leiria|Rua da Nuvem 14|expedição",
        "Manuel|Loureiro|Louro euro|Manel|Carlos Lopes SA|Coimbra|Calçada do Sul 44|manutenção",
        "Margarida|Pimenta|Pim menta|Guida|Vera Pinto Lda|Sintra|Beco da Gota 8|comunicação",
        "Rodrigo|Matos|Ma tos|Digo|Silva e Dias Lda|Lagos|Largo dos Corais 52|direção",
    ),
}
_COMPOUNDS = ("Straßenbauamt", "Hausnummernschild", "Kaufvertragsentwurf", "Reisekostenabrechnung")
_SCRIPTS = {
    "de": (
        "Die Lieferung ist da.\nHat {first} {surname} sie angenommen?\nJa, um zwölf.",
        "Ich suche {nickname}.\nVersuch es bei {company} in {place}.",
        "Hier steht nur {asr}.\nDas ist der Nachname unserer Vertretung.",
        "Und die Unterschrift?\n{spelling}, also {surname}.",
        "Schick mir den Zugang.\nNimm {link} oder frag {first} in der Abteilung {role}.",
        "Ist die Leitung frei?\nProbier {phone}, sonst {spoken}.",
        "Ich rufe zurück.\nDann bitte {broken} wählen, danke.",
        "Der Anhang fehlt.\nBitte nochmal an {dictated} senden.",
        "Wer bekommt die Einladung?\n{surname} unter {letters}, mich unter {email}.",
        "Stimmt die Anschrift noch?\nSeit Mai gilt {address}.",
        "Was fehlt im Bericht?\n{compound} und der Betrag von {amount}.",
        "Gilt das ab {date}?\nDas entscheidet die Firma {company}.",
    ),
    "en": (
        "I've booked a table.\nUnder {surname} for two?\nThat's right.",
        "It's {nickname} here.\nAre you still with {company} in {place}?",
        "Who left early?\nThe badge read {first} {asr}.",
        "Was that the family name?\nYes, {spelling}, as in {surname}.",
        "The calendar is private.\nTry my direct link {link} instead.",
        "Lost your contact again.\nSave {phone} as home and {spoken} as work.",
        "Did the line drop?\nDial {broken} and ask for {first}.",
        "I've got the photos.\nForward them to {dictated} tonight.",
        "Did you change emails?\nFrom {letters} to {email} last week.",
        "Can the driver leave it outside?\nYes, at {address} before lunch.",
        "What did {role} quote?\n{amount} for delivery on {date}.",
        "Did {company} approve it?\nAsk {first} {surname} directly.",
    ),
    "pt": (
        "Já reservei a sala.\nFicou em nome de {first} {surname}?",
        "Fala {nickname}.\nAinda estás na empresa {company} em {place}?",
        "Não percebi o apelido.\nNa chamada soou a {asr}.",
        "Como se escreve?\n{spelling}, como em {surname}.",
        "Já posso entrar?\nAbre a minha página em {link}.",
        "O fixo mudou?\nSim, é {phone}, o outro continua {spoken}.",
        "A chamada caiu.\nLigue de novo para {broken}, se puder.",
        "Recebeste a ata?\nAinda não, manda para {dictated}.",
        "O email voltou.\nTroca {letters} por {email} na lista.",
        "O estafeta já saiu?\nSim, vai a caminho de {address}.",
        "E o orçamento de {role}?\nSão {amount} a partir de {date}.",
        "A empresa {company} aceita?\nFalta a assinatura de {surname}.",
    ),
    "mixed": (
        "Die Liste ist weg.\nDid {first} {surname} make a copy for {company}?",
        "Who's next?\nA pessoa de {role}, de apelido {asr}.",
        "Sabes escrever o apelido?\nJa, {spelling}, wie am Telefon.",
        "Need my details?\nJa, wohin genau?\nTry {address} or email {email}.",
        "Schick mir bitte den Link.\nAqui vai, {link}. Pergunta por {nickname}.",
        "Ligaste ontem?\nYes, I tried {spoken} and {broken}.",
        "The form bounced.\nPodes reenviar para {dictated} ou {letters}?",
        "É para traduzir?\nNur {compound}, den Ort {place} lassen wir so.",
    ),
}


def calls() -> Iterator[Call]:
    return generate(_SCRIPTS, _ROWS, _COMPOUNDS, 5000)
