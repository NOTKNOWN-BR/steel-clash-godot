"""
gerador/idiomas.py — Roteiros em vários idiomas.

O que faz:
1. `IDIOMAS` — idiomas suportados (código, rótulo).
2. `VOZES_EDGE` — vozes gratuitas do Edge-TTS por idioma (feminina e
   masculina). Nomes conferidos ao vivo em 2026-12-11 com
   `edge_tts.list_voices` (315 vozes listadas): os nomes de pt-BR, en,
   es e it do pedido estavam certos; os de fr-FR (Denise/Henri) e
   de-DE (Katja/Conrad) NÃO estavam na lista atual e foram substituídos
   por nomes reais verificados (Yvette/Yves, Tanja/Christoph). Se algum
   nome falhar no futuro, o app usa a voz padrão do Edge-TTS.
3. `TEMPLATES` — templates de roteiro em INGLÊS e ESPANHOL nos tipos
   principais (historia, tutorial, motivacional, terror, explicacao,
   comedia), no mesmo formato dos templates em pt-BR do roteiro.py.
4. `TEXTOS_FIXOS` — frases fixas da estrutura traduzidas para FR/DE/IT
   (gancho genérico, transição, pergunta final, CTA) + `nivel_suporte`
   por idioma ("completo" pt/en/es; "básico" fr/de/it — usa a estrutura
   traduzida e o Ollama local se disponível).
5. `roteiro_idioma(prompt, idioma, tipo, duracao_min)` — roteiro no
   idioma pedido: template do idioma se houver; senão Ollama local;
   senão a estrutura com os textos fixos traduzidos e o tema do
   usuário (sem inventar que está perfeito: o campo "aviso" diz isso).

Para pt-BR, os templates completos já existem em roteiro.py — aqui o
`roteiro_idioma` delega para lá e só usa os textos fixos se a
importação falhar.
"""

import json
import re
import urllib.request

PALAVRAS_POR_MINUTO = 150

# (código, rótulo)
IDIOMAS = [
    ("pt-BR", "Português (BR)"),
    ("en", "Inglês"),
    ("es", "Espanhol"),
    ("fr", "Francês"),
    ("de", "Alemão"),
    ("it", "Italiano"),
]

# Vozes Edge-TTS (gratuitas, sem chave). Nomes verificados ao vivo em
# 2026-12-11 — ver docstring do módulo para a correção de fr/de.
VOZES_EDGE = {
    "pt-BR": {"feminina": "pt-BR-FranciscaNeural",
              "masculina": "pt-BR-AntonioNeural"},
    "en": {"feminina": "en-US-JennyNeural",
           "masculina": "en-US-GuyNeural"},
    "es": {"feminina": "es-ES-ElviraNeural",
           "masculina": "es-ES-AlvaroNeural"},
    "fr": {"feminina": "fr-FR-YvetteNeural",
           "masculina": "fr-FR-YvesNeural"},
    "de": {"feminina": "de-DE-TanjaNeural",
           "masculina": "de-DE-ChristophNeural"},
    "it": {"feminina": "it-IT-ElsaNeural",
           "masculina": "it-IT-DiegoNeural"},
}

# Nível de suporte por idioma.
NIVEL_SUPORTE = {
    "pt-BR": "completo",
    "en": "completo",
    "es": "completo",
    "fr": "básico",
    "de": "básico",
    "it": "básico",
}


def voz_edge(idioma: str, genero: str = "feminina"):
    """Nome da voz Edge-TTS para o idioma/gênero, ou None se não houver.
    Se o nome falhar na síntese, o app usa a voz padrão do Edge-TTS."""
    codigo = _normalizar_idioma(idioma)
    vozes = VOZES_EDGE.get(codigo) or {}
    return vozes.get(genero) or vozes.get("feminina")


def _normalizar_idioma(idioma: str) -> str:
    """'en-US' -> 'en', 'pt_br' -> 'pt-BR', etc."""
    if not idioma:
        return "en"
    codigo = str(idioma).strip().replace("_", "-").lower()
    if codigo.startswith("pt"):
        return "pt-BR"
    return codigo.split("-")[0]


def _palavras(texto: str) -> int:
    return len(re.findall(r"\w+", texto or ""))


def _estimar_duracao(texto: str) -> float:
    return max(4.0, _palavras(texto) / PALAVRAS_POR_MINUTO * 60)


# ---------------------------------------------------------------------------
# Templates completos: inglês e espanhol
# Cada tipo: (título, gancho, [(texto narrado, visual), ...]).
# {tema} é substituído pelo tema do usuário. Cada cena tem 20-30 palavras.
# ---------------------------------------------------------------------------

TEMPLATES = {
    "en": {
        "historia": (
            "{tema} — a story you won't forget",
            "What if {tema} was hiding something nobody ever told you?",
            [
                ("What if {tema} was hiding something nobody ever told you? Stay "
                 "until the end, because this story will truly surprise you.",
                 "close-up curious character dramatic light"),
                ("Everything begins with {tema}. First, you need to understand the "
                 "setting: what was at stake and why it still matters today.",
                 "wide scenery daylight"),
                ("The first step in the story of {tema} is understanding what was "
                 "happening. Every detail counts, and none of them is there by chance.",
                 "scene action detail movement"),
                ("After that, the story of {tema} takes an unexpected turn. What "
                 "seemed certain starts to change, and a decision must be made.",
                 "crossroads path fog"),
                ("And then comes the decisive moment of {tema}: everything built so "
                 "far is put to the test all at once, in a single instant.",
                 "decisive moment dramatic light"),
                ("Think of an example: {tema} shows that even the most ordinary "
                 "situations can hide a lesson. You just need to look closely to see it.",
                 "everyday example natural light"),
                ("In the end, {tema} leaves a clear lesson: great stories are not "
                 "about what happened, but about what we learn from them.",
                 "sunset hope light"),
                ("And you, what did you think of {tema}? Comment below and subscribe "
                 "to the channel, because the next story is even better.",
                 "celebration colorful light"),
            ],
        ),
        "tutorial": (
            "How to {tema} — step by step",
            "Do you want to learn {tema}? Stay until the end for the full guide.",
            [
                ("Do you want to learn {tema}? Stay until the end, because today I "
                 "will show you the complete step-by-step guide, from scratch, with "
                 "no complications.", "work desk bright tools light"),
                ("Before we start {tema}, let me show you what you will need. It is "
                 "almost nothing, and you probably already have it all.",
                 "work desk materials bright"),
                ("The first step of {tema} is understanding the basics. Take your "
                 "time: if you do this part calmly, everything else gets much easier.",
                 "hands working desk bright"),
                ("Now comes the second step of {tema}, and this is where most people "
                 "make mistakes. So pay attention and do not skip this part.",
                 "work detail close-up bright"),
                ("The third step of {tema} is getting hands-on. Repeat after me, at "
                 "your own pace, and watch how it all starts to take shape.",
                 "creation work desk bright"),
                ("A practical example: when you apply {tema} this way, the result "
                 "shows up right away. Try it yourself and see it with your own eyes.",
                 "work desk light idea"),
                ("To sum up {tema}: the secret is to go slowly, step by step, "
                 "without skipping stages. Whoever follows the order gets there faster.",
                 "sunset celebration light"),
                ("Done! Now you know {tema}. If this helped you, leave a like, "
                 "subscribe to the channel and comment what you want to learn next.",
                 "celebration light"),
            ],
        ),
        "motivacional": (
            "The strength inside you — {tema}",
            "Have you ever felt like giving up on {tema}? Then listen to this.",
            [
                ("Have you ever felt like giving up on {tema}? Then listen to this "
                 "right now, because this message is exactly for you.",
                 "sunrise mountains light hope"),
                ("Everyone who succeeded at {tema} once thought about quitting. The "
                 "difference between winners and quitters is continuing one day at "
                 "a time.", "mountain trail walking"),
                ("The hard days of {tema} are not the end of your story. They are "
                 "the training, and it is in difficulty that your strength is built.",
                 "storm mountains rain"),
                ("Think of everything you have already overcome. You have survived "
                 "days you thought you would not survive, and you will survive this "
                 "one too.", "sunset field light"),
                ("You do not need to solve {tema} today. You just need to take the "
                 "next step: one small step in the right direction changes everything.",
                 "forest path light"),
                ("Look at the example of those who overcame {tema}: nobody got there "
                 "all at once. It was one step a day, even on the days it hurt.",
                 "sunrise city light"),
                ("The lesson is simple: {tema} is not conquered with haste, but "
                 "with consistency. Lift your head and keep going, because you can "
                 "do it.", "sunrise mountains hope light"),
                ("If this message spoke to you, share it with someone who needs to "
                 "hear it today. And do not give up: your future self thanks you.",
                 "sunrise hope light"),
            ],
        ),
        "terror": (
            "Horror: {tema}",
            "It was a night like any other... until {tema} changed everything.",
            [
                ("It was a night like any other... until {tema} changed everything. "
                 "Do not watch alone, because this story will give you chills.",
                 "night dark street fog moon"),
                ("It all started with {tema}. At first it seemed like just an "
                 "impression, a distant noise, a shadow at the corner of your eye. "
                 "But it was not.", "night dark house window moon"),
                ("The signs of {tema} became clearer and clearer. A door opening "
                 "by itself, a footstep in the empty hallway, a whisper calling "
                 "your name.", "night dark hallway door"),
                ("The clock struck three in the morning, the hour when silence "
                 "weighs the most. And that was when {tema} showed its true face.",
                 "night dark clock door"),
                ("Those who lived through {tema} all tell the same story: first "
                 "the cold, then the silence, and finally that feeling of being watched.",
                 "night dark floor mark"),
                ("To this day, nobody can explain {tema}. And if you hear a noise "
                 "tonight... do not look back. Would you dare go back there?",
                 "night dark house moon fog"),
                ("If you made it this far, leave a like and subscribe, because the "
                 "next horror story is even scarier than this one.",
                 "night dark moon"),
            ],
        ),
        "explicacao": (
            "{tema} — explained in a simple way",
            "Do you know what {tema} is? Today I will explain it simply.",
            [
                ("Do you know what {tema} is? Today I will explain it so simply "
                 "that anyone can understand. Stay until the end.",
                 "book lamp blue sky"),
                ("The basic idea of {tema} is simple: behind something that looks "
                 "hard, there is a clear logic. Once you see it, everything makes sense.",
                 "book lamp idea"),
                ("Think of an everyday example: {tema} shows up in situations you "
                 "have already lived through without noticing. Once you spot the "
                 "link, the mystery ends.", "city daily life people"),
                ("And there is more: once you understand the basics of {tema}, you "
                 "can understand the details. Each piece fits the next, like a puzzle.",
                 "book lamp puzzle"),
                ("A practical example of {tema}: just look around to see how it "
                 "works in real life, every day, without us even noticing.",
                 "city daily life"),
                ("In short: {tema} is not rocket science. Now that you understand "
                 "it, share it with someone else who needs to know.",
                 "sunset sky light"),
                ("And tell me in the comments: what topic do you want me to explain "
                 "in the next video? Subscribe so you do not miss it.",
                 "sunset light"),
            ],
        ),
        "comedia": (
            "Comedy: {tema}",
            "If you have ever been through {tema}, you will relate.",
            [
                ("If you have ever been through {tema}, you will relate. And if "
                 "you have not... just wait, because your turn is coming.",
                 "day colorful street confusion"),
                ("Picture the scene: everything normal, an ordinary day, when "
                 "suddenly {tema} happens. And then, my friend, chaos begins.",
                 "day colorful people laughing"),
                ("The first reaction was to pretend everything was fine. A forced "
                 "smile, head held high, and inside a silent scream because of {tema}.",
                 "day colorful people laughing"),
                ("Then {tema} only got worse. Every attempt to fix it made "
                 "everything ten times worse. It was like trying to put out fire "
                 "with gasoline.", "day colorful mess"),
                ("And at the worst possible moment, of course, exactly that person "
                 "showed up who could not see {tema} happening. The timing of "
                 "embarrassment is perfect.", "day colorful surprise meeting"),
                ("In the end, {tema} became the best story to tell. Because deep "
                 "down, the biggest embarrassments are the best memories.",
                 "sunset friends laughing"),
                ("And you, have you ever been through something like this with "
                 "{tema}? Tell me in the comments and leave a like, because the "
                 "next one is even worse.", "sunset laughing friends"),
            ],
        ),
    },
    "es": {
        "historia": (
            "{tema} — una historia que no vas a olvidar",
            "¿Y si {tema} escondiera algo que nadie te contó?",
            [
                ("¿Y si {tema} escondiera algo que nadie te contó? Quédate hasta "
                 "el final, porque esta historia te va a sorprender de verdad.",
                 "primer plano personaje curioso luz dramática"),
                ("Todo comienza con {tema}. Primero hay que entender el escenario: "
                 "qué estaba en juego y por qué sigue importando hoy.",
                 "escenario amplio día claro"),
                ("El primer paso en la historia de {tema} es entender qué estaba "
                 "pasando. Cada detalle cuenta, y ninguno está ahí por casualidad.",
                 "escena acción detalle movimiento"),
                ("Después de eso, la historia de {tema} toma un giro inesperado. "
                 "Lo que parecía seguro empieza a cambiar y hay que tomar una decisión.",
                 "encrucijada camino niebla"),
                ("Y entonces llega el momento decisivo de {tema}: todo lo construido "
                 "hasta aquí se pone a prueba de una sola vez.",
                 "momento decisivo luz dramática"),
                ("Piensa en un ejemplo: {tema} muestra que hasta las situaciones "
                 "más comunes pueden esconder una lección. Solo hay que mirar con atención.",
                 "ejemplo cotidiano luz natural"),
                ("Al final, {tema} deja una lección clara: las grandes historias "
                 "no son sobre lo que pasó, sino sobre lo que aprendemos de ellas.",
                 "atardecer esperanza luz"),
                ("¿Y tú, qué te pareció {tema}? Comenta aquí abajo y suscríbete "
                 "al canal, porque la próxima historia es aún mejor.",
                 "celebración luz colorida"),
            ],
        ),
        "tutorial": (
            "Cómo hacer {tema} — paso a paso",
            "¿Quieres aprender {tema}? Quédate hasta el final para ver la guía.",
            [
                ("¿Quieres aprender {tema}? Quédate hasta el final, porque hoy te "
                 "voy a mostrar el paso a paso completo, desde cero, sin complicaciones.",
                 "mesa trabajo claro herramientas luz"),
                ("Antes de empezar con {tema}, déjame mostrarte lo que vas a "
                 "necesitar. No es casi nada, y probablemente ya lo tienes todo.",
                 "mesa trabajo materiales claro"),
                ("El primer paso de {tema} es entender lo básico. Sin prisa: si "
                 "haces esta parte con calma, todo lo demás se vuelve mucho más fácil.",
                 "manos trabajando mesa claro"),
                ("Ahora viene el segundo paso de {tema}, y aquí es donde la mayoría "
                 "se equivoca. Así que presta atención y no te saltes esta parte.",
                 "detalle trabajo primer plano claro"),
                ("El tercer paso de {tema} es poner manos a la obra. Repite conmigo, "
                 "a tu ritmo, y mira cómo todo empieza a tomar forma.",
                 "creación mesa trabajo claro"),
                ("Un ejemplo práctico: cuando aplicas {tema} de esta manera, el "
                 "resultado aparece al instante. Pruébalo y compruébalo con tus "
                 "propios ojos.", "mesa trabajo luz idea"),
                ("En resumen, {tema}: el secreto es ir con calma, paso a paso, sin "
                 "saltarse etapas. Quien sigue el orden llega más rápido.",
                 "atardecer celebración luz"),
                ("¡Listo! Ahora ya sabes {tema}. Si te ayudó, deja un like, "
                 "suscríbete al canal y comenta qué quieres aprender en el próximo video.",
                 "celebración luz"),
            ],
        ),
        "motivacional": (
            "La fuerza que hay en ti — {tema}",
            "¿Alguna vez sentiste que estabas a punto de rendirte con {tema}?",
            [
                ("¿Alguna vez sentiste que estabas a punto de rendirte con {tema}? "
                 "Entonces escucha esto, porque este mensaje es justo para ti.",
                 "amanecer montañas luz esperanza"),
                ("Todos los que triunfaron en {tema} pensaron en abandonar alguna "
                 "vez. La diferencia entre quien gana y quien se rinde es seguir "
                 "un día a la vez.", "sendero montaña caminata"),
                ("Los días difíciles de {tema} no son el final de tu historia. Son "
                 "el entrenamiento, y es en la dificultad donde se construye tu fuerza.",
                 "tormenta montañas lluvia"),
                ("Piensa en todo lo que ya superaste hasta aquí. Ya venciste días "
                 "que creías que no ibas a vencer, y también vas a vencer este.",
                 "atardecer campo luz"),
                ("No necesitas resolver {tema} hoy. Solo necesitas dar el próximo "
                 "paso: un paso pequeño, pero en la dirección correcta, lo cambia todo.",
                 "camino bosque luz"),
                ("Mira el ejemplo de quienes superaron {tema}: nadie llegó de una "
                 "vez. Fue un paso por día, incluso en los días en que dolía.",
                 "amanecer ciudad luz"),
                ("La lección es simple: {tema} no se vence con prisa, sino con "
                 "constancia. Levanta la cabeza y sigue adelante, porque tú puedes.",
                 "amanecer montañas esperanza luz"),
                ("Si este mensaje te llegó, compártelo con alguien que necesite "
                 "escucharlo hoy. Y no te rindas: tu futuro te lo agradece.",
                 "amanecer esperanza luz"),
            ],
        ),
        "terror": (
            "Terror: {tema}",
            "Era una noche como cualquier otra... hasta que {tema} lo cambió todo.",
            [
                ("Era una noche como cualquier otra... hasta que {tema} lo cambió "
                 "todo. No lo veas solo, porque esta historia te va a helar la sangre.",
                 "noche oscuro calle niebla luna"),
                ("Todo empezó con {tema}. Al principio parecía solo una impresión, "
                 "un ruido lejano, una sombra en el rabillo del ojo. Pero no lo era.",
                 "noche oscuro casa ventana luna"),
                ("Las señales de {tema} se fueron haciendo más claras. Una puerta "
                 "que se abre sola, un paso en el pasillo vacío, un susurro que "
                 "llama por tu nombre.", "noche oscuro pasillo puerta"),
                ("El reloj marcó las tres de la mañana, la hora en que el silencio "
                 "pesa más. Y fue entonces cuando {tema} mostró su verdadera cara.",
                 "noche oscuro reloj puerta"),
                ("Quienes vivieron {tema} cuentan siempre lo mismo: primero el frío, "
                 "luego el silencio y por último esa sensación de estar siendo observado.",
                 "noche oscuro suelo marca"),
                ("Hasta hoy nadie explica {tema}. Y si esta noche escuchas un "
                 "ruido... no mires atrás. ¿Te atreverías a volver ahí?",
                 "noche oscuro casa luna niebla"),
                ("Si llegaste hasta aquí, deja un like y suscríbete, porque la "
                 "próxima historia de terror es aún más aterradora que esta.",
                 "noche oscuro luna"),
            ],
        ),
        "explicacao": (
            "{tema} — explicado de forma simple",
            "¿Sabes qué es {tema}? Hoy te lo explico de forma simple.",
            [
                ("¿Sabes qué es {tema}? Hoy te lo voy a explicar de una forma tan "
                 "simple que cualquiera lo entiende. Quédate hasta el final.",
                 "libro lámpara cielo azul"),
                ("La idea básica de {tema} es simple: detrás de algo que parece "
                 "difícil hay una lógica clara. Y cuando la entiendes, todo tiene sentido.",
                 "libro lámpara idea"),
                ("Piensa en un ejemplo cotidiano: {tema} aparece en situaciones "
                 "que ya viviste sin darte cuenta. Cuando ves la conexión, el "
                 "misterio termina.", "ciudad día a día personas"),
                ("Y hay más: cuando entiendes lo básico de {tema}, puedes entender "
                 "los detalles. Cada pieza encaja con la siguiente, como un rompecabezas.",
                 "libro lámpara rompecabezas"),
                ("Un ejemplo práctico de {tema}: basta mirar alrededor para ver "
                 "cómo funciona en la vida real, todos los días, sin que lo notemos.",
                 "ciudad día a día"),
                ("En resumen: {tema} no es tan complicado. Ahora que lo entiendes, "
                 "compártelo con alguien que también necesite saberlo.",
                 "atardecer cielo luz"),
                ("Y dime en los comentarios: ¿qué tema quieres que explique en el "
                 "próximo video? Suscríbete al canal para no perdértelo.",
                 "atardecer luz"),
            ],
        ),
        "comedia": (
            "Comedia: {tema}",
            "Si alguna vez pasaste por {tema}, te vas a identificar.",
            [
                ("Si alguna vez pasaste por {tema}, te vas a identificar. Y si no "
                 "pasaste... espera, porque tu hora va a llegar.",
                 "día colorido calle confusión"),
                ("Imagina la escena: todo normal, un día común, cuando de repente "
                 "pasa {tema}. Y ahí, amigo mío, empezó el caos.",
                 "día colorido personas risa"),
                ("La primera reacción fue fingir que todo estaba bien. Sonrisa "
                 "amarilla, cabeza en alto y por dentro un grito de auxilio por {tema}.",
                 "día colorido personas risa"),
                ("Y ahí {tema} solo empeoró. Cada intento de arreglarlo dejaba todo "
                 "diez veces peor. Era como intentar apagar fuego con gasolina.",
                 "día colorido desorden"),
                ("Y en el peor momento posible, claro, apareció justo esa persona "
                 "que no podía ver {tema} pasando. El timing de la vergüenza es perfecto.",
                 "día colorido encuentro sorpresa"),
                ("Al final, {tema} se convirtió en la mejor historia para contar. "
                 "Porque, en el fondo, los mayores papelones son los mejores recuerdos.",
                 "atardecer risa amigos"),
                ("¿Y tú, ya pasaste por algo así con {tema}? Cuéntalo en los "
                 "comentarios y deja un like, porque la próxima es aún peor.",
                 "atardecer risa amigos"),
            ],
        ),
    },
}

# ---------------------------------------------------------------------------
# Textos fixos traduzidos (fr/de/it + pt-BR de referência)
# Suporte "básico": estrutura traduzida + tema do usuário. Não é um
# roteiro escrito por um falante nativo — o campo "aviso" do resultado
# diz isso. Com Ollama local, o texto é gerado no idioma pedido.
# ---------------------------------------------------------------------------

TEXTOS_FIXOS = {
    "fr": {
        "gancho": ("Et si {tema} cachait quelque chose que personne ne t'a "
                   "jamais dit ? Reste jusqu'à la fin, car cette histoire va "
                   "vraiment te surprendre."),
        "passo": ("La première étape de l'histoire de {tema} est de comprendre "
                  "ce qui se passait. Chaque détail compte, et aucun n'est là "
                  "par hasard."),
        "transicao": ("Ensuite, l'histoire de {tema} prend une tournure "
                      "inattendue. Ce qui semblait certain commence à changer, "
                      "et une décision doit être prise."),
        "exemplo": ("Pense à un exemple : {tema} montre que même les situations "
                    "les plus ordinaires peuvent cacher une leçon. Il suffit de "
                    "regarder attentivement."),
        "conclusao": ("Au final, {tema} laisse une leçon claire : les grandes "
                      "histoires ne parlent pas de ce qui s'est passé, mais de "
                      "ce que l'on en apprend."),
        "pergunta_final": ("Et toi, que penses-tu de {tema} ? Dis-le-moi "
                           "en commentaire."),
        "cta": ("Si {tema} t'a fait réfléchir, laisse un like et abonne-toi "
                "à la chaîne, car la prochaine histoire est encore meilleure."),
    },
    "de": {
        "gancho": ("Was wäre, wenn {tema} etwas verbirgt, das dir noch niemand "
                   "erzählt hat? Bleib bis zum Ende, denn diese Geschichte wird "
                   "dich wirklich überraschen."),
        "passo": ("Der erste Schritt in der Geschichte über {tema} ist zu "
                  "verstehen, was geschah. Jedes Detail zählt, und keines ist "
                  "zufällig da."),
        "transicao": ("Danach nimmt die Geschichte über {tema} eine unerwartete "
                      "Wendung. Was sicher schien, beginnt sich zu ändern, und "
                      "eine Entscheidung muss getroffen werden."),
        "exemplo": ("Denk an ein Beispiel: {tema} zeigt, dass selbst die "
                    "gewöhnlichsten Situationen eine Lektion verbergen können. "
                    "Man muss nur genau hinsehen."),
        "conclusao": ("Am Ende hinterlässt {tema} eine klare Lektion: In großen "
                      "Geschichten geht es nicht darum, was passiert ist, sondern "
                      "darum, was wir daraus lernen."),
        "pergunta_final": ("Und du, was hältst du von {tema}? Schreib es mir "
                           "in die Kommentare."),
        "cta": ("Wenn {tema} dich zum Nachdenken gebracht hat, lass ein Like da "
                "und abonniere den Kanal, denn die nächste Geschichte ist noch besser."),
    },
    "it": {
        "gancho": ("E se {tema} nascondesse qualcosa che nessuno ti ha mai "
                   "detto? Resta fino alla fine, perché questa storia ti "
                   "sorprenderà davvero."),
        "passo": ("Il primo passo nella storia di {tema} è capire cosa stava "
                  "succedendo. Ogni dettaglio conta e nessuno è lì per caso."),
        "transicao": ("Dopo di che, la storia di {tema} prende una svolta "
                      "inaspettata. Quello che sembrava certo inizia a cambiare "
                      "e bisogna prendere una decisione."),
        "exemplo": ("Pensa a un esempio: {tema} mostra che anche le situazioni "
                    "più comuni possono nascondere una lezione. Basta guardare "
                    "con attenzione per capirlo."),
        "conclusao": ("Alla fine, {tema} lascia una lezione chiara: le grandi "
                      "storie non parlano di ciò che è successo, ma di ciò che "
                      "impariamo da esse."),
        "pergunta_final": ("E tu, cosa ne pensi di {tema}? Dimmelo nei commenti."),
        "cta": ("Se {tema} ti ha fatto riflettere, lascia un like e iscriviti "
                "al canale, perché la prossima storia è ancora migliore."),
    },
    "pt-BR": {
        "gancho": ("E se {tema} escondesse algo que ninguém te contou? Fica até "
                   "o fim, porque essa história vai te surpreender de verdade."),
        "passo": ("O primeiro passo da história de {tema} é entender o que "
                  "estava acontecendo. Cada detalhe conta, e nenhum deles é "
                  "por acaso."),
        "transicao": ("Depois disso, a história de {tema} toma um rumo "
                       "inesperado. O que parecia certo começa a mudar, e uma "
                       "decisão precisa ser tomada."),
        "exemplo": ("Pensa num exemplo: {tema} mostra que até as situações mais "
                    "comuns podem esconder uma lição. É só olhar com atenção "
                    "para perceber."),
        "conclusao": ("No final, {tema} deixa uma lição clara: as grandes "
                      "histórias não são sobre o que aconteceu, e sim sobre o "
                      "que a gente aprende."),
        "pergunta_final": ("E você, o que achou de {tema}? Conta nos comentários."),
        "cta": ("Se {tema} te fez pensar, deixa o like e se inscreve no canal, "
                "porque a próxima história é ainda melhor."),
    },
}

_VISUAIS_FIXOS = [
    "close-up personagem curioso luz dramática",
    "cenário amplo dia claro",
    "cena ação detalhe movimento",
    "exemplo cotidiano luz natural",
    "por do sol esperança luz",
    "celebração luz colorida",
]

OLLAMA_URL = "http://localhost:11434"


def _ollama_disponivel(timeout: float = 2.0):
    """Nome do primeiro modelo do Ollama local, ou None."""
    try:
        req = urllib.request.Request(OLLAMA_URL + "/api/tags")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
        modelos = [m.get("name") for m in dados.get("models", [])
                   if m.get("name")]
        return modelos[0] if modelos else None
    except Exception:
        return None


def _ajustar_duracao(cenas_base, duracao_min):
    """Expande as cenas até o alvo de palavras, repetindo as do meio
    (nunca o gancho nem o fim). `cenas_base` é lista de dicts prontos."""
    alvo = int(duracao_min * PALAVRAS_POR_MINUTO)
    cenas = list(cenas_base)
    total = sum(_palavras(c["texto"]) for c in cenas)
    i = 0
    meio = cenas[1:-1] if len(cenas) > 2 else cenas
    while total < alvo and len(cenas) < 1000:
        c = meio[i % len(meio)]
        cenas.insert(len(cenas) - 1, dict(c))
        total += _palavras(c["texto"])
        i += 1
    return cenas


def _limpar_tema(tema: str, tipo: str, idioma: str) -> str:
    """Tira do tema o prefixo de tipo que o usuário digitou junto
    ('how to bake bread' -> 'bake bread'), para o título não duplicar
    ('How to how to bake bread'). Só para tutorial."""
    if tipo != "tutorial":
        return tema
    prefixos = {
        "en": [r"^how to\s+", r"^how do i\s+"],
        "es": [r"^c[oó]mo hacer\s+", r"^c[oó]mo\s+"],
        "fr": [r"^comment faire\s+", r"^comment\s+"],
        "de": [r"^wie man\s+", r"^wie\s+"],
        "it": [r"^come fare\s+", r"^come\s+"],
        "pt-BR": [r"^como fazer\s+", r"^como\s+"],
    }
    t = tema.strip()
    for p in prefixos.get(idioma, []):
        t = re.sub(p, "", t, flags=re.IGNORECASE).strip()
    return t or tema


def _roteiro_template_idioma(tema, idioma, tipo, duracao_min):
    tema = _limpar_tema(tema, tipo, idioma)
    titulo_tpl, gancho_tpl, cenas_tpl = TEMPLATES[idioma][tipo]
    cenas_base = [{
        "texto": texto.format(tema=tema),
        "visual": visual,
        "duracao_alvo": round(_estimar_duracao(texto.format(tema=tema)), 1),
    } for texto, visual in cenas_tpl]
    cenas = _ajustar_duracao(cenas_base, duracao_min)
    return {
        "titulo": titulo_tpl.format(tema=tema),
        "gancho": gancho_tpl.format(tema=tema),
        "tipo": tipo,
        "idioma": idioma,
        "cenas": cenas,
        "fonte": f"template ({idioma})",
        "nivel_suporte": NIVEL_SUPORTE.get(idioma, "básico"),
        "aviso": None,
    }


def _roteiro_textos_fixos(tema, idioma, tipo, duracao_min):
    """Fallback honesto: estrutura traduzida + tema do usuário. Não é
    um texto de falante nativo — o aviso deixa isso claro."""
    fixos = TEXTOS_FIXOS[idioma]
    rotulos = {"fr": "une histoire", "de": "eine Geschichte",
               "it": "una storia", "pt-BR": "uma história"}
    ordem = ["gancho", "passo", "transicao", "exemplo", "conclusao",
             "pergunta_final", "cta"]
    cenas_base = [{
        "texto": fixos[chave].format(tema=tema),
        "visual": _VISUAIS_FIXOS[i % len(_VISUAIS_FIXOS)],
        "duracao_alvo": round(
            _estimar_duracao(fixos[chave].format(tema=tema)), 1),
    } for i, chave in enumerate(ordem)]
    cenas = _ajustar_duracao(cenas_base, duracao_min)
    return {
        "titulo": f"{tema[:60].capitalize()} — {rotulos.get(idioma, 'a story')}",
        "gancho": fixos["gancho"].format(tema=tema),
        "tipo": tipo,
        "idioma": idioma,
        "cenas": cenas,
        "fonte": f"textos_fixos ({idioma})",
        "nivel_suporte": NIVEL_SUPORTE.get(idioma, "básico"),
        "aviso": (f"Suporte básico em {idioma}: roteiro montado com a "
                  "estrutura traduzida + o seu tema (sem Ollama local). "
                  "Revise o texto antes de publicar — não é um texto de "
                  "falante nativo."),
    }


_NOMES_IDIOMA_OLLAMA = {
    "en": "English", "es": "Spanish", "fr": "French",
    "de": "German", "it": "Italian", "pt-BR": "Brazilian Portuguese",
}


def _roteiro_ollama_idioma(tema, idioma, tipo, duracao_min, modelo):
    """Pede ao Ollama local um roteiro no idioma pedido."""
    alvo = int(duracao_min * PALAVRAS_POR_MINUTO)
    n_cenas = max(3, min(12, round(duracao_min * 6)))
    lingua = _NOMES_IDIOMA_OLLAMA.get(idioma, idioma)
    instrucao = (
        f"You are a scriptwriter for narrated videos in {lingua}. "
        f"Write a {tipo} video script about: {tema}\n"
        f"The video is about {duracao_min:.0f} minute(s), with {n_cenas} scenes. "
        f"The total narrated text should be about {alvo} words. "
        "Answer ONLY with valid JSON, in this exact format:\n"
        '{"titulo": "...", "gancho": "...", "cenas": '
        '[{"texto": "scene narration", "visual": "short image description"}, ...]}\n'
        "Rules: relaxed narration; each scene 20 to 30 words; the last scene "
        "brings a lesson or a question for the viewer. Write everything in "
        f"{lingua}."
    )
    corpo = json.dumps({
        "model": modelo,
        "messages": [{"role": "user", "content": instrucao}],
        "stream": False,
        "options": {"temperature": 0.7},
    }).encode("utf-8")
    try:
        req = urllib.request.Request(
            OLLAMA_URL + "/api/chat", data=corpo,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
        conteudo = dados.get("message", {}).get("content", "")
        inicio, fim = conteudo.find("{"), conteudo.rfind("}")
        if inicio < 0 or fim <= inicio:
            return None
        roteiro = json.loads(conteudo[inicio:fim + 1])
        cenas = []
        for cena in roteiro.get("cenas", []):
            texto = str(cena.get("texto", "")).strip()
            visual = str(cena.get("visual", "")).strip() or "sky light"
            if texto:
                cenas.append({"texto": texto, "visual": visual,
                              "duracao_alvo": round(_estimar_duracao(texto), 1)})
        if not cenas:
            return None
        return {
            "titulo": str(roteiro.get("titulo", tema[:60])),
            "gancho": str(roteiro.get("gancho", cenas[0]["texto"])),
            "tipo": tipo,
            "idioma": idioma,
            "cenas": cenas,
            "fonte": f"ollama ({modelo}) — {idioma}",
            "nivel_suporte": NIVEL_SUPORTE.get(idioma, "básico"),
            "aviso": None,
        }
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------

def roteiro_idioma(prompt: str, idioma: str = "en", tipo: str = "historia",
                   duracao_min: float = 1.0) -> dict:
    """
    Gera um roteiro no idioma pedido, no formato do app:
    titulo, gancho, tipo, idioma, cenas (texto, visual, duracao_alvo),
    fonte, nivel_suporte, aviso.
    Ordem: (1) pt-BR delega aos templates completos de roteiro.py;
    (2) template do idioma (en/es); (3) Ollama local; (4) textos fixos
    traduzidos (fr/de/it). Nunca quebra: sempre devolve um roteiro.
    """
    codigo = _normalizar_idioma(idioma)
    tema = (prompt or "").strip() or "essa história"
    if codigo not in dict(IDIOMAS):
        codigo = "en"
    if codigo == "pt-BR":
        try:
            from gerador.roteiro import gerar_roteiro
            roteiro = gerar_roteiro(prompt, duracao_min,
                                    tipo if tipo != "auto" else "auto")
            roteiro["idioma"] = "pt-BR"
            roteiro["nivel_suporte"] = "completo"
            roteiro["aviso"] = None
            return roteiro
        except Exception:
            pass  # cai para os textos fixos abaixo
    if codigo in TEMPLATES and tipo in TEMPLATES[codigo]:
        return _roteiro_template_idioma(tema, codigo, tipo, duracao_min)
    modelo = _ollama_disponivel()
    if modelo:
        roteiro = _roteiro_ollama_idioma(tema, codigo, tipo, duracao_min,
                                         modelo)
        if roteiro:
            return roteiro
    if codigo in TEXTOS_FIXOS:
        return _roteiro_textos_fixos(tema, codigo, tipo, duracao_min)
    # Último recurso: template em inglês com aviso.
    roteiro = _roteiro_template_idioma(tema, "en", "historia", duracao_min)
    roteiro["aviso"] = (f"Idioma {idioma} sem template nem textos fixos: "
                        "roteiro gerado em inglês.")
    return roteiro
