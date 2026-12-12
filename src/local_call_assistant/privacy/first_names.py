"""Common first names, to tell "Martin" (kept) from "Whitfield" (replaced) when a name
stands alone. A first name that is missing here is replaced as well, which is the safe
mistake. Names that are more often surnames are left out."""

FIRST_NAMES = frozenset("""
aaron abigail achim ada adam adele adrian agnes ahmed ahmet aisha alan albert alejandro alessandra alessandro alex
alexa alexander alexandra alexandre alexia alexis alfred ali alice alicia alina alison almut alma amalia amanda amelie
amelia amina amir amy ana anabela anastasia andre andrea andreas andreia andrew andrzej andy angela angelika angelina
anita anja anke ann anna annabel anne anneliese annegret annette annika anthony antje antoine anton antonia antonio
antônio antónio anya arne arthur artur arturo asha ashley astrid august aurora axel ayse ayşe barbara bastian beate
beatrice beatriz ben benedikt benjamin bernd bernhard bertram bettina bianca birgit birte björn boris brian brigitte
britta bruno burak carina carl carla carlos carmen carolin carolina caroline carsten catarina catherine cecilia celina
cem chantal charles charlotte chiara chloe chris christa christel christian christiane christina christine christoph
christopher cihan clara clarissa claudia claudio claus clemens conceição conny constantin constanze cora cordula
corinna cornelia cristiano cristina cristóvão cynthia dagmar damian dan daniel daniela danielle dario david deborah
delia denis denise deniz dennis derya detlef diana diego dieter dietmar dimitri dina diogo dirk dominic dominik dominique
donald doris dorothea dorothee duarte eberhard eckhard edgar edith eduard eduardo edward egon eileen eike ela elena
eleonora elfriede elias elif elisa elisabeth elise elizabeth elke ella ellen elly elsa emil emilia emily emma emre
erhard eric erica erich erik erika erin ernst erwin esra esther ethan eugen eva evelyn ewa fabian fabio fatima fátima
fatma felicitas felipe felix ferdinand fernanda fernando filipa filipe fiona flora florence florian francesca francesco
francisca francisco frank franka franz franziska fred frederic frederik frederike frieda friederike friedrich fritz
gabi gabriel gabriela gabriele gavin georg george georgia gerald gerd gerda gerhard gerrit gertrud gil gina giorgio
giovanni gisela giulia gloria gonçalo grace graham greg gregor greta gudrun guido guilherme gunnar günter günther
gustav hakan hanna hannah hannelore hannes hanno hans hanna harald harriet harry hartmut hasan hassan hatice heather
hedwig heide heidi heike heiko heiner heinrich heinz helen helena helene helga helmut hendrik henning henri henrik
henriette henrique henry herbert heribert hermann hilda hildegard holger horst hubert hugo hülya ian ibrahim ida
ignacio igor ilona ilse imke ines inês inga inge ingeborg ingo ingrid ioana irene irina iris irma irmgard isabel
isabell isabella isabelle ivan ivana ivo iwona jack jacob jacqueline jakob jamal james jan jana jane janet janina
janine jannik janosch jaqueline jasmin jason javier jean jeanette jennifer jens jenny jeremy jérôme jessica jill
jimmy joachim joan joana joanna joão joaquim jochen joe joel johann johanna johannes john jolanta jonas jonathan jörg
jörn jorge josé josef josefine joseph josh joshua joy juan judith julia julian juliana juliane julie julius júlia
jürgen justin justus jutta kai karin karina karl karla karlheinz karoline karsten kate katharina käthe kathleen
kathrin kathy katja katrin kay kelly kemal kenneth kerstin kevin kim kirsten klara klaus konrad konstantin kristian
kristin kristina kurt lara larissa lars laura laurence laurent lea leah lena lennart leo leon leonard leonardo leonie
leonor leopold leyla lia liam lidia lilian lilli lina linda linus lisa lisbeth liselotte liv liz lorena lorenz lothar
lotte louis louisa louise luca lucas lúcia lucia lucie lucy ludger ludwig luis luís luisa luísa lukas luke lutz luzia
lydia madalena madeleine mafalda magda magdalena maike maja malte mandy manfred manuel manuela mara marc marcel
marcelo márcia marcia marco marcos marcus mareike margaret margarete margarida margit margot maria mariana marianne
marie marina mario mário marion marisa marita marius mark markus marlene marlies marta martha martin martina mary
mateus mathias mathilde matilda matilde matt matteo matthew matthias maurice max maximilian mehmet meike melanie
melissa merle merve mia michael michaela michel michele michelle miguel mike mikhail milan milena mira miriam mirjam
mirko mohamed mohammed monica mónica monika monique moritz mustafa nadia nadine nadja nancy naomi natalia natalie
natascha nathalie nathan neil nele nelson nicholas nick nicola nicolas nicole niels nikita nikolai nikolaus nils nina
noah noel nora norbert norman nuno ola olaf ole oleg olga oliver olivia omar oskar oscar osman oswald otto pablo
pamela paola pascal patricia patrícia patrick patrik paul paula paulina pauline paulo pedro peggy penelope peter petra
philip philipp philippa phil pia pierre piotr priya quentin rachel rafael raimund rainer ralf ralph ramona raphael
raquel rasmus raúl rebecca rebekka regina regine reiner reinhard reinhold renata renate rené ricarda ricardo richard
rick rita rob robert roberto robin rodrigo roger roland rolf roman ron ronald rosa rose rosemarie roswitha roxana
ruben rüdiger rudolf rudi rui ruth ryan sabine sabrina sally salma sam samantha samira samuel sandra sandro sandy
sanja santiago sara sarah sascha saskia sebastian sebastião selim selina selma serena sergej sergio sérgio sibylle
siegfried sigrid silas silke silvana silvia simon simona simone sina sofia sofie sonja sophia sophie stefan stefanie
steffen steffi stella stephan stephanie stephen steve steven stuart sue susan susana susann susanna susanne sven svenja
svetlana sylvia sylvie tamara tania tanja tara tatjana tatiana ted telma teresa tessa thea theo theodor theresa therese
thiago thomas thorsten tiago tilo till tim timo timothy tina tobias tom tomás tomas toni tony torben torsten tracy
tristan trudi udo ulf uli ulla ulrich ulrike ursula uschi ute uwe valentin valentina valeria valerie vanessa vasco
vera verena veronica veronika vicky victor victoria viktor viktoria vincent viola virginia vitor vítor viviane vivien
volker volkmar walter waltraud wanda werner wendy wiebke wilfried wilhelm willi william willy winfried wolfgang
wolfram xavier yannick yara yasemin yasmin yusuf yvette yvonne zeynep zoe zoé
""".split())
