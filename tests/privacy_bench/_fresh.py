"""Independent, hand-written calls. Blank lines separate calls, single breaks are ASR cuts."""

import re
from collections.abc import Iterator

from .corpus import KEEP, REMOVE, WORD, Call, Span

_CONTROLS = {*KEEP, "department", "time", "product", "order"}
_DETAIL = re.compile(r"\[(\w+) ([^\[\]]+)\]")


def _call(language: str, index: int, annotated: str) -> Call:
    """Strip inline labels while preserving offsets across segment breaks."""
    spans = []
    text = ""
    cursor = 0

    def ordinary(fragment: str) -> None:
        if "[" in fragment or "]" in fragment:
            raise ValueError("Malformed fresh annotation")
        for word in WORD.finditer(fragment):
            spans.append(Span("ordinary", len(text) + word.start(), len(text) + word.end(), False))

    for match in _DETAIL.finditer(annotated):
        fragment = annotated[cursor:match.start()]
        ordinary(fragment)
        text += fragment
        kind, value = match.groups()
        if kind not in REMOVE and kind not in _CONTROLS:
            raise ValueError("Unknown fresh annotation")
        spans.append(Span(REMOVE.get(kind, kind), len(text), len(text) + len(value), kind in REMOVE))
        text += value
        cursor = match.end()
    ordinary(annotated[cursor:])
    text += annotated[cursor:]
    return Call(language, f"fresh-{language}-{index:02}", text, tuple(spans))


def calls() -> Iterator[Call]:
    for language, block in (("de", _DE), ("en", _EN), ("pt", _PT), ("mixed", _MIXED)):
        for index, annotated in enumerate(block.strip().split("\n\n"), 1):
            yield _call(language, index, annotated)


# Full dialling numbers use Bundesnetzagentur, Ofcom, NANPA and Arcep fiction ranges.
_DE = """
Ich steh mit den Blumen unten bei [first Wiebke] [surname Brunnkötter].
Am [address Kranichbogen 73b]?
Ja, und da summt bloß was.
Dann wähl mal [phone 040 66969 837], die macht dir hinten auf.

wer hat eigentlich den
schlüssel vom chorraum noch
[first falko] und [first gesine] die proben bis [time viertel vor neun]

Frau [surname Tüllner], ich hab das Knacken mal aufgenommen.
Können Sie das an [email geraeusch@radnabe.example.org]
schicken mit der Auftragsnummer [order 68147] im Betreff?

nee [surname kleifert] hab ich verstanden
[surname greifert] mit g wie gustav
und die durchwahl wäre [phone sechs acht drei]

Von [company Flockenwerft] soll jemand kommen wegen der Markise.
Die haben noch den Laden in [place Gera] drin
dabei sind wir seit [year 2017] im [address Pfirsichhof 96].

sag deiner mutter sie kann ab [time halb fünf] die [phone null vier null sechs sechs
neun sechs neun vier zwo acht] anrufen
da ist dann auch [first otmar] wieder da

Wo krieg ich jetzt die Startkarte her?
auf [link laufpost.example.net/nacht] ganz runterscrollen
Da steht noch [date letzter Samstag im September], das stimmt schon.

Ich buch uns mal als Familie [surname Fennbroich] ein.
Auch den Kleinen?
ja klar [first silas] schläft doch jetzt
im eigenen Bett.

die abrechnung will beide kassenbons
dann mach ein foto für [first hedda] [surname morsbach] und schicks an
[email bon punkt west ät kassenfuchs punkt example punkt org]

Haben Sie den Riss selbst gesehen, Herr [surname Plenker]?
Ja, vom [address Kupferdistelweg 84] aus, direkt
überm Fenster von [surname Dörnhoff].
Da schicken wir die [department Bauaufsicht] hin.

ist das jetzt die [product rk 7642] mit akku
nee für [amount 186 euro] ist nur das gehäuse dabei
frag mal bei [company drehfink]

Ich krieg immer besetzt bei der [department Dispo].
Probier um [time 16:48] [phone 0221 4710 692]
und wenn du da wieder
rausfliegst, frag nach dem [role Schichtleiter].

Auf dem Stein soll stehen [first Rike] [surname Tannweß].
ich buchstabier lieber
[spelling t a n n w e eszett]
Geburtsjahr [year 1947], richtig?

bei uns fehlt das pedalkabel
wo ist denn der proberaum
[address am schiefersteg hundertdrei] bei [surname weidkamm] klingeln
ich lass es euch runter

Wir haben für den [date 6. Februar] zwei Plätze im Bus.
Die Bestätigung ging aber an [email touren+alt@seilspur.example.com].
ach mist die liest bei [company Seilspur] keiner mehr

hörst du mich
ja jetzt
[phone null sechs neun neun null null
null neun sieben drei eins] da meldet sich der laden von [first elmar]
sag du kommst von [surname kropfner]

Nein, nicht [first Norwin], sondern [first Henrike] holt die beiden ab.
Dann sag ich der [role Erzieherin] Bescheid.
Hat sie den roten Sitz?

Ich hab hier eine Retoure für [surname Niebrock].
Lieferschein [order 9726]?
genau und bei der adresse fehlt die etage
[address Leinpfadkehre 58, dritter Stock links].

das war irgendwas mit film
[email f i l m unterstrich p ät lichtlot punkt example punkt net]
dahin will herr [surname sülzbach] das rohmaterial

Wo landet man denn mit dem Würfelcode?
Auf [link https://topfzeit.example.org/kurs?ort=sued].
Ach, da steht [first Frauke] [surname Gernau] noch als [role Kursleiterin] drin.

wir müssen dem [surname bornwick] die palette wiederbringen
der sitzt jetzt im [address möhreneck 67]
ruf vorher durch [phone 089 99998 254] sonst ist zu

Das Geld für die Hütte ist angekommen.
Von [first Joris] und [first Fenja] zusammen?
Nee, die [amount 328,40 Euro] sind nur für [date Pfingsten].

kann der herr doktor [surname knöppel] heute noch draufschauen
ich geb ihnen die [department radiologie] intern [phone 753]
bleiben sie kurz dran

Ich hab die Noten in der Bahn liegen lassen
zwischen [place Celle] und [place Uelzen].
füll bei [link fundfach.example.com/zug] das ding aus
Als Kontakt kannst du [email geige@triohaus.example.net] nehmen.

hier ist [first hinnerk] [surname bültemann] wegen dem
wasserschaden in der [address funkenwebergasse 237a]
unten läufts schon in die garage

Wie heißt die vom [department Holzeinkauf] noch?
[surname Kessring].
[surname Kesselring]?
Nein, [spelling K E S S R I N G]. Ich stell dich mal durch.

ich brauch die reifengröße bis [time kurz nach zwölf]
[phone 040 sechs sechs neun sechs neun 572] ist die werkstatt
frag nach [first gundula]

Das Päckchen für die Oma ist zurück.
Hattest du [address Im Eulenmoos 482, 41763] geschrieben?
ach die postleitzahl
Die lass ich mir von Frau [surname Rietkamp] noch mal geben.

Was steht unter der Lasche?
[product ZL-3806-C], und dann so ein Pfeil.
Das ist die alte Charge aus [year 2014].
Schick das an [email tausch@falzwerk.example.org].

wenn [first golo] und [first alva] den hänger nehmen
wie kommt dann der schrank nach [place hameln]
den zerlegen wir doch

Herr [surname Sandvölk] hat eben vom Hof aus
angerufen, auf [phone +49 221 4710 386] geht er wieder ran.
Bis wann?
bis [time dreiviertel acht] höchstens

hast du die bilder von der taufe
die lädt [first eloise] [surname rammert] gerade hoch
unter [link wolke punkt zinnbild punkt example punkt org schrägstrich fest]

Die [role Hausmeisterin] meinte, ich soll
wegen der Mülltonnen bei [company Tonnenklee] anrufen.
Da reicht 'ne Mail an [email hof.drei@tonnenklee.example.com]
mit [address Birkenlot 47c] oben drüber.

der zug bummelt schon wieder
kannst du bei [surname drohmann] den tisch auf [time zwanzig nach acht] schieben
[phone null drei null zwo drei eins zwo fünf acht sechs vier]
warte ich such was zum schreiben

Sie hatten mir [amount 74,80 Euro] abgezogen.
ja für die Leihe vom [date 28. Januar]
Auf dem Beleg steht aber [first Imke] [surname Stöberlin], das bin ich gar nicht.

Da ist hinten noch 'ne Nummer auf der Karte.
[phone 069 90009
462], Nebenstelle [phone 831].
Gut, dann muss ich morgen nicht extra nach [place Hanau].

ich bring die kleine erst zur [role logopädin]
und [first enno] macht mit [first lotti] schon mal den teig
lasst mir was übrig

Würden Sie den Kostenvoranschlag an
[email ausbau minus ost ät werkspan punkt example punkt org] schicken?
zu Händen von Herrn [surname Friemelt]
Genau, der ist im [department Innenausbau].

Der Briefkasten am [address Moorwindenplatz 76] klemmt.
Hat [surname Gutbrodt] den Ersatzschlüssel noch?
ja aber nur bis [date donnerstag]
Dann fahr ich jetzt gleich hin.

das kennwort fürs wlan
klebt unterm router [first ansgar]
nee ich brauch die anleitung
[link hilfe punkt funkfeder punkt example punkt net schrägstrich start]

War das die [order 31857] mit den langen Schrauben?
Moment, im System ist das ein Auftrag von [company Blechdrossel].
da steht ein [first Levin] [surname Hollschuh]
mit [phone 089 99998 643] als Rückruf.

Bei der Lesung fehlt noch dein Nachname.
[surname Schlüterding], wie man's spricht.
Ach, ich schick dir das Plakat einfach an
[email kultur@wortdock.example.net], dann guckst du selbst.

wer kann am [date sonntag] früh zum stall
[first tatjana] oder [first veit] einer von beiden
der schmied kommt aus [place speyer]

Ich steh am alten Eingang, wo seid ihr?
wir sind umgezogen in den [address Wolkengang 114]
bei [surname Pennersbusch] im Hof durch
und dann am Kiosk links.

meine schwester ist grad im flieger
wenn was ist [time ab vier] [phone 0221
4710 neun fünf sieben] das ist ihr [role nachbar]
der hat auch einen schlüssel

Die [department Lohnbuchhaltung] kennt nur den Doppelnamen.
Ja, früher [surname Weckert-Luhn], inzwischen bloß [surname Luhn].
Dann ändern wir auch die Mail?
Die bleibt [email wl@kerbhain.example.com].

Hat das mit dem Antrag geklappt?
ich komm bis [link https://antrag.torflicht.example.net/neu]
und dann dreht sich das Rad.
Schick Frau [surname Liepgans] mal ein Bildschirmfoto.

der koffer hört auf den namen [surname quastel]
wie bitte
[spelling q u a s t e l]
da hängt noch so ein bändchen aus [place meran] dran

Kannst du für [first Roswitha] [surname Nesselroth] einspringen?
Für die Führung um [time 13:45]?
ja am [address drosselkai 62]
Die Gruppe wartet direkt am Wasser.

ich hab den pfandbon noch in der hosentasche
[amount neun euro sechzig] oder
nee der war von [first edda] und [first tilo]

Darf ich Sie an die [department Schnittraumplanung] weitergeben?
wenn wir wieder getrennt werden
wählen Sie [phone 040/66969-281] und sagen Sie
Herr [surname Klevenkamp] wartet auf den Ton.

Eine Karte für die Premiere bitte auf [first Dörte] [surname Ruhwinkel].
Die geht als Datei raus, ja?
An [email d o e punkt r ät sitzplan punkt example punkt org].
Prima.

die hebebühne aus [year 2011] ist hin
dann storniere bitte die [order 80634] bei [company hubameise]
die teile passen sonst nirgends

Ich hör dich ganz schlecht, bist du im Keller?
ja bei [surname schmiedhorn] wegen dem zähler
[address Kreuzspulenweg 89], richtig?
Genau, ruf hier unten auf [phone 030 23125 746] zurück.

Kann der [role Tontechniker] die Spur einzeln kriegen?
[link mixbox.example.com/s/glasblau] geht noch bis
[date Ende November].
ach das reicht dicke

im ferienpass steht [surname lehmfeld]
das kind heißt aber [surname lehnfeld] mit n
ich sag das nachher [first korbinian] wenn er die listen holt

Das alte Rad von [first Grit] steht noch bei mir.
[amount 537 Euro] wolltest du?
Ja, Abholung [address An der Windharfe 57]
und bitte kurz über [email speiche@rollgras.example.org] anmelden.

da geht nur der automat dran
ja du musst nach der ansage [phone acht sieben vier] drücken
dann kommt [surname müllwitz] vom [department paketversand]

Die [product FP 9268] kommt erst im Herbst.
Oh, wir haben den Einbau in [place Jena] schon für
[date Ende Juli] zugesagt.
dann frag ich [first Swantje] und [first Knut] noch mal

Ich würd die Urkunde gern nachschicken, Frau [surname Dürrwangen].
Ich wohn jetzt [address Zwirbelstieg 128a], Hinterhaus.
und wenn der bote wieder niemanden antrifft
[phone 069 90009 873], das ist mein Büro.
"""

_EN = """
Hey, the bass player's stuck outside [address 86 Juniper Spool Mews].
Do you see a buzzer for [surname Crayling]?
It's painted over.
Okay, ring [phone 0113 496 0831]. I'll come down with [first Iggy].

did [first nadine] and [first clive] leave the paddles
in the van or do i need to swing by the boathouse

Could I get a copy of the lease from [year 2013]?
It'll be under [first Blythe] [surname Wrenford].
oh that far back you want [department archives]
Try [email leases@bricktern.example.net].

no the sticker says [product gx 8716]
on the bit that slides out
that explains it you need the wide one
let me get [surname trellow] on extension [phone four nine two]

We've had a cancellation for [date March 29th].
Can you hold it till I talk to my [role supervisor]?
Only till [time 2:25]. [phone 312-555-0186] comes straight to me.

Did you put the dog down as [surname McRindle]?
[surname MacRindle], actually.
[spelling M A C R I N D L E].
right I'll fix his tag

i can't get the video to play on my phone
Try [link https://reelpad.example.com/v/ice-melt] on the laptop, [first Odette].

the ice maker is doing it again
right this is [first curtis] [surname ashcombe] over on
[address ninety seven grebe hollow drive] is that right
yeah you were here in [date december]

We're short a set of whites for [first Kelsey].
what size
Hang on, I've got the order open. It's [order 43198].
Could you email that to [email kit.room@wicketloom.example.org]?

that's the alarm in the background
you can reach the night [role porter] on [phone oh one one three
four nine six oh four two seven]
he knows where the panel is

I've still got [amount £63.75] left in the pot.
Was that after you paid [first Hugo] and [first Jasmine]?
Before. Oh, that's going to be tight.

Ms [surname Pearnhill] wants the proofs by bike.
To the flat?
no to [company Ink Kettle]
[address Unit 183, Teasel Lock Yard] by the canal.
Get a signature this time.

can you read me the email off the chalkboard
[email brew dash lab at oatbell dot example dot com]
that goes to the [department tasting room] not the office

It's the one [first Wesley] [surname Knapwell] did
for the fair in [place Exeter].
Is there a recording?
[link bandstand.example.org/live/fair] should take you there.

my uncle has gone out without his keys
Can you try [phone (503) 555-0148] and ask for [surname Glennoch]?
he's got a spare under the stairs

you coming through [place duluth] tonight
depends if [first orson] can get off at [time six thirty]
tell [first effie] to go ahead and eat

Someone's parked across my drive at [address 168 Bluecap Rise].
Is that near Dr [surname Mellwick]'s office?
yeah same block
Can we call you on [phone 206 555
0173] when the truck gets there?
Please do.

i'm after the wool in the window
The blue? Send [first Noreen] a photo at
[email n double o at skeinnest dot example dot net].
She'll know which dye lot.

they've got me down twice on the rota
what name am i looking for
[surname swiftmere] with an e on the end
try the [department bakery] tab

Hey, did we budget for customs?
[amount $284.96] on the crate from [place Tacoma].
forward the receipt to [email dock-fees@palletjay.example.com] before i forget

Not [first Melvin] but [first Rhoda]. She's the one who actually
saw the fox come up on the porch.

im at the motel on [address copper acorn parkway number 268]
if the bus is late call [phone four one five five five five oh one nine four]
ill wait up

Can I speak to [first Dionne] [surname Hartgrove]?
She's in a fitting.
okay could you tell her that [order 76531] shipped
and the tracking's at [link https://sailcrate.example.net/t/jade]?

You sound miles away, Mr [surname Broxley].
I'm in the lift. Give it till [time 11:55]
[phone 0113 496 0724] is the desk upstairs.

do you remember that winter in [year 1996]
when [first cedric] and [first bonnie] tried to tow the piano
oh my god the stairs

The [role appraiser] didn't sign the bottom.
oh it's on the back under [surname Fewtrell]
Can you scan both sides to [email intake@harpstone.example.org]?

the new badge wont open the bike cage
get [department facilities] on [phone six two nine]
and say [first delia] [surname pettinshaw] already cleared it

Which entrance for the auditions?
[address 79 Saltfinch Parade], under the clock.
I thought [company Thistle Stage] moved to [place Norwich].
That's just the costume shop.

Is that [surname Dunridge] like on the invoice?
No, [surname Tunridge]. That's why the bank kicked it back.
can you spell it
[spelling t u n r i d g e]

the survey keeps asking for a receipt
did you go through [link returns dot plumcart dot example dot org slash poll]
yeah and i put in order [order 24863] twice

I just need a place to send the deposit, [first Garnet].
Use my work email, [email g.moth+rent@loomden.example.com].
It's [amount nine hundred and eighty dollars] all in, yeah?

we're about to go into the tunnel
if i drop call the landline in [place leeds]
[phone 0113 four nine six
zero eight six two]

Did the twins get in?
[first Tamsin] got a spot for [date the last Tuesday in August], [first Quentin] didn't.
ouch can they swap days

It's a green bag with [surname Valehurst] stitched on it.
Where'd you last have it?
outside [address 184 Shaleberry Court]
I can send the [role driver] a picture.
Yes, use [email found@cabmint.example.net].

who's that asking for you on the other line
[surname tindles] from [company marsh prism] about the skylight
put him through

My screen's flickering on the [product QP-4839].
Pull up [link help.screengull.example.com/power] while
I've still got you, there's a little switch at the back.

did you save the number for [first miriam] [surname quillaway]
yep [phone eight one three
five five five zero one six seven]
she won't pick up during rehearsal though

There's a letter for Major [surname Crowsall] in our box.
We're at [address Flat 68B, Mallowcomb Wharf].
oh that'll be the previous tenant
I'll get [department Post Room] to collect it.

We're doing the whole kitchen for [amount £4760]?
That was the quote in [year 2019], [first Fergus].

i need a minute to find a pen
go on
[email j a y dot b at pinwheelpost dot example dot org]
that's [first jarvis] in [department bookings]

The kettle's tripped everything in the annex.
Dial [phone 388] from any room and get
Mr [surname Kilmoss] to come reset it.
is that safe with the floor still wet

is [first rosalind] bringing the kids down to [place hull]
no just [first harvey] this trip

I found a buyer for that press.
[company Tern & Tread]?
Yeah. Pickup's [date Friday week] at [address 536 Cinder Quilt Lane].
give the foreman [phone 404 555 0139]
in case the gate's locked

Sorry, it's my first day. Where do I log my hours?
[link https://shifts.punchfin.example.org/me]. Your [role team lead]
is [first Conrad] [surname Beechcroft], isn't it?

the phone tree says the shop is closed
leave your details after the beep
hi its [first nelly] [surname shadwell]
could you move my clean to [time quarter past three]
[phone 617 five five five 0183] thanks

Can I make that out to the school?
Make it out to [surname Dallowick], care of [company Apron Finch].
They'll split it between the clubs.

so it wasn't [first lyle] who hit the sprinkler
it was [first winnie] trying to reverse
please tell me you got that on camera

You've reached [first Spencer] [surname Clefton] in [department Wardrobe].
I'm out until [date the fifth of October]. For returns
please write to [email rails@velvetknot.example.net].

the code under your heel is the model
[product trc 6038] is that it
right check [link size dot trailplum dot example dot com slash fit]
before you order another pair

Hold on, [surname Kendrill]'s the street or the surname?
His last name. The street's [address 257 Waxwing Cut].
Right, and he's expecting the piano at [time half past one].

who do i tell about the missing overtime
[department payroll] but use the direct line [phone 01134960356]
ask for [surname rosemill]

My grandmother can't climb those steps, [first Greta].
could we move her appointment to [place Ripon]
Sure, I'll tell Nurse [surname Fenlow] to transfer the file.

i got a bounce from that mailbox
oh it's [email pups underscore west at wagbarge dot example dot net]
all lower case
that's where the [role foster coordinator] checks

The drum kit's for [first Arnold] [surname Finchamore].
Can we drop it at [address 327 Lemon Reed Terrace] instead?
that's fine
Can I get a number for the courier?
[phone 971.555.0161].

Do you have the signup for the beach cleanup?
on the leaflet from [company Dune Bucket]
[link tidecrew.example.org/join#south] if you haven't got it.

the cottage in [place kendal] was that [year 2006] or later
later because [first reggie] and [first primrose] were both walking

I can do [time 8:05] on the dot, then I'm in court.
[phone 212-555-0178], ask for my [role clerk].
is that still [surname nettleford]
Yes.

What name do I put on the trophy?
[surname Vossiter].
Sorry, the line went funny after the V.
[spelling V O double S
I T E R].

we're missing the canopy off order [order 85307]
can you get a photo of what did arrive
send it to [email tarp at tentotter dot example dot com] for [first rufus]

The plumber left a wrench under my sink.
Was it [first Marjorie] [surname Gorsebank] who came out to
[address 243 Lantern Peat Close]?
yeah and she'll want it back it's a nice one
"""

_PT = """
Estou, é da [company Fio de Lume]?
Era para avisar que o estafeta deixou
a caixa na [address Escadinhas do Búzio Roxo, 438].
Ah, em casa da dona [surname Vilarte]. Já sei.

ó [first zita] vais à piscina com o [first gaspar]
vou mas só depois do lanche

O seu apelido ficou aqui como [surname Fontela].
É [surname Fontelha], com LH.
pode soletrar
[spelling efe ó ene tê é ele agá a]
Pronto, já alterei no bilhete.

caiu a ligação com o rapaz da [department logística externa]
o [first cláudio] [surname montefrio]
isso me passa o ramal dele
[phone sete quatro nove]

O recibo de [amount 462,85 euros] veio sem o meu nome.
mande para [email recibos@velanil.example.org]
com o número da encomenda [order 58316], que eu retifico.

Diz ao [first Valter] que já cá tenho as chaves.
Ele está a caminho de [place Chaves] ou ainda está
com a [first Belmira]?
Ainda não saiu de casa.

tô no portão cinza da [address rua das pipas de barro 267]
é pra tocar onde
procura [surname saldanheiro] no interfone
o de baixo tá quebrado

Não estou a conseguir abrir a inscrição da corrida.
Tens de ir por [link https://pedaluz.example.net/volta] e escolher
[date vinte e quatro de maio], a outra já fechou.

é o [first vítor] [surname carvaledo] que tá em frança
liga lá pelas [time oito e meia] [phone zero zero trinta e três seis
trinta e nove noventa e oito catorze sessenta e cinco]
ele a essa hora já saiu da fábrica

Nós agora ensaiamos no armazém da [company Palco de Sal].
onde é isso mesmo
[address Beco das Tinas Verdes 78, cave].
A [role maestrina] costuma deixar a porta aberta.

O desenho vai por correio ou por email?
Por email, [email risco ponto sul arroba tracofino ponto example ponto com].
Aos cuidados do arquiteto [surname Mouralves], se faz favor.

pensei que vinha o [first gilberto]
não é o [first gilberto] é a [first vânia] que traz a escada
então avisa que a minha carrinha já está cheia

A senhora [surname Freixela] deixou a carteira no balcão.
tem algum contacto aí
Só o da filha em [place Lyon], [phone +33 6 39 98 72 46].
Pode ser, eu ligo.

da máquina antiga só aproveita o motor
e o [product mx 8673] ainda se fabrica
vê no catálogo de [year 2016] da [company roldanil]

Chegou aí a mensagem do condomínio?
Foi parar ao lixo. Reencaminha para
[email patamar+atas@tijolima.example.net].
É para a reunião na [address Rampa do Pisco Manso 446]?

o rapaz disse que se chamava [surname pedraluz]
[surname pedracruz] será
isso mesmo é o novo [role porteiro]

Preciso de falar com a [department Tesouraria] antes de fechar.
tem aí papel
[phone 864] é a extensão da [first Guiomar] [surname Borralva].
Se não der, amanhã de manhã.

Os miúdos têm torneio em [place Fafe] no [date primeiro sábado de junho].
E quem é que fica com o cão?
a [first celeste] e o [first albino] já disseram que sim

olha o vídeo do batizado ficou em
[link festa ponto rolosol ponto example ponto org barra igreja]
a tia [first palmira] pediu para não pores nas redes

Vou repetir o endereço, doutor [surname Navesco].
[address Azinhaga dos Sinos de Vidro, cento e nove]
fundos, certo?
Isso, a entrada é pela oficina.

Tem como segurar o pedido [order 40982] aí?
É que o [first Adilson] [surname Serravento] ainda vai
trocar o tamanho da bota.
tá bom seguro até [time meio dia]

não recebi o orçamento da cozinha
deu erro no correio
tenta [email c a i x a ponto eme arroba faianil ponto example ponto net]
que a [role desenhadora] também tem acesso

Já deste baixa do carro do senhor [surname Malveiro]?
ainda não encontro o papel
Está na pasta de [year 2007], nos carros de [place Lamego].

O meu pai não ouve o telemóvel lá fora.
Liga para o fixo da loja em [place Paris]
[phone 01 99 00
37 84] que a [first Odília] chama por ele.

o colchão não cabe no elevador
trouxeram pra [address rua do capim violeta 394 bloco bê]
sim tô aqui com o seu [surname ferronho]
então sobe pela garagem

A mensalidade sempre foi [amount 258 euros]?
era menos até [date fevereiro]
Agora inclui o seguro da [company Remo Claro].

Quem é que assina as folhas de presença?
A professora [surname Limarão].
com til no a
Sim, [spelling ele i eme a erre a com til ó].

me dá o site da segunda via
[link conta.tamboril.example.com/boleto]
procura lá o pedido [order 67309]

Dá para passar isto ao pessoal da [department Obras e Reparações]?
É da porta corta-fogo da [address Rua das Nuvens Baixas, 172].
Vou deixar o seu nome como contacto.
[first Graça] [surname Varandim], estou cá até às [time cinco].

quem vem no comboio contigo
o [first damião] e a [first ivone] desde [place setúbal]
ah então levo o carro grande

O senhor é que ficou com a bicicleta da [first Dalila]?
Sim, [surname Penedal] deste lado.
mande uma foto da roda para [email raios@cestazul.example.org]
para ver se tenho essa medida.

não precisa sair da linha não
se cair tenta o ramal [phone 936]
a moça do [department almoxarifado] é [surname gomesal]

O teu irmão de [place Londres] mudou de número?
Mudou, agora é [phone mais quarenta e quatro sete sete zero zero
nove zero zero oito três seis].
Espera só que eu estou a conduzir.

Na etiqueta diz [product VF-9375], mas as pás são curvas.
isso é a ventoinha de [year 2018]
O engenheiro [surname Lameiral] guardou uma dessas lá atrás.

se puder entrega o bolo antes das [time quatro e um quarto]
na [address praceta do limão doce lote 87]
deixo em nome de quem
[first solange] [surname mouriscado]

A loja da [company Corda Brava] abre ao [date domingo]?
Só para levantar reservas feitas em
[link https://cordabrava.example.org/levantar].
ah então deixa estar

peraí que eu vou anotar
[email jota vê ponto som arroba tocaazul ponto example ponto com]
é pra mandar a faixa sem a voz do [role cantor] né

Não é [surname Pombinho], é [surname Bombinho].
Ah, com B de bola!
isso eu sou a [first aurora] [surname bombinho]
liguei ontem por causa do esquentador

O [first Ismael] ficou de me dar boleia para [place Peniche].
A essa hora?
O [first Heitor] entra de serviço às [time seis em ponto].

a minha prima tá ligando de fora
passa pra ela o telefone do hostel em [place boston]
[phone 617 cinco cinco cinco zero um
quatro dois] pede pra falar com [surname campolongo]

A encomenda para [surname Telheiras] voltou para trás.
Talvez falte o andar, põe
[address Largo da Roda Torta 153, quarto esquerdo].
e confirma pelo [email portaria@casuloalto.example.net]

A consulta ficou para [date vinte e sete de março] às [time 14h35].
pode ser um pouco mais tarde
Vou passar à [department Ortopedia], marque [phone 782] se a chamada cair.

tá faltando [amount cento e doze reais] no caixa
a [first sueli] e o [first osvaldo] ainda não acertaram o almoço
ah tá explicado

A senhora trouxe o lenço para pôr as iniciais?
Está no saco com o nome [surname Valecim].
como se escreve isso
[spelling vê a ele é cê i eme]

já consigo ver a partitura
mas não a do baixo
vai a [link pautas ponto claveseca ponto example ponto net barra coro]
e escolhe a versão do [first aníbal]

Chamaram da [company Ninho de Pano] por causa de uma devolução.
Qual delas?
a [order 39417] do senhor [surname parreiral]
Ele agora mora na [address Avenida das Três Conchas 228].

não ligues já que ela está no metro
tenta às [time nove e dez] [phone 06 39 98 26 54]
se atender o [first eugénio] podes falar com ele

Ainda há lugar no curso de torno?
sim escreva à [role coordenadora] [first Quitéria] [surname Pradouro]
pelo [email torno.noite@barrobranco.example.com].

O [first Serafim] guardou a máquina de filmar de [year 1993]?
Guardou, mas a [first Adelaide] diz que aquilo
já nem liga à corrente.

é pra instalar o [product br 5782] no sobrado
qual deles
o da [address viela dos bambus de prata 756]
fala com o mestre [surname feitouro]

Vi o vosso anúncio do quarto, ainda está livre?
já só a partir de [date meados de abril]
Pode ver as fotos em [link quarto.varalmar.example.org/sotao].
São [amount 638 euros] com água incluída?

o nome na escala saiu como [surname ribeirado]
é [surname ribeirato] com t de tatu
a [department enfermagem] já pediu pra mudar

O rapaz da carrinha perdeu-se em [place Tomar].
Pede à [first Conceição] [surname Navegares] que lhe mande
a localização da [address Quinta do Sobreiro Azul, portão 64].

Vou dar-lhe o telefone do escritório de [place Lille].
[phone zero três cinquenta e três zero um 86 72], depois a extensão
[phone 467].
é lá que tratam dos estágios

não fui eu que marquei o campo
foi o [first dinis] com a [first alcina]
vê se a reserva aparece no correio de [company pontapé de lã]

A gráfica diz que o ficheiro vem sem margens.
manda o original para [email corte-final@folhalume.example.net]
e pede ao [surname Brandelo] para ligar antes de imprimir.

Escuta, o nome do [role zelador] é [first Jurandir] de quê?
[surname de Alvarim].
isso o da [address ladeira do sino branco 291]
É ele que vai abrir o salão.

qual é o ramal do [department contencioso]
[phone cinco oito seis] mas já só atendem na [date segunda feira]

Posso pôr o anúncio no grupo do bairro?
Põe só a ligação [link https://trocas.example.com/p/cadeira].
a [first amélia] prefere combinar a entrega por
[email cadeira arroba cantinho ponto example ponto org]

A carrinha vai buscar a dona [surname Cerdeiral] à [address Rua do Fuso Curto 129].
Ela sabe?
Sabe, o filho ligou de [place Nice] há bocado.
se houver algum atraso avise pelo [phone +33 4 65 71 83 92]
"""

_MIXED = """
I'm downstairs with the cello, [first Irmgard].
Warte, du musst bei [surname Küsterling] drücken
am [address Fasanenknick 158].
Wrong building then. Give me five minutes.

a encomenda da [company pano polar] ainda não chegou
do you have a tracking link
só tenho [link track ponto fardomar ponto example ponto net barra azul]
e o pedido [order 89461]

Der Kollege aus [place Leeds] hat zurückgerufen.
Did he leave a number?
[phone 0113 496
0938], frag nach [first Barney] [surname Crickmoor] in [department Fleet Operations].

Olha, a tua avó percebeu [surname Steinwirt].
Nein, [surname Steinwirth], hinten mit H.
escreve lá devagar
[spelling S T E I N W I R T H].

can you keep an eye on [first bruno] and [first doris]
até eu sair da reunião
claro traz os casacos

A conta da luz veio em nome de [first Lurdes] [surname Casalvo].
That's the old tenant. Email the meter reading
to [email moving@copperfoam.example.org] with
[address 287 Birch Shuttle Way] in the subject.

wenn du um [time viertel nach drei] [phone null acht neun
neun neun neun neun acht drei fünf sieben] wählst
you get the [role stage manager] directly
sag du rufst für [surname mohrkamp] an

É para levantar as pranchas em [place Tavira]?
Nein, [place Olhão], bei [company Maré de Cortiça].
Die Karte ist auf [link https://remoalto.example.com/mapa].

I can barely hear you, was that [surname Wetherby]?
[surname Weatherbee], wie Wetter und Biene.
okay and the address for the invite
[email bee dot tea at hivejet dot example dot net]

liga pra [department qualidade] no ramal [phone 857]
und sag denen die [product wp 9672] tropft
de novo
ja seit heute früh

Can you pick up [first Maureen] from the airport?
ich dachte [first Bodo] kommt mit
He is, but he's going straight to [place Bamberg].

Die Quittung über [amount 216,90 Euro] fehlt noch.
Manda isso para a dona [surname Valperto]
no [email caixa@pinhaofino.example.net].
ja mach ich gleich

where are we unloading
[address rua da vela curta 185] no portão de ferro
if its locked ring [phone plus three three six three nine nine eight
seven five zero four] and ask for [surname borelva]

Ist [first Wilma] [surname Osterring] schon online?
I sent her [link stream.tulipraft.example.org/green]
but she keeps getting the rehearsal from [year 2021].
ich ruf sie an

me escreve o sobrenome do médico
[spelling k l a m m e r t]
also doktor [surname klammert] aus [place solingen]
isso

The deposit's due [date September the thirtieth].
ainda são [amount trezentos e quarenta euros]
Yeah, send the slip to [email rent-pies@crustbarn.example.com].
That's the [role landlord]'s bakery.

Sie sprechen mit [first Hinrich] [surname Felsner].
hi it's about the loose tiles at
[address 649 Ochre Cap Road]
I'll be there till [time 5:38], [phone 303 555 0152] if you need directions.

a [first célia] e o [first romeu] ficam no quarto grande
what about the kids
trazem os sacos de dormir

Entschuldigung, die [department Bildredaktion] hat mich rausgeworfen.
Dial [phone 596] from the lobby phone.
And it's Ms [surname Plimstock] you're after, right?

O nome na campainha ainda é [surname Barrelim].
Schick mir kurz die Anschrift
[address Am Wachstropfen 206, Hinterhaus].
tá bem vou mandar ao [first laurindo]

which adapter did [company coil wren] send
den [product hb 3076] wie letztes mal
look under order [order 49276] for the photo

A sua colega escreveu [surname Penteira] no crachá.
It's [surname Benteira] with a B.
Quer uma segunda via?
Only if [first Wanda] hasn't left yet.

hab grad keinen stift
i can text you the link [link hall dot soundoar dot example dot com slash seats]
oder schicks an [email platz ät saalrot punkt example punkt org]

Aparece um número de [place Hamburgo] no meu visor.
Ja, das ist Frau [surname Wulfhorst].
[phone +49 40 66969 413]?
Genau, die braucht noch die Maße.

I wasn't on the team in [year 2012].
pois era o [first teles] e a [first florinda] que faziam a ronda
I'll ask if they still have the photos.

der mietwagen steht in der [address kastanienwippe 164]
can somebody from [department transport] fetch it
ja der [surname heckelmann] ist gleich da
his extension is [phone three eight seven]

O cartaz diz que a entrada é livre.
Nur mit Anmeldung unter [link https://klangbeet.example.net/offen].
Bis [date Mitte Oktober] geht das noch.
então inscreve a [first marlene] também

Wasn't it [first Earl] who wanted the old piano?
Nicht [first Earl], [first Gilda]. She just moved to
[address 463 Fogbell Avenue], near the pool.

manda pra [email eme i a ponto efe arroba solfita ponto example ponto org]
could you copy [first irene] [surname nozalves] too
sim ela está na [department pós produção]

Die Ersatzlieferung für [order 61804] geht heute raus.
Can we change the destination to [company Foxglove Kiln]
at [address 748 Sootberry Row]?
Sekunde, ich frag den [role Fahrer].

o [first raúl] ligou do café
was the line any better
sim tenta às [time onze e vinte] [phone zero um um três quatro nove seis
zero sete cinco três]

I have a note here for Mrs [surname Lambrick].
die wohnt jetzt im [address Spindelrain 283]
Do you want me to forward it?
Sim, por favor, aos cuidados de [surname Reinalva].

welchen nachnamen soll ich auf die liste schreiben
[surname de montelar] tudo junto depois do de
[spelling eme ó ene tê é ele a erre]
gut danke

You can get the patterns at [link stitchfig.example.org/pdf/cap].
é o modelo [product la 6397] que custa [amount trinta e sete libras]
No, that's the scarf.
Ask [first Daphne] [surname Worledge] before you pay.

O [role técnico de som] só chega às [time 18h52].
Dann ruf vorher auf [phone 030 23125 592] an
und lass dir von Herrn [surname Birkentrost] aufschließen.

who should get the application
die [department personalplanung] bei [company wollfalke]
[email team punkt nord ät wollfalke punkt example punkt com]

O meu marido disse que o apelido era [surname Redmont].
Close, it's [surname Redmondt].
com d e t
Yes. The return label goes to [address 572 Cloverbow Walk].

[first hilke] und [first thea] wollen schon am [date mittwoch] los
mas o barco só sai na quinta
yeah they booked a night in [place rostock]

Is this still the number for [first Orlando] [surname Capelouro]?
nein für die werkstatt [phone 069 90009
sechs sieben vier] und dann intern [phone 932]
Ah, obrigado, já percebi.

Fehlt noch was für den Vertrag, Frau [surname Glanzner]?
Just the address, please.
[address Estrada da Lua de Cobre, 319, rés do chão].
great send the signed copy to [email files@maplebobbin.example.net]
"""
