"""
gerador/roteiro.py — Geração do roteiro por cenas a partir de um prompt.

Como funciona:
1. Detecta o tipo do vídeo pelo prompt (história bíblica, motivacional,
   fábula/história, curiosidade ou geral).
2. Se houver um Ollama local rodando (http://localhost:11434), usa o LLM
   local para escrever o roteiro. Se não houver, usa os templates internos
   (sem quebrar e sem precisar de internet).
3. Devolve título, gancho e uma lista de cenas. Cada cena tem:
   - texto: o que o narrador fala (~8-12 s de narração, ~20-30 palavras)
   - visual: descrição da imagem da cena (palavras-chave para o gerador
     de imagens) + clima/paleta
   - duracao_alvo: segundos estimados da narração

Estimativa de narração em pt-BR: ~150 palavras por minuto (~2,5 pal/s).
"""

import json
import re
import urllib.request

PALAVRAS_POR_MINUTO = 150


# ---------------------------------------------------------------------------
# Tipos de vídeo (genérico: o app serve para qualquer vídeo, não só histórias)
# ---------------------------------------------------------------------------

# (chave, rótulo na interface)
TIPOS = [
    ("auto", "Automático (pelo prompt)"),
    ("historia", "História"),
    ("contador", "História com contador (regra do mundo)"),
    ("historia_real", "História real que parece mentira (3D, 10 min)"),
    ("tutorial", "Tutorial"),
    ("terror", "Terror"),
    ("comedia", "Comédia"),
    ("propaganda", "Propaganda"),
    ("explicacao", "Explicação"),
    ("motivacional", "Motivacional"),
    ("biblica", "Bíblica"),
    ("receita", "Receita"),
    ("noticia", "Notícia"),
    ("gameplay", "Gameplay / Comentário"),
    ("outro", "Outro"),
]

# Frases explícitas de tipo no prompt têm prioridade na detecção.
_FRASES_TIPO = [
    ("contador", ["história com contador", "historia com contador",
                  "regra do mundo", "mundo onde", "nesse mundo",
                  "neste mundo", "ganha por", "contador de dinheiro",
                  "contador que escala"]),
    ("terror", ["vídeo de terror", "video de terror", "história de terror",
                "historia de terror", "conto de terror", "terror sobre",
                "história assustadora", "historia assustadora"]),
    ("tutorial", ["tutorial", "como fazer", "como criar", "passo a passo",
                  "aprenda a", "aprenda como", "como montar", "como usar"]),
    ("propaganda", ["propaganda", "anúncio", "anuncio", "compre agora",
                    "promoção", "promocao", "oferta", "lançamento de produto",
                    "lancamento de produto", "venda", "divulgar"]),
    ("receita", ["receita", "como preparar", "como cozinhar", "ingredientes",
                 "modo de preparo", "bolo de", "prato"]),
    ("noticia", ["notícia", "noticia", "últimas notícias", "ultimas noticias",
                 "aconteceu", "urgente", "plantão", "plantao"]),
    ("gameplay", ["gameplay", "game play", "jogando", "zerando", "game over",
                  "minecraft", "gta", "fortnite", "free fire", "roblox",
                  "fifa", "efootball"]),
    ("comedia", ["comédia", "comedia", "engraçado", "engracado", "humor",
                 "piada", "rir", "meme", "zoeira", "paródia", "parodia"]),
    ("motivacional", ["motivação", "motivacao", "motivacional", "superação",
                      "superacao", "disciplina", "foco", "sucesso", "sonho",
                      "persistência", "persistencia", "nunca desist",
                      "acredite", "autoestima", "produtividade", "hábitos",
                      "habitos", "vencer", "vitória", "vitoria", "coragem",
                      "determinação", "determinacao"]),
    ("biblica", ["bíblia", "biblia", "bíblico", "biblico", "davi", "golias",
                 "moisés", "moises", "noé", "noe", "josé", "jose", "jonas",
                 "daniel", "jesus", "cristo", "deus", "salmo", "apóstolo",
                 "apostolo", "profeta", "abraão", "abraao", "isaque",
                 "jacó", "jaco", "saul", "salomão", "salomao", "ester",
                 "rute", "sansão", "sansao", "gideão", "gideao", "elias",
                 "eliseu", "pedro", "paulo", "maria", "adoração", "fé"]),
    ("historia_real", ["histórias reais em 3d", "historias reais em 3d",
                       "história real em 3d", "historia real em 3d",
                       "história real que parece mentira",
                       "historia real que parece mentira",
                       "histórias reais que parecem mentira",
                       "historias reais que parecem mentira",
                       "história real", "historia real",
                       "parece mentira", "caso real"]),
    ("explicacao", ["explicação", "explicacao", "explique", "o que é",
                    "o que e", "entenda", "como funciona", "por que", "porque",
                    "curiosidade", "curiosidades", "você sabia", "voce sabia",
                    "fatos", "ciência", "ciencia", "espaço", "universo",
                    "oceano", "mistério", "misterio", "segredo"]),
    ("historia", ["história", "historia", "era uma vez", "conto", "fábula",
                  "fabula", "lenda", "narrativa", "crônica", "cronica"]),
]

_GENEROS = {  # compatibilidade: palavras por tipo (detecção por pontuação)
    tipo: palavras for tipo, palavras in _FRASES_TIPO
}


def detectar_tipo(prompt: str) -> str:
    """Detecta o tipo do vídeo pelo prompt. Frases explícitas primeiro,
    depois pontuação por palavras-chave. Retorna 'geral' se nada casar."""
    texto = prompt.lower()
    for tipo, frases in _FRASES_TIPO:
        if any(f in texto for f in frases):
            return tipo
    return "geral"


def _limpar_tipo_do_prompt(prompt: str, tipo: str) -> str:
    """Remove a marcação explícita de tipo do prompt para usar como tema."""
    texto = prompt.strip()
    for frase in _FRASES_TIPO_DICT.get(tipo, []):
        texto = re.sub(re.escape(frase), "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"^(faça|faca|fazer|crie|criar|gere|gerar)\s+(um|uma|o|a)?\s*"
                   r"(vídeo|video)?\s*(de|do|da|sobre)?\s*", "",
                   texto, flags=re.IGNORECASE).strip(" .,:-")
    # Se sobrou artigo/preposição solto no fim ("— uma", ", de"),
    # é resto da frase de tipo removida: corta também.
    texto = re.sub(r"\s*[—\-–]\s*(um|uma|a|o|de|do|da|em|no|na|com)\s*$",
                   "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\s+(um|uma|a|o|de|do|da|em|no|na|com)\s*$",
                   "", texto, flags=re.IGNORECASE)
    return texto.strip(" .,:-") or prompt.strip()


_FRASES_TIPO_DICT = dict(_FRASES_TIPO)

# Histórias bíblicas conhecidas: roteiro pronto, cena a cena.
# Cada cena: (texto narrado, descrição visual)
_HISTORIAS_BIBLICAS = {
    "davi": [
        (
            "Há muito tempo, em Israel, vivia um jovem pastor chamado Davi. "
            "Ele cuidava das ovelhas do pai, tocava harpa e ninguém imaginava "
            "o que Deus tinha preparado para ele.",
            "pastor jovem campo ovelhas por do sol",
        ),
        (
            "Naquele tempo, o exército de Israel enfrentava os filisteus, e um "
            "gigante chamado Golias desafiava os soldados todos os dias. "
            "Ele tinha quase três metros de altura e ninguém tinha coragem "
            "de lutar contra ele.",
            "gigante guerreiro armadura vale exército",
        ),
        (
            "Durante quarenta dias, Golias gritou insultos, e o medo tomou conta "
            "de todo o exército. Até o rei Saul, o homem mais alto de Israel, "
            "não teve coragem de enfrentá-lo.",
            "soldados medo acampamento montanhas",
        ),
        (
            "Davi foi levar comida para os irmãos no acampamento e ouviu o "
            "desafio do gigante. Ele não entendeu como ninguém defendia o nome "
            "de Deus, e disse: eu vou lutar contra ele.",
            "jovem pastor corajoso acampamento",
        ),
        (
            "Saul tentou vestir Davi com sua armadura, mas era pesada demais. "
            "Davi escolheu o que conhecia: seu cajado, sua funda e cinco "
            "pedrinhas lisas do riacho. Só isso.",
            "riacho pedras cajado pastor",
        ),
        (
            "Golias riu quando viu o rapaz se aproximando. Mas Davi respondeu "
            "com fé: você vem com espada e lança, mas eu venho em nome do "
            "Senhor. E girou a funda.",
            "pastor funda gigante confronto",
        ),
        (
            "A pedra voou certeira e atingiu a testa do gigante. Golias caiu "
            "de rosto no chão. O exército filisteu fugiu, e Israel venceu "
            "naquele dia.",
            "vitória luz céu campo batalha",
        ),
        (
            "A lição de Davi é simples: não é o tamanho do gigante que importa, "
            "e sim o tamanho da sua fé. Com Deus, até um pastor com uma funda "
            "derruba gigantes. E você, qual gigante precisa enfrentar hoje?",
            "amanhecer esperança montanhas luz",
        ),
    ],
    "moises": [
        (
            "Há muito tempo, o povo de Israel vivia escravo no Egito, trabalhando "
            "sem descanso. E Deus escolheu um homem improvável para libertá-los: "
            "Moisés, que tinha fugido para o deserto.",
            "deserto egito pirâmides sol",
        ),
        (
            "Um dia, Moisés viu algo que não podia explicar: uma sarça queimando "
            "sem se consumir. E do meio do fogo, Deus falou com ele: tira as "
            "sandálias, porque este lugar é santo.",
            "sarça fogo deserto noite",
        ),
        (
            "Deus mandou Moisés voltar ao Egito e dizer ao faraó: deixa o meu "
            "povo ir. Mas o faraó se recusou, e o coração dele se endureceu "
            "cada vez mais.",
            "palácio faraó egito colunas",
        ),
        (
            "Então vieram as dez pragas: a água virou sangue, vieram rãs, trevas "
            "e muito mais. Só depois da última praga, o faraó finalmente deixou "
            "o povo partir.",
            "egito rio trevas tempestade",
        ),
        (
            "Mas o faraó se arrependeu e mandou seu exército atrás de Israel. "
            "O povo ficou preso entre o exército e o Mar Vermelho, sem saída. "
            "Moisés então levantou o cajado, e o mar se abriu.",
            "mar vermelho aberto parede água",
        ),
        (
            "Israel atravessou em terra seca, e quando os egípcios tentaram "
            "seguir, as águas voltaram. O mar que parecia o fim virou o caminho "
            "da libertação.",
            "mar ondas povo travessia",
        ),
        (
            "A história de Moisés nos ensina que Deus abre mares quando não há "
            "caminho. O que parece impossível para nós é só o começo do milagre. "
            "Confie: o mar vai se abrir para você também.",
            "amanhecer mar esperança luz",
        ),
    ],
    "noe": [
        (
            "Há muito tempo, o mundo estava cheio de maldade, e Deus decidiu "
            "recomeçar tudo com um homem justo chamado Noé. Deus disse a ele: "
            "construa uma arca, porque vai chover como nunca choveu.",
            "campo céu nuvens construção madeira",
        ),
        (
            "Noé obedeceu, mesmo sem nunca ter visto chuva daquele jeito. Ele "
            "construiu uma arca enorme, de madeira, enquanto todos ao redor "
            "riam dele. Foram anos de trabalho e de fé.",
            "arca gigante madeira campo",
        ),
        (
            "Quando a arca ficou pronta, os animais vieram de dois em dois: "
            "leões, elefantes, pombas, ovelhas. Noé e sua família entraram, "
            "e Deus fechou a porta.",
            "animais arca campo por do sol",
        ),
        (
            "Então o céu se abriu. Choveu por quarenta dias e quarenta noites, "
            "e as águas cobriram até as montanhas mais altas. Mas dentro da "
            "arca, Noé e sua família estavam seguros.",
            "chuva tempestade dilúvio ondas",
        ),
        (
            "Depois de muitos meses, Noé soltou uma pomba, e ela voltou com um "
            "ramo de oliveira no bico. Era o sinal: a terra estava secando, "
            "e um novo começo estava chegando.",
            "pomba oliveira céu azul arco-íris",
        ),
        (
            "No arco-íris, Deus fez uma promessa: nunca mais destruiria a terra "
            "com um dilúvio. A história de Noé nos lembra que obedecer a Deus, "
            "mesmo quando ninguém entende, sempre vale a pena.",
            "arco-íris céu montanhas esperança",
        ),
    ],
    "jose": [
        (
            "José era o filho favorito de Jacó, e ganhou uma túnica colorida "
            "do pai. Isso despertou a inveja dos irmãos, que não suportavam "
            "mais os sonhos de José: neles, todos se curvavam diante dele.",
            "campo túnica colorida pastores",
        ),
        (
            "Um dia, os irmãos tiveram uma ideia cruel: venderam José como "
            "escravo para mercadores que iam para o Egito. Para o pai, "
            "disseram que ele tinha morrido.",
            "deserto caravana camelos",
        ),
        (
            "No Egito, José trabalhou na casa de Potifar e logo se destacou. "
            "Mas foi acusado injustamente e jogado na prisão. Mesmo lá, "
            "Deus estava com ele, e José não desistiu.",
            "palácio egito prisão",
        ),
        (
            "Na prisão, José interpretou os sonhos de dois servos do faraó, "
            "e tudo aconteceu como ele disse. Anos depois, o próprio faraó "
            "teve sonhos estranhos que ninguém conseguia explicar.",
            "sonho palácio faraó noite",
        ),
        (
            "José explicou: viriam sete anos de fartura e sete anos de fome. "
            "O faraó ficou tão impressionado que colocou José para governar "
            "todo o Egito, e ele guardou comida para salvar o povo.",
            "egito celeiros trigo fartura",
        ),
        (
            "Quando a fome chegou, os próprios irmãos de José foram ao Egito "
            "comprar comida, sem saber quem ele era. José perdoou todos eles "
            "e disse: vocês pensaram o mal, mas Deus transformou em bem.",
            "reencontro família perdão egito",
        ),
        (
            "A história de José ensina que Deus transforma até a traição em "
            "propósito. O que hoje parece o fim pode ser o começo do seu "
            "maior recomeço. Não desista.",
            "amanhecer egito esperança luz",
        ),
    ],
    "jonas": [
        (
            "Deus mandou Jonas pregar na cidade de Nínive, mas Jonas não queria "
            "ir. Ele pegou um navio para o lado oposto, tentando fugir de Deus. "
            "Mas dá para fugir de Deus?",
            "mar navio porto",
        ),
        (
            "No meio do mar, veio uma tempestade tão forte que o navio quase "
            "afundou. Os marinheiros descobriram que a causa era Jonas, e ele "
            "foi lançado ao mar.",
            "tempestade mar ondas navio",
        ),
        (
            "E então aconteceu algo inacreditável: um grande peixe engoliu Jonas. "
            "Ele ficou três dias e três noites dentro do peixe, e ali ele orou "
            "e se arrependeu.",
            "peixe grande mar azul profundezas",
        ),
        (
            "Deus mandou o peixe vomitar Jonas na praia, e deu a ele uma segunda "
            "chance. Dessa vez, Jonas foi a Nínive e pregou. E a cidade inteira "
            "se arrependeu.",
            "praia amanhecer cidade antiga",
        ),
        (
            "A história de Jonas lembra que Deus sempre dá uma segunda chance. "
            "Não importa o quanto você tenha fugido: quando você volta, Ele "
            "está lá, esperando.",
            "amanhecer mar esperança",
        ),
    ],
    "daniel": [
        (
            "Daniel era um jovem judeu levado cativo para a Babilônia. Mesmo "
            "longe de casa, ele decidiu não abrir mão da sua fé, nem quando "
            "isso podia custar sua vida.",
            "babilônia cidade antiga palácio",
        ),
        (
            "Por inveja, alguns homens armaram uma armadilha: convenceram o rei "
            "a assinar uma lei proibindo orar a qualquer deus por trinta dias. "
            "Quem desobedecesse seria jogado na cova dos leões.",
            "palácio trono leões",
        ),
        (
            "Daniel soube da lei, foi para casa, abriu a janela e orou três vezes "
            "ao dia, como sempre fazia. Ele não escondeu a fé, nem por um dia.",
            "janela oração quarto luz",
        ),
        (
            "Ele foi jogado na cova dos leões. Mas na manhã seguinte, o rei "
            "correu até lá e encontrou Daniel vivo: Deus tinha fechado a boca "
            "dos leões durante toda a noite.",
            "cova leões amanhecer",
        ),
        (
            "A história de Daniel mostra que a fé não se negocia. Mesmo na cova "
            "dos leões, Deus está com quem permanece fiel. E os leões não "
            "têm a última palavra.",
            "amanhecer leões luz esperança",
        ),
    ],
    "jaco": [
        (
            "Jacó era filho de Isaque e neto de Abraão, e desde jovem já mostrava "
            "que era esperto demais. Ele trocou um prato de lentilhas pela bênção "
            "do irmão Esaú e depois enganou o pai para ficar com a bênção maior. "
            "Mas o preço veio rápido: teve que fugir de casa.",
            "deserto noite céu estrelas tenda",
        ),
        (
            "Na fuga, Jacó dormiu no meio do deserto com uma pedra de travesseiro. "
            "E sonhou com uma escada que ligava a terra ao céu, com anjos subindo "
            "e descendo. Deus falou com ele ali: eu estou com você e vou te "
            "trazer de volta para esta terra.",
            "escada céu anjos noite estrelas",
        ),
        (
            "Jacó acordou e disse: este lugar é a casa de Deus. Ele chamou o "
            "lugar de Betel e prometeu que, se Deus cuidasse dele, o Senhor "
            "seria o seu Deus. A escada do céu virou o começo de tudo.",
            "amanhecer deserto pedra altar",
        ),
        (
            "Na casa do tio Labão, Jacó trabalhou sete anos por Raquel, mas foi "
            "enganado e recebeu Lia. Trabalhou mais sete anos, e no total foram "
            "quatorze anos de trabalho por amor. E Deus abençoou tudo o que "
            "ele fazia.",
            "campo ovelhas pastor rebanho",
        ),
        (
            "Depois de muitos anos, Jacó voltou para casa com esposas, filhos e "
            "um rebanho enorme. Mas tinha medo de encontrar Esaú, que tinha "
            "jurado vingança. Na noite antes do reencontro, ele ficou sozinho "
            "no vau do rio Jaboque.",
            "caravana deserto camelos rio",
        ),
        (
            "Naquela noite, um anjo lutou com Jacó até o amanhecer. Jacó não "
            "soltou: só te deixo se me abençoares. O anjo tocou a sua coxa, "
            "mas Jacó saiu dali abençoado e com um nome novo: Israel, aquele "
            "que luta com Deus.",
            "luta noite rio anjo luz",
        ),
        (
            "No dia seguinte, Esaú veio ao encontro dele. Mas em vez de vingança, "
            "houve abraço e perdão. Os dois irmãos choraram juntos. O passado "
            "que parecia perdido virou reconciliação.",
            "reencontro irmãos abraço deserto",
        ),
        (
            "Jacó teve doze filhos, que viraram as doze tribos de Israel. O "
            "enganador virou pai de uma nação inteira. A história de Jacó "
            "ensina que Deus não desiste de ninguém: até quem erra feio pode "
            "recomeçar e virar bênção. E você, o que precisa recomeçar hoje?",
            "família filhos campo amanhecer",
        ),
    ],
}


def detectar_genero(prompt: str) -> str:
    """Detecta o gênero do vídeo a partir das palavras do prompt."""
    texto = prompt.lower()
    for genero, palavras in _GENEROS.items():
        for palavra in palavras:
            if palavra in texto:
                return genero
    return "geral"


def _chave_historia_biblica(prompt: str):
    """Devolve a chave da história bíblica conhecida, se o prompt citar uma."""
    texto = prompt.lower()
    for chave in _HISTORIAS_BIBLICAS:
        if chave in texto:
            return chave
    # sinônimos comuns
    if "golias" in texto or "davi" in texto:
        return "davi"
    if "jacó" in texto or "jaco" in texto:
        return "jaco"
    if "mar vermelho" in texto or "moises" in texto or "moisés" in texto:
        return "moises"
    if "arca" in texto or "noé" in texto or re.search(r"\bnoe\b", texto):
        return "noe"
    if "josé" in texto or re.search(r"\bjose\b", texto):
        return "jose"
    if "jonas" in texto:
        return "jonas"
    if "daniel" in texto:
        return "daniel"
    if "egito" in texto and ("sonho" in texto or "fara" in texto):
        return "jose"
    if "baleia" in texto or "peixe" in texto:
        return "jonas"
    if "leões" in texto or "leoes" in texto:
        return "daniel"
    return None


def _palavras(texto: str) -> int:
    return len(re.findall(r"\w+", texto))


def _estimar_duracao(texto: str) -> float:
    """Duração estimada da narração em segundos."""
    return max(4.0, _palavras(texto) / PALAVRAS_POR_MINUTO * 60)


# ---------------------------------------------------------------------------
# Templates genéricos por tipo
# Cada função recebe o tema (o prompt limpo) e devolve
# (titulo, gancho, [(texto narrado, descrição visual), ...]).
# O tom, a estrutura e o vocabulário mudam com o tipo do vídeo.
# ---------------------------------------------------------------------------

def _tpl_motivacional(tema):
    return (
        "A força que existe dentro de você",
        "Você já sentiu que está prestes a desistir? Então escuta isso.",
        [
            ("Você já sentiu que está prestes a desistir? Que o peso está "
             "grande demais? Então escuta isso, porque essa mensagem é para você.",
             "amanhecer montanhas luz esperança"),
            ("Todo mundo que chegou longe já pensou em parar. A diferença entre "
             "quem vence e quem desiste não é talento: é continuar um dia de cada vez.",
             "trilha montanha caminhada"),
            ("Os dias difíceis não são o fim da sua história. Eles são o treino. "
             "É na dificuldade que a sua força é construída, mesmo quando você "
             "não percebe.",
             "tempestade montanhas chuva"),
            ("Pense em tudo que você já superou até aqui. Você já venceu dias que "
             "achava que não ia vencer. E vai vencer esse também.",
             "por do sol campo luz"),
            ("Não precisa fazer tudo hoje. Só precisa dar o próximo passo. Um passo "
             "pequeno, mas na direção certa, muda tudo com o tempo.",
             "caminho floresta luz"),
            ("A disciplina vence a motivação, porque a motivação passa e a "
             "disciplina fica. Levante, faça o que precisa ser feito, e repita "
             "amanhã. É assim que se constrói uma vida nova.",
             "amanhecer cidade luz"),
            ("Então, não desista agora. O seu futuro está sendo construído nas "
             "escolhas de hoje. Levante a cabeça e continue. Você consegue.",
             "amanhecer montanhas esperança luz"),
        ],
    )


def _tpl_historia(tema):
    return (
        tema[:60].capitalize() if tema else "Uma história para ouvir",
        "Fica até o fim, porque essa história tem uma lição que você não vai esquecer.",
        [
            ("Tudo começa em um lugar comum, com pessoas comuns, vivendo um dia "
             "comum. Mas foi nesse dia comum que tudo começou a mudar.",
             "cidade dia rua pessoas"),
            ("Um acontecimento inesperado virou tudo de cabeça para baixo. De "
             "repente, nada mais era como antes, e uma escolha precisava ser feita.",
             "tempestade cidade mudança"),
            ("A decisão não foi fácil. Havia medo, dúvida e vozes dizendo para "
             "desistir. Mas também havia algo mais forte: a esperança.",
             "encruzilhada caminho neblina"),
            ("Passo a passo, a situação começou a mudar. O que parecia impossível "
             "foi ficando possível, e a coragem foi crescendo a cada dia.",
             "amanhecer caminho luz"),
            ("E no final, a lição ficou clara: as maiores mudanças começam com "
             "uma única decisão. E você, qual decisão precisa tomar hoje?",
             "por do sol montanhas esperança"),
        ],
    )


def _tpl_fabula(tema):
    return (
        "Uma história para o coração",
        "Era uma vez, em um lugar muito distante...",
        [
            ("Era uma vez, em um lugar muito distante, onde a floresta era verde "
             "e o rio cantava o dia todo. Lá viviam amigos que aprenderam uma "
             "lição para sempre.",
             "floresta rio verde animais"),
            ("Um dia, um dos amigos percebeu que tinha um problema: ele sempre "
             "queria ser o mais rápido, o mais forte, o melhor em tudo. E isso "
             "estava afastando todo mundo dele.",
             "floresta clareira animais"),
            ("Então aconteceu algo inesperado. Uma tempestade chegou, e todos "
             "precisaram se ajudar. Foi aí que ele entendeu: sozinho, ninguém "
             "chega longe.",
             "tempestade floresta chuva"),
            ("Os amigos se uniram, cada um com o seu talento, e juntos passaram "
             "pela tempestade. O rápido correu, o forte carregou, o esperto "
             "guiou. E todos chegaram em segurança.",
             "floresta sol amigos"),
            ("No final, ele aprendeu a lição mais bonita: a verdadeira força não "
             "está em ser melhor que os outros, e sim em caminhar junto com eles. "
             "E viveram felizes, como bons amigos.",
             "por do sol floresta paz"),
        ],
    )


def _tpl_tutorial(tema):
    t = tema or "isso"
    return (
        f"Como fazer {t} — passo a passo",
        f"Você quer aprender {t}? Fica até o fim que eu vou te mostrar o passo a passo completo.",
        [
            (f"Você quer aprender {t}? Então fica até o fim, porque hoje eu vou "
             f"te mostrar o passo a passo completo, do zero, sem complicação.",
             "mesa trabalho claro ferramentas luz"),
            ("Antes de começar, anota o que você vai precisar. Não é quase nada, "
             "e provavelmente você já tem tudo em casa. Deixa tudo separado "
             "antes de começar.",
             "mesa trabalho materiais claro"),
            (f"O passo número um de {t} é entender o básico. Sem pressa: se você "
             "fizer essa parte com calma, todo o resto fica muito mais fácil.",
             "mesa trabalho mãos claro"),
            (f"Agora vem o passo dois. Aqui é onde a maioria das pessoas erra, "
             f"então presta atenção: faça exatamente como eu vou dizer, e não "
             "pule essa parte.",
             "mesa trabalho detalhe claro"),
            (f"Passo três: é hora de colocar a mão na massa. Repete comigo, no seu "
             f"ritmo, e vê como {t} começa a tomar forma.",
             "mesa trabalho criação claro"),
            ("Uma dica importante: se algo não der certo de primeira, não desiste. "
             "Volta um passo, confere de novo e tenta mais uma vez. Todo mundo "
             "erra no começo.",
             "mesa trabalho luz ideia"),
            (f"Pronto! Agora você já sabe {t}. Se esse passo a passo te ajudou, "
             "deixa o like, se inscreve no canal e me conta nos comentários o "
             "que você quer aprender no próximo vídeo.",
             "por do sol celebração luz"),
        ],
    )


def _tpl_terror(tema):
    t = tema or "essa história"
    return (
        f"Terror: {t}",
        "Era uma noite como qualquer outra... até que algo mudou. Não assista sozinho.",
        [
            ("Era uma noite como qualquer outra. A rua estava vazia, o vento "
             "soprava frio, e ninguém imaginava o que estava prestes a acontecer.",
             "noite escuro rua névoa lua"),
            (f"Tudo começou com {t}. No começo parecia só impressão, um barulho "
             "distante, uma sombra no canto do olho. Mas não era impressão.",
             "noite escuro casa janela lua"),
            ("Os sinais foram ficando mais claros. Uma porta que se abre sozinha. "
             "Um passo no corredor vazio. Um sussurro chamando pelo nome. E "
             "ninguém mais estava na casa.",
             "noite escuro corredor porta"),
            ("O relógio marcou três da manhã. A hora em que o silêncio pesa mais. "
             "E foi então que a porta do quarto rangeu... devagar... sozinha.",
             "noite escuro relógio porta"),
            ("Quando a luz acendeu, não havia ninguém. Só uma marca no chão, e um "
             "bilhete com uma única frase: eu estou aqui desde sempre.",
             "noite escuro chão marca"),
            ("Até hoje ninguém explica o que aconteceu naquela casa. E se você "
             "ouvir um barulho hoje à noite... não olha para trás. Você teria "
             "coragem de voltar lá?",
             "noite escuro casa lua névoa"),
        ],
    )


def _tpl_comedia(tema):
    t = tema or "essa situação"
    return (
        f"Comédia: {t}",
        "Se você já passou por isso, vai se identificar. E se não passou... espera só.",
        [
            (f"Imagina a cena: tudo normal, um dia comum, quando de repente "
             f"acontece {t}. E aí, meu amigo, o caos começou.",
             "dia colorido rua confusão"),
            ("A primeira reação foi fingir que estava tudo bem. Sorriso amarelo, "
             "cabeça erguida, e por dentro um grito de socorro. Todo mundo já "
             "fez isso, não adianta negar.",
             "dia colorido pessoas risada"),
            ("Aí a situação só piorou. Cada tentativa de consertar deixava tudo "
             "dez vezes pior. Era como tentar apagar fogo com gasolina.",
             "dia colorido bagunça"),
            ("E no pior momento possível, claro, apareceu justamente aquela pessoa "
             "que não podia ver aquilo. O timing da vergonha é sempre perfeito.",
             "dia colorido encontro surpresa"),
            (f"No final, {t} virou a melhor história para contar. Porque no fundo, "
             "os maiores micos são as melhores lembranças. E você, já passou "
             "por algo assim? Conta nos comentários.",
             "por do sol risada amigos"),
        ],
    )


def _tpl_propaganda(tema):
    t = tema or "esse produto"
    return (
        f"{t} — você precisa conhecer",
        f"Você já imaginou resolver isso de uma vez? Conheça {t}.",
        [
            (f"Você já passou por isso? Aquela sensação de que falta alguma coisa, "
             f"de que podia ser mais fácil? Pois é. Eu também. Até conhecer {t}.",
             "produto destaque luz cidade"),
            (f"{t} foi feito para você. Simples, direto e pensado para o seu dia "
             "a dia. Sem complicação, sem enrolação: é só usar e sentir a diferença.",
             "produto destaque claro luz"),
            ("Os benefícios são claros: mais tempo para você, mais praticidade e "
             "um resultado que você percebe logo no primeiro uso. Não é promessa "
             "vazia, é resultado de verdade.",
             "produto destaque benefícios luz"),
            ("E não sou só eu que estou falando. Quem já usa, recomenda. Quem já "
             "experimentou, não volta atrás. A prova está em cada pessoa que "
             "mudou a rotina com isso.",
             "produto destaque pessoas cidade"),
            (f"E hoje tem uma condição especial para você que está assistindo. Mas "
             f"corre, porque é por tempo limitado. Clica no link e garanta {t} agora.",
             "produto destaque oferta luz"),
            (f"Não deixa para depois. {t} pode ser exatamente o que faltava. "
             "Clica, garante o seu e depois me conta o que achou.",
             "produto destaque celebração luz"),
        ],
    )


def _tpl_explicacao(tema):
    t = tema or "esse assunto"
    return (
        f"{t} — explicado de um jeito simples",
        f"Você sabe o que é {t}? Hoje eu vou explicar de um jeito que qualquer pessoa entende.",
        [
            (f"Você sabe o que é {t}? Pode parecer complicado, mas hoje eu vou "
             "explicar de um jeito tão simples que qualquer pessoa entende. "
             "Fica até o fim.",
             "livro lâmpada céu azul"),
            (f"A ideia básica de {t} é simples: por trás de algo que parece "
             "difícil, existe uma lógica clara. E quando você entende essa "
             "lógica, tudo faz sentido.",
             "livro lâmpada ideia"),
            ("Pensa num exemplo do dia a dia. É como uma coisa que você já faz "
             "sem perceber. Quando você percebe essa ligação, o assunto deixa "
             "de ser um mistério.",
             "cidade dia a dia pessoas"),
            ("E tem mais: quando você entende o básico, consegue entender os "
             "detalhes. Cada parte se encaixa na outra, como peças de um "
             "quebra-cabeça.",
             "livro lâmpada quebra-cabeça"),
            (f"Resumindo: {t} não é um bicho de sete cabeças. Agora que você "
             "entendeu, compartilha com alguém que também precisa saber. E me "
             "diz: qual assunto você quer que eu explique no próximo vídeo?",
             "por do sol céu luz"),
        ],
    )


def _tpl_receita(tema):
    t = tema or "essa receita"
    return (
        f"Receita: {t}",
        f"Hoje eu vou te ensinar {t}, fácil, rápido e com gostinho de quero mais.",
        [
            (f"Hoje eu vou te ensinar {t}. É fácil, é rápido e fica com um "
             "gostinho de quero mais. Já separa os ingredientes que a gente "
             "começa agora.",
             "cozinha panela calor"),
            ("Você vai precisar de poucos ingredientes, e provavelmente já tem "
             "quase tudo em casa. Anota aí: os principais, mais um toque "
             "especial que faz toda a diferença.",
             "cozinha ingredientes mesa"),
            ("Primeiro passo: prepara tudo antes de ligar o fogo. Corta, mede e "
             "deixa tudo à mão. Cozinhar com calma é metade do sucesso.",
             "cozinha preparo mesa"),
            ("Agora vem o preparo. Mistura com calma, sente o cheiro subindo e "
             "não tenha pressa: o ponto certo aparece quando você menos espera.",
             "cozinha panela vapor"),
            ("Uma dica de ouro: o segredo está no final. Um descanso de poucos "
             "minutos antes de servir muda completamente o resultado.",
             "cozinha prato final"),
            (f"E está pronto! {t} servido, bonito e delicioso. Se fizer aí na "
             "sua casa, me conta nos comentários como ficou. Bom apetite!",
             "cozinha mesa prato"),
        ],
    )


def _tpl_noticia(tema):
    t = tema or "essa notícia"
    return (
        f"Notícia: {t}",
        f"Atenção: {t}. Veja o que aconteceu.",
        [
            (f"Atenção, porque {t} está dando o que falar. Aconteceu agora, e "
             "eu vou te contar tudo o que se sabe até o momento.",
             "cidade noite microfone"),
            ("O que aconteceu foi o seguinte: os fatos começaram a aparecer e, "
             "em pouco tempo, todo mundo estava falando sobre isso. Vamos aos "
             "detalhes.",
             "cidade dia rua movimento"),
            ("Para entender, é preciso voltar um pouco no tempo. O contexto "
             "mostra que isso não surgiu do nada: havia sinais de que algo "
             "assim poderia acontecer.",
             "cidade arquivo contexto"),
            ("A repercussão foi imediata. Nas redes, nas ruas, nos grupos: todo "
             "mundo tem uma opinião. E as opiniões estão bem divididas.",
             "cidade pessoas debate"),
            ("E agora, o que vem por aí? Os próximos passos devem trazer mais "
             "respostas. Assim que houver novidade, eu volto aqui para te "
             "contar. Fica ligado.",
             "cidade noite luz"),
        ],
    )


def _tpl_gameplay(tema):
    t = tema or "esse jogo"
    return (
        f"Gameplay: {t}",
        f"Hoje é {t}, e eu vou te mostrar o momento mais insano dessa partida.",
        [
            (f"Salve, galera! Hoje é {t}, e eu vou te mostrar o momento mais "
             "insano dessa partida. Já deixa o like que o vídeo promete.",
             "neon controle videogame"),
            ("Tudo começou normal. Eu estava jogando tranquilo, sem esperar nada "
             "demais, quando do nada a partida virou de cabeça para baixo.",
             "neon jogo tela"),
            (f"E aí aconteceu {t} no melhor momento possível. Foi tão absurdo "
             "que eu precisei ver o replay três vezes para acreditar.",
             "neon jogo explosão"),
            ("Analisando com calma, dá para ver que não foi sorte: foi leitura "
             "de jogo. Posicionamento, paciência e o timing certo na hora "
             "certa. É assim que se vence.",
             "neon controle estratégia"),
            (f"E a dica final para você que joga {t}: treina esse movimento, "
             "porque ele muda o jogo. Se curtiu, se inscreve e comenta qual "
             "jogo você quer ver no próximo vídeo.",
             "neon celebração vitória"),
        ],
    )


def _tpl_curiosidade(tema):
    return (
        "Você sabia disso?",
        "Você sabia que existe algo que quase ninguém conhece? Fica até o fim.",
        [
            ("Você sabia que existe algo que quase ninguém conhece, e que muda "
             "completamente a forma de olhar para o mundo? Fica até o fim, que "
             "eu vou te contar.",
             "céu estrelas universo"),
            ("A primeira coisa surpreendente é que, por trás de algo que parece "
             "simples, existe uma história enorme, cheia de detalhes que passam "
             "despercebidos no dia a dia.",
             "livro antigo lupa mistério"),
            ("Os cientistas e pesquisadores levaram anos para entender tudo isso. "
             "E cada descoberta nova abria uma porta para outra pergunta ainda "
             "maior.",
             "laboratório ciência telescópio"),
            ("E o mais incrível: isso afeta a sua vida todos os dias, mesmo que "
             "você nunca tenha percebido. Agora que você sabe, vai olhar tudo "
             "de outro jeito.",
             "cidade dia a dia pessoas"),
            ("Se você gostou dessa curiosidade, compartilha com alguém que também "
             "vai se surpreender. E me diz nos comentários: você já sabia disso?",
             "por do sol céu luz"),
        ],
    )


def _tpl_contador(tema):
    """Formato original 'regra do mundo + contador que escala'.

    Modela só a estrutura (premissa imediata, contador visível subindo,
    cenas curtas de escalada, twist e tela-capa com número), com
    personagens e roteiro originais a partir do tema do usuário.
    """
    tema_limpo = tema.strip().strip(".") or "cada atitude virasse dinheiro"
    return (
        "O contador do Léo",
        "Neste mundo, cada atitude vira dinheiro na sua cabeça. Olha o contador!",
        [
            ("Neste mundo, cada atitude vira dinheiro na sua cabeça. "
             "O Léo descobriu isso do jeito mais estranho: ajudou uma "
             "senhora na rua e, do nada, apareceu um contador brilhando. "
             f"A regra era simples: {tema_limpo}.",
             "contador rua cidade etiqueta Leo saldo 10 ganho 10 calendario"),
            ("No começo era só trocado. Ele devolveu um guarda-chuva "
             "esquecido no mercado e o contador pulou de novo. "
             "A fila inteira parou para olhar, porque ninguém entendia "
             "de onde vinha aquele dinheiro.",
             "contador mercado fila etiqueta Leo saldo 60 ganho 50 celular saldo"),
            ("Aí o Léo testou uma atitude maior: organizou a festa da "
             "escola inteira, com bolo, música e todo mundo ajudando. "
             "O contador explodiu em moedas e confetes, e ele gritou: "
             "\"Eu vou ficar rico fazendo o bem!\"",
             "contador escola festa bolo etiqueta Leo saldo 260 ganho 200 balao"),
            ("Mas tinha um preço escondido. Quando ele tentou forçar a "
             "barra só pelo dinheiro, o contador travou, os amigos "
             "afastaram e a tela mostrou um aviso enorme: atitude sem "
             "coração não vale nada.",
             "contador rua twist etiqueta Leo saldo 260 pensamento"),
            ("Então o Léo mudou o jogo. Ajudou sem olhar para o contador, "
             "dividiu o prêmio com a turma e, justamente aí, o número "
             "disparou de um jeito que ninguém esperava.",
             "contador cidade festa etiqueta Leo saldo 1260 ganho 1000"),
            ("No fim, o contador marcou mil duzentos e sessenta reais. "
             "Mas o maior prêmio não foi o dinheiro: foi descobrir que "
             "a regra do mundo recompensa quem faz o bem de verdade. "
             "E você, faria o mesmo?",
             "contador capa final saldo 1260 total final"),
        ],
    )


def _tpl_historia_real(tema):
    """Molde 'Histórias Reais em 3D': história real que parece mentira,
    em 10 minutos, com gancho nos primeiros segundos e retenção por
    capítulos: cada capítulo termina numa virada ou pergunta aberta, e
    a prova/registro só aparece perto do fim.

    Caso conhecido do catálogo (Vesna Vulović) usa fatos públicos
    conferidos (Guinness/Wikipédia): queda de 10.160 m em 26/01/1972,
    voo JAT 367, única sobrevivente entre 28, coma de 27 dias,
    16 meses de hospital e recorde reconhecido em 1985 — incluindo a
    dúvida levantada em 2009, para não vender certeza onde há debate.
    Tema livre usa a mesma estrutura de capítulos em volta do tema que
    o usuário escreveu, sem inventar números nem nomes novos.
    """
    tema_limpo = tema.strip().strip(".") or "uma história real inacreditável"
    texto_busca = tema_limpo.lower()
    if (re.search(r"\b(vesna|vulovic|vulović)\b", texto_busca)
            or (any(p in texto_busca for p in ("10.160", "10160"))
                and re.search(r"\b(mulher|comissária|comissaria|ela)\b",
                              texto_busca))):
        return (
            "Ela caiu de 10.160 metros sem paraquedas — e viveu",
            "Ela caiu de mais de dez quilômetros de altura, sem paraquedas, "
            "e sobreviveu. E o detalhe mais absurdo nem é a queda.",
            [
                ("Ela caiu de dez mil, cento e sessenta metros de altura, "
                 "sem paraquedas, e sobreviveu. Isso não é lenda de "
                 "internet: é recorde mundial registrado. O nome dela era "
                 "Vesna Vulović, comissária de bordo, e a história dela "
                 "parece mentira do começo ao fim. Mas fica até o final, "
                 "porque o detalhe mais absurdo não é a queda. É o motivo "
                 "de ela estar naquele avião. E tem mais: anos depois, "
                 "gente tentou provar que nada disso aconteceu do jeito "
                 "que foi contado. Capítulo um: a mulher que não devia "
                 "estar lá.",
                 "cidade rua pessoas heroina capitulo 1 medidor 10160 metros"),
                ("Vesna trabalhava como comissária numa companhia aérea "
                 "iugoslava, e naquele dia ela nem estava escalada para "
                 "aquele voo. Segundo o relato dela mesma, anos depois, "
                 "houve uma confusão de nomes: outra comissária também se "
                 "chamava Vesna, e foi a nossa Vesna que acabou embarcando "
                 "no lugar da colega. Pensa nisso por um segundo. Uma "
                 "troca de escala, um nome repetido, e o destino dela "
                 "mudou para sempre. Se a escala tivesse saído certa, "
                 "ninguém conheceria esse nome. Mas o avião já estava "
                 "preparado para decolar, e ninguém ali sabia o que vinha.",
                 "cidade rua pessoas heroina capitulo 2"),
                ("Era vinte e seis de janeiro de mil novecentos e setenta "
                 "e dois. O voo trezentos e sessenta e sete saiu de "
                 "Estocolmo rumo a Belgrado, com escala em Copenhague. A "
                 "bordo, vinte e oito pessoas entre passageiros e "
                 "tripulação. Um voo comum, numa rota comum, num dia de "
                 "inverno comum. Vesna fazia o trabalho dela no corredor, "
                 "servindo os passageiros, sem imaginar que aquele seria "
                 "o voo mais famoso da história da aviação. Lá fora, a "
                 "mais de dez quilômetros de altura, o frio era mortal e "
                 "o ar era rarefeito demais para respirar. E foi exatamente "
                 "ali que tudo explodiu.",
                 "cidade rua carro heroina capitulo 3"),
                ("Uma bomba explodiu no compartimento de bagagem da frente "
                 "e partiu o avião no ar, sobre as montanhas da então "
                 "Tchecoslováquia. Não houve aviso, não houve tempo de "
                 "reagir, não houve pouso de emergência. Num segundo, era "
                 "um avião voando. No outro, eram destroços caindo do céu. "
                 "Das vinte e oito pessoas a bordo, vinte e sete morreram. "
                 "Só uma sobreviveu. E aqui começa a parte que ninguém "
                 "consegue explicar direito até hoje: como é que uma "
                 "pessoa cai de mais de dez quilômetros, sem paraquedas, "
                 "e ainda chega viva ao chão? A resposta envolve sorte, "
                 "neve e um carrinho de comida.",
                 "campo floresta arvores heroina capitulo 4"),
                ("Segundo os relatos oficiais, Vesna ficou presa dentro de "
                 "um pedaço da fuselagem, segurada por um carrinho de "
                 "alimentos, e desceu junto com aquela parte do avião. "
                 "Médicos depois levantaram outra hipótese: ela tinha a "
                 "pressão naturalmente baixa, o que pode ter feito ela "
                 "desmaiar rápido quando a cabine despressurizou, "
                 "protegendo o coração no impacto. Nada disso é certeza "
                 "absoluta, é a melhor explicação que encontraram. O fato "
                 "é um só: ela caiu de dez mil, cento e sessenta metros. "
                 "E o chão, naquele dia, estava coberto de neve.",
                 "campo floresta neve heroina capitulo 5"),
                ("O pedaço da fuselagem caiu numa encosta de floresta "
                 "coberta de neve, perto de uma vila chamada Srbská "
                 "Kamenice. As árvores e a neve funda podem ter amortecido "
                 "parte do impacto, como uma almofada gigante e gelada. "
                 "Mesmo assim, era para ser impossível. Equipes de resgate "
                 "chegaram esperando só encontrar destroços e corpos. E foi "
                 "aí que um morador da vila, Bruno Honke, ouviu algo que "
                 "gelou todo mundo: gritos vindos do meio dos destroços. "
                 "Alguém estava vivo lá dentro. E esse alguém era Vesna.",
                 "campo floresta neve heroina capitulo 6"),
                ("Ela foi retirada dos destroços ainda viva, mas em estado "
                 "gravíssimo. Fratura no crânio, três vértebras quebradas, "
                 "as duas pernas quebradas, costelas quebradas e a bacia "
                 "fraturada. Ela ficou temporariamente paralisada da "
                 "cintura para baixo. Para você ter ideia da violência da "
                 "queda, os médicos ficaram chocados só de ela ter pulso. "
                 "Vesna entrou em coma e ficou vinte e sete dias apagada, "
                 "entre a vida e a morte, sem saber que tinha virado a "
                 "única sobrevivente de um desastre que matou todo o "
                 "resto. E quando ela acordou, a luta de verdade começou.",
                 "interior quarto noite heroina capitulo 7"),
                ("Acordar foi só o começo. Vesna passou dezesseis meses no "
                 "hospital, entre cirurgias, dor e fisioterapia. Ela "
                 "precisou reaprender a andar, passo a passo, como uma "
                 "criança, carregando as marcas da queda no corpo para o "
                 "resto da vida. Muita gente, no lugar dela, nunca mais "
                 "entraria num avião. Ela voltou a trabalhar na companhia "
                 "aérea, num cargo em terra, e virou uma heroína nacional "
                 "na Iugoslávia. Mas a história não parou aí, porque o "
                 "mundo inteiro queria saber: aquilo tinha sido mesmo a "
                 "maior queda já sobrevivida por um ser humano?",
                 "interior quarto heroina capitulo 8"),
                ("Em mil novecentos e oitenta e cinco, o Guinness, o livro "
                 "dos recordes, reconheceu oficialmente: Vesna Vulović "
                 "detém o recorde mundial da maior queda sobrevivida sem "
                 "paraquedas, dez mil, cento e sessenta metros. Ela "
                 "recebeu a homenagem numa festa de gala em Londres, das "
                 "mãos de Paul McCartney, o ex-Beatle. Imagina a cena: a "
                 "mulher que caiu do céu recebendo um prêmio por continuar "
                 "viva. O recorde dela superou o de outros sobreviventes "
                 "famosos de quedas em guerras. E até hoje, ninguém passou "
                 "disso. Mas espera, porque essa história ainda tem uma "
                 "virada que quase apagou tudo.",
                 "cidade rua festa pessoas heroina capitulo 9"),
                ("Em dois mil e nove, mais de trinta e cinco anos depois, "
                 "jornalistas levantaram uma teoria polêmica: e se o avião "
                 "tivesse se partido bem mais baixo, depois de uma descida "
                 "de emergência, e a altitude oficial fosse um exagero? "
                 "Eles mesmos admitiram que as provas eram circunstanciais, "
                 "e a autoridade de aviação tcheca rejeitou a teoria. O "
                 "registro oficial continua de pé, e o recorde também. Eu "
                 "te conto os dois lados porque aqui a gente não vende "
                 "mentira: vende história real, com a dúvida junto. E "
                 "mesmo na versão mais baixa da teoria, ela ainda teria "
                 "sobrevivido a algo impossível.",
                 "cidade rua pessoas heroina capitulo 10"),
                ("Vesna viveu até dois mil e dezesseis, quando morreu aos "
                 "sessenta e seis anos, em Belgrado. Ela carregou as "
                 "sequelas da queda pelo resto da vida, andando com uma "
                 "leve dificuldade, mas viveu mais de quarenta anos depois "
                 "do dia em que caiu do céu. Pensa no tamanho disso: uma "
                 "troca de nome colocou ela naquele voo, uma explosão "
                 "derrubou o avião, e neve, árvores, um carrinho de comida "
                 "e um corpo que desmaiou na hora certa seguraram ela "
                 "viva. É o tipo de história que, se fosse filme, você "
                 "diria que o roteirista exagerou.",
                 "cidade rua por do sol heroina capitulo 11"),
                ("Então fica a pergunta que vale o vídeo inteiro: foi "
                 "sorte, foi milagre ou foi o corpo humano fazendo algo "
                 "que a ciência ainda não explica direito? Comenta aí o "
                 "que você acha, porque eu quero ler a sua teoria. E se "
                 "você gosta de história real que parece mentira, se "
                 "inscreve no canal: toda semana tem uma história nova, "
                 "em animação três D, contada até o fim, sem inventar "
                 "nada. A próxima já está a caminho, e eu garanto uma "
                 "coisa: você também vai achar que é mentira. Até lá, e "
                 "obrigado por ficar até o final.",
                 "cidade rua pessoas festa heroina capitulo 12"),
            ],
        )
    # Tema livre: mesma estrutura de retenção em 12 capítulos, em volta
    # do tema do usuário, sem inventar nomes, datas ou números novos.
    numero = re.search(r"(\d[\d.]*)\s*(metros|km|quilômetros|quilometros|"
                       r"anos|dias|horas|vezes|reais)", texto_busca)
    medidor = (f" medidor {numero.group(1).replace('.', '')} "
               f"{numero.group(2)}" if numero else "")
    titulo = tema_limpo[0].upper() + tema_limpo[1:]
    return (
        f"{titulo} — a história real que parece mentira",
        f"Segundo quem conta, aconteceu de verdade: {tema_limpo}. E o detalhe final é "
        "o mais absurdo de todos.",
        [
            (f"Segundo quem conta, isso aconteceu de verdade: {tema_limpo}. Se alguém te "
             "contasse essa história numa roda de conversa, você ia rir e "
             "dizer que é mentira. Segundo o relato de quem conta, ela "
             "tem um detalhe no final que muda tudo o que você pensou até "
             "aqui. Então fica até o fim, porque cada capítulo dessa "
             "história vira o jogo. Capítulo um: como tudo começou, do "
             "jeito mais comum possível. Porque as histórias mais "
             "impossíveis quase sempre começam num dia normal, com gente "
             "normal, sem nenhum sinal do que vem depois.",
             f"cidade rua pessoas capitulo 1{medidor}"),
            ("Segundo o relato, antes do absurdo existia uma vida comum. A pessoa dessa "
             "história tinha rotina, tinha planos e tinha certeza de que "
             "aquele dia seria igual a todos os outros. É exatamente aí "
             "que a história real pega a gente: ninguém acorda pensando "
             "que vai viver o dia mais inacreditável da própria vida. "
             "Pequenas decisões foram se empilhando, uma atrás da outra, "
             "sem ninguém perceber que cada uma empurrava o destino um "
             "passo mais perto do impossível. E a primeira virada veio "
             "disfarçada de coincidência boba.",
             "cidade rua pessoas capitulo 2"),
            ("No relato, a coincidência parecia pequena demais para importar. Um "
             "atraso, um caminho diferente, uma decisão tomada "
             "em segundos. Na hora, ninguém prestou atenção. Mas olhando "
             "para trás, é esse detalhe que separa quem viveu a história "
             "de quem só ouviu falar dela. Se uma única peça tivesse "
             "saído diferente, nada do que vem agora teria acontecido. "
             "Guarda isso, porque no capítulo final esse detalhe volta, "
             "e volta com um peso que ninguém esperava. Por enquanto, o "
             "dia seguia normal. Normal demais.",
             "cidade rua carro capitulo 3"),
            ("Segundo quem conta, então chegou o ponto sem volta. Aquele momento em que não "
             "dá mais para desfazer, não dá mais para voltar atrás, e a "
             "única saída é atravessar. Quem estava lá conta que o tempo "
             "pareceu desacelerar, do jeito que acontece quando o cérebro "
             "entende que algo enorme está acontecendo. O coração dispara, "
             "o som some, e cada segundo vira uma eternidade. É aqui que "
             "a maioria das histórias termina mal. Mas essa não é a "
             "maioria das histórias, e o que aconteceu nos segundos "
             "seguintes é o motivo de você estar assistindo.",
             "campo floresta arvores capitulo 4"),
            ("No relato, o pior momento foi pior do que qualquer um imaginava. Não "
             "era só medo: era a certeza de que não tinha saída. Segundo "
             "o relato de quem conta, ver de perto uma coisa dessas muda "
             "a pessoa para sempre. E mesmo assim, no meio do caos, pode "
             "ter acontecido um detalhe pequeno, quase invisível, que "
             "segurou tudo. Um detalhe que ninguém planejou e ninguém "
             "previu. Se esse detalhe existiu mesmo, é ele que precisa "
             "ser conferido com calma, sem pressa de concluir.",
             "campo floresta noite capitulo 5"),
            ("Segundo o relato, quando a poeira baixou, veio o silêncio. Aquele silêncio "
             "estranho de quem não acredita no que acabou de ver. As "
             "pessoas se olhavam sem saber se comemoravam, se choravam ou "
             "se chamavam ajuda primeiro. Porque o impossível teria "
             "acontecido bem na frente delas, e agora precisava ser "
             "explicado para o resto do mundo. Foi aí que começou a "
             "segunda batalha dessa história: não mais contra o perigo, "
             "mas contra a incredulidade de todo mundo que ouvia o relato "
             "pela primeira vez. Inclusive, talvez, a sua.",
             "campo floresta capitulo 6"),
            ("Se o relato estiver certo, o que veio depois chegou devagar, do jeito que as coisas "
             "reais acontecem. Nada de cena de filme com música épica: "
             "foi gente comum fazendo o que podia, com o que tinha, "
             "enquanto o relógio corria contra. Cada minuto importava, e "
             "cada pessoa que apareceu pode ter feito diferença. É fácil "
             "esquecer essa parte quando a gente conta a história depois, "
             "mas sem essas mãos anônimas, o final poderia ser outro. E "
             "o jeito como o caso foi relatado deixou muita gente sem "
             "palavras.",
             "interior quarto noite capitulo 7"),
            ("No relato, passar pelo pior momento foi só metade da história. A outra metade foi o "
             "custo: a cabeça revivendo a cena toda noite e a vida "
             "precisando ser reorganizada depois do susto. "
             "Recomeço de verdade não é montagem de filme, é dia após "
             "dia de dor, paciência e teimosia. Muita gente teria "
             "desistido no meio do caminho. Segundo quem conta, essa pessoa não desistiu, e é "
             "por isso que essa história não é só sobre o dia do "
             "absurdo, é sobre todos os dias depois dele. E ainda faltava "
             "a parte que quase ninguém conhece.",
             "interior quarto capitulo 8"),
            ("Com o tempo, uma história assim sai do boca a boca e pode "
             "parar em jornal, documento e arquivo, com gente conferindo cada "
             "detalhe e tentando derrubar o relato. É essa conferência "
             "que separa história real de lenda urbana: lenda some quando "
             "você procura a fonte. Se a fonte confirmar o essencial, o "
             "que parecia exagero vira fato registrado. Se não confirmar, "
             "a gente conta como relato, sem vender certeza. E, como toda "
             "história grande, ela também atraiu quem duvida.",
             "cidade rua festa pessoas capitulo 9"),
            ("E duvidar é justo. História boa demais pede prova, e aqui a "
             "gente mostra os dois lados: o que o registro diz, o que "
             "quem conta relata e onde ainda mora a dúvida. "
             "Porque vender certeza onde existe debate é o jeito mais "
             "rápido de perder a confiança de quem assiste. O que estiver "
             "conferido e registrado continua de pé. O resto é a parte "
             "que a ciência, a sorte ou o destino ainda não explicaram. "
             "E talvez nunca expliquem. É exatamente isso que torna essa "
             "história impossível de esquecer.",
             "cidade rua pessoas capitulo 10"),
            ("Se a história for como contam, anos depois o que ficou não foi só o susto ou a "
             "manchete. Ficou a lição escondida no meio do absurdo: a vida "
             "muda num detalhe, num atraso, numa decisão boba, num "
             "segundo de decisão. A gente passa os dias achando que tem "
             "controle de tudo, até o dia em que uma história dessas "
             "mostra o contrário. Quem viveu isso, se o relato estiver certo, carrega as marcas, mas "
             "também carrega a prova de que o impossível, às vezes, só "
             "estava esperando a combinação certa de acasos para "
             "acontecer bem na nossa frente.",
             "cidade rua por do sol capitulo 11"),
            ("Então fica a pergunta que vale o vídeo inteiro: foi sorte, "
             "foi milagre ou foi o ser humano fazendo algo que ainda não "
             "sabemos explicar? Comenta aí a sua teoria, porque eu leio "
             "tudo e quero saber o que você acha. E se você gosta de "
             "história real que parece mentira, se inscreve no canal: "
             "toda semana tem uma história nova, em animação três D, "
             "contada até o fim, sem inventar nada. A próxima já está a "
             "caminho, e eu garanto: você também vai achar que é mentira. "
             "Obrigado por ficar até o final.",
             "cidade rua pessoas festa capitulo 12"),
        ],
    )



_TEMPLATES_FUNCOES = {
    "motivacional": _tpl_motivacional,
    "historia": _tpl_historia,
    "contador": _tpl_contador,
    "historia_real": _tpl_historia_real,
    "fabula": _tpl_fabula,
    "tutorial": _tpl_tutorial,
    "terror": _tpl_terror,
    "comedia": _tpl_comedia,
    "propaganda": _tpl_propaganda,
    "explicacao": _tpl_explicacao,
    "receita": _tpl_receita,
    "noticia": _tpl_noticia,
    "gameplay": _tpl_gameplay,
    "curiosidade": _tpl_curiosidade,
    "geral": _tpl_historia,
}

# Tom do roteiro para o Ollama (orienta estrutura e vocabulário).
_TOM_POR_TIPO = {
    "tutorial": "tutorial passo a passo, claro e direto, com passos numerados e dicas práticas",
    "terror": "história de terror e suspense, clima sombrio, frases curtas, pausas, final aberto",
    "comedia": "comédia leve, tom engraçado e exagerado, com situações absurdas e punchline",
    "propaganda": "propaganda persuasiva: problema, benefícios, prova social, oferta e chamada para ação",
    "explicacao": "explicação clara e simples, com exemplos do dia a dia e resumo no final",
    "motivacional": "motivacional e inspirador, tom encorajador, com lição de vida",
    "biblica": "história bíblica narrada de forma descontraída e respeitosa, com lição no final",
    "receita": "receita culinária: apresentação, ingredientes, preparo passo a passo e dica final",
    "noticia": "notícia jornalística: manchete, fatos, contexto, repercussão e próximos passos",
    "gameplay": "comentário de gameplay animado, como um streamer falando com o público",
    "historia_real": "história real que parece mentira em 10 minutos, gancho nos primeiros segundos, 12 capítulos com virada ou pergunta aberta no fim de cada um, prova/registro perto do fim, dúvida mostrada com honestidade e pergunta ao público no fechamento",
    "contador": "história animada curta com regra do mundo, contador de dinheiro escalando, cenas rápidas de reação, twist e tela-capa final com número",
    "historia": "história narrada com começo, meio e fim, e uma lição no final",
    "curiosidade": "curiosidades surpreendentes, tom de descoberta, com pergunta ao público no final",
    "geral": "narração descontraída, com começo, meio e fim, e uma lição no final",
}


def _roteiro_template(prompt: str, tipo: str, duracao_min: float) -> dict:
    """Roteiro a partir dos templates internos."""
    tema = _limpar_tipo_do_prompt(prompt, tipo) if tipo != "geral" else prompt.strip()
    tema = tema.strip().strip(".") or prompt.strip()

    # História bíblica conhecida tem roteiro próprio, cena a cena.
    if tipo == "biblica":
        chave = _chave_historia_biblica(prompt)
        if chave:
            cenas_base = _HISTORIAS_BIBLICAS[chave]
            titulos = {
                "davi": "Davi e Golias — o pastor que derrubou o gigante",
                "moises": "Moisés — o mar que se abriu",
                "noe": "Noé e a arca — um novo começo",
                "jose": "José do Egito — do poço ao palácio",
                "jonas": "Jonas e o grande peixe — a segunda chance",
                "daniel": "Daniel na cova dos leões",
                "jaco": "Jacó — a escada do céu e a luta com o anjo",
            }
            titulo = titulos.get(chave, tema[:60].capitalize())
            gancho = cenas_base[0][0]
            return _ajustar_duracao(titulo, gancho, tipo, cenas_base, duracao_min)

    funcao = _TEMPLATES_FUNCOES.get(tipo, _TEMPLATES_FUNCOES["geral"])
    titulo, gancho, cenas_base = funcao(tema)
    if tipo == "contador":
        # A tela-capa final nunca é cortada, nem em vídeo de 1 minuto:
        # todas as cenas-base entram; vídeo longo repete só o meio,
        # sempre antes da capa.
        alvo = int(duracao_min * PALAVRAS_POR_MINUTO)
        palavras = sum(_palavras(t) for t, _ in cenas_base)
        cenas = [{"texto": t, "visual": v,
                  "duracao_alvo": round(_estimar_duracao(t), 1)}
                 for t, v in cenas_base]
        meio = cenas_base[1:-1]
        i = 0
        while palavras < alvo and len(cenas) < LIMITE_CENAS:
            texto, visual = meio[i % len(meio)]
            cenas.insert(-1, {"texto": texto, "visual": visual,
                              "duracao_alvo": round(_estimar_duracao(texto), 1)})
            palavras += _palavras(texto)
            i += 1
        return {"titulo": titulo, "gancho": gancho, "tipo": tipo,
                "cenas": cenas}
    if tipo == "historia_real":
        # Molde de 10 minutos: os 12 capítulos-base nunca são cortados
        # nem repetidos. Para fechar a duração pedida entram capítulos
        # de aprofundamento (análise, linha do tempo, perguntas) antes
        # do fechamento, e os números de capítulo são refeitos em ordem.
        alvo = int(duracao_min * 170)
        palavras = sum(_palavras(t) for t, _ in cenas_base)
        aprofundamento = [
            ("Vale olhar o que os especialistas dizem "
             "quando estudam um caso assim. Eles separam o que é fato "
             "registrado, o que é relato de testemunha e o que é hipótese. "
             "Essa separação importa, porque é ela que impede a história "
             "de virar lenda. O que estiver documentado é fato. O relato "
             "humano dá o rosto e a emoção. E a hipótese tenta explicar o "
             "pedaço que ninguém viu. Quando os três apontam para o mesmo "
             "lugar, a história fica de pé, mesmo parecendo mentira. Mas e o pedaço que ninguém viu: quem explica ele?",
             "interior quarto pessoas"),
            ("Recapitulando a linha do tempo do relato, porque é nela que o absurdo "
             "aparece com força: primeiro o dia comum, depois a "
             "coincidência que ninguém notou, então o ponto sem volta, o "
             "pior momento, o detalhe que pode ter segurado tudo, o custo "
             "do depois e, perto do fim, o registro. Repare que "
             "nenhuma peça sozinha explica o resultado. Foi a soma de "
             "todas elas, na ordem exata, que produziu o impossível. Tire "
             "uma peça e a história desmorona. É por isso que ela prende: "
             "cada capítulo é uma peça do quebra-cabeça. E qual dessas peças você acha que foi a decisiva?",
             "cidade rua pessoas"),
            ("E se isso acontecesse hoje, com celular na mão de todo "
             "mundo? Provavelmente teríamos vídeo de dez ângulos, "
             "transmissão ao vivo e discussão em tempo real. Mesmo assim, "
             "aposto que metade da internet chamaria de montagem. É o "
             "paradoxo das histórias reais impossíveis: quanto mais "
             "incrível o fato, mais a gente desconfia dele. Por isso o "
             "registro, a fonte e a testemunha valem ouro. Sem eles, o "
             "impossível vira só mais um boato. Com eles, vira história "
             "que atravessa décadas. Você acreditaria se visse o vídeo?",
             "cidade rua celular pessoas"),
            ("Tem outra pergunta que sempre aparece nos comentários: por "
             "que ninguém mais conseguiu repetir algo assim? Porque não é "
             "técnica, não é treino e não é coragem. É uma combinação de "
             "acaso, corpo, ambiente e segundo exato que não se encomenda. "
             "Quem tenta forçar esse tipo de feito, em geral, não volta "
             "para contar. Um caso assim não é um manual, é "
             "um aviso: o limite do possível é maior do que a gente "
             "imagina, mas ele cobra caro de quem chega perto dele. Vale o risco de tentar provar o contrário?",
             "campo floresta arvores"),
            ("E fica a parte que quase ninguém conta: o depois. A fama "
             "passa, a manchete amarela, mas ficam as marcas, as "
             "perguntas e os olhares de quem não acredita. "
             "Tem gente que vira símbolo, tem gente que prefere sumir do "
             "mapa. Nos dois casos, a história muda a vida para sempre, "
             "para o bem e para o peso. Quando você ouvir um caso desses, "
             "lembra que atrás da manchete pode existir uma pessoa comum, que um "
             "dia só estava vivendo um dia comum. Igual a você, igual a "
             "mim. E se o dia comum fosse o seu, o que você faria?",
             "cidade rua por do sol pessoas"),
            ("Tem pergunta que chega toda semana quando uma história "
             "dessas aparece: mas cadê a prova? E a resposta honesta é "
             "que prova de história real raramente é um papel só. É o "
             "conjunto, quando ele existe: documento da época, relato de quem estava lá, "
             "registro de quem conferiu depois e a ausência de uma "
             "explicação mais simples que derrube tudo. Quando esse "
             "conjunto fecha, a gente conta como fato. Quando não fecha, "
             "conta como relato e mostra a dúvida. É assim que esse canal "
             "trabalha, e é por isso que você pode confiar no que ouve "
             "aqui. Qual prova te convenceria de vez?",
             "interior quarto pessoas"),
            ("Outra coisa que vale pensar: o que você faria no lugar "
             "dessa pessoa, no segundo exato em que tudo saiu do controle? "
             "A maioria de nós imagina que reagiria como herói de filme, "
             "mas a verdade é que o corpo decide antes da cabeça. Tem "
             "gente que congela, tem gente que age sem pensar e tem gente "
             "que só entende o que aconteceu dias depois. Nenhuma dessas "
             "reações é vergonha. É o cérebro tentando sobreviver do "
             "jeito que dá. E talvez seja exatamente aí, nesse reflexo "
             "que ninguém controla, que pode morar o detalhe decisivo. "
             "Você já passou por um segundo assim?",
             "campo floresta pessoas"),
        ]
        cenas = [{"texto": t, "visual": v,
                  "duracao_alvo": round(_estimar_duracao(t), 1)}
                 for t, v in cenas_base]
        if any("heroina" in v for _t, v in cenas_base):
            aprofundamento = [(t, v + " heroina")
                              for t, v in aprofundamento]
        if palavras > alvo:
            # Duração curta pedida na tela: mantém gancho, viradas,
            # prova e fechamento, cortando capítulos do meio.
            quantos = max(4, min(len(cenas), round(alvo / 95)))
            indices = sorted({round(i * (len(cenas) - 1) / (quantos - 1))
                              for i in range(quantos)})
            cenas = [cenas[i] for i in indices]
            palavras = sum(_palavras(c["texto"]) for c in cenas)
        # Aprofundamento intercalado um a um entre os capítulos da
        # história (nunca em bloco), empurrando a prova e a dúvida para
        # perto do fechamento. Cada um termina em pergunta aberta.
        fila = list(aprofundamento)
        def _cap(texto, visual):
            return {"texto": texto, "visual": visual,
                    "duracao_alvo": round(_estimar_duracao(texto), 1)}
        if len(cenas) == 12 and palavras < alvo:
            ordem = []
            # base 1-2, aprof, 3-4, aprof, 5-6, aprof, 7-8, aprof,
            # 9-10 (prova+dúvida), aprof, 11, aprof, 12 (fechamento)
            cortes = [(0, 2), (2, 4), (4, 6), (6, 8), (8, 10), (10, 11),
                      (11, 12)]
            for a, b in cortes:
                ordem.extend(cenas[a:b])
                if b < 12 and fila and palavras < alvo:
                    texto, visual = fila.pop(0)
                    ordem.append(_cap(texto, visual))
                    palavras += _palavras(texto)
            while fila and palavras < alvo:
                texto, visual = fila.pop(0)
                ordem.insert(-1, _cap(texto, visual))
                palavras += _palavras(texto)
            cenas = ordem
        for n, cena in enumerate(cenas, 1):
            visual = re.sub(r"\bcapitulo\s+\d+\b", "", cena["visual"]).strip()
            cena["visual"] = f"{visual} capitulo {n}"
        return {"titulo": titulo, "gancho": gancho, "tipo": tipo,
                "cenas": cenas}
    return _ajustar_duracao(titulo, gancho, tipo, cenas_base, duracao_min)


LIMITE_CENAS = 1000  # trava de segurança (60 min ≈ 300-450 cenas)


def _estender_cenas(cenas_base, alvo_palavras):
    """Expande cenas até atingir o alvo de palavras, repetindo as cenas do
    meio (nunca o gancho nem o fim). `cenas_base` é uma lista de
    (texto, visual). Escala para vídeos longos: 60 min precisam de
    ~9.000 palavras, ou seja, ~300-450 cenas de 20-30 palavras."""
    cenas = []
    total_palavras = 0
    indice = 0
    while total_palavras < alvo_palavras and len(cenas) < LIMITE_CENAS:
        if indice < len(cenas_base):
            texto, visual = cenas_base[indice]
        else:
            meio = cenas_base[1:-1] or cenas_base
            texto, visual = meio[(indice - len(cenas_base)) % len(meio)]
        cenas.append(
            {
                "texto": texto,
                "visual": visual,
                "duracao_alvo": round(_estimar_duracao(texto), 1),
            }
        )
        total_palavras += _palavras(texto)
        indice += 1
    return cenas


def _ajustar_duracao(titulo, gancho, tipo, cenas_base, duracao_min):
    """Ajusta a quantidade de cenas à duração pedida."""
    alvo_palavras = int(duracao_min * PALAVRAS_POR_MINUTO)
    cenas = _estender_cenas(cenas_base, alvo_palavras)
    return {"titulo": titulo, "gancho": gancho, "tipo": tipo, "cenas": cenas}


# ---------------------------------------------------------------------------
# Ollama local (opcional)
# ---------------------------------------------------------------------------

OLLAMA_URL = "http://localhost:11434"


def ollama_disponivel(base_url: str = OLLAMA_URL, timeout: float = 2.0):
    """Retorna o nome do primeiro modelo disponível, ou None."""
    try:
        req = urllib.request.Request(base_url + "/api/tags")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
        modelos = [m.get("name") for m in dados.get("models", []) if m.get("name")]
        return modelos[0] if modelos else None
    except Exception:
        return None


def _roteiro_ollama(prompt: str, duracao_min: float, modelo: str, tipo: str = "geral") -> dict | None:
    """Pede o roteiro ao LLM local. Retorna None se qualquer coisa falhar.
    O LLM escreve no máximo 60 cenas por chamada (uma resposta com
    centenas de cenas não cabe); se o texto ficar abaixo do alvo de
    palavras do vídeo, as cenas do meio são repetidas até completar
    (mesma regra dos templates), para vídeos longos escalarem."""
    alvo_palavras = int(duracao_min * PALAVRAS_POR_MINUTO)
    # 6 cenas por minuto, até 60 cenas por chamada.
    n_cenas = max(3, min(60, round(duracao_min * 6)))
    tom = _TOM_POR_TIPO.get(tipo, _TOM_POR_TIPO["geral"])
    instrucao = (
        "Você é um roteirista de vídeos narrados em português brasileiro. "
        f"Tipo do vídeo: {tom}.\n"
        f"Crie um roteiro sobre: {prompt}\n"
        f"O vídeo tem cerca de {duracao_min:.0f} minuto(s), com {n_cenas} cenas. "
        f"O texto narrado total deve ter cerca de {alvo_palavras} palavras. "
        "Responda SOMENTE com JSON válido, neste formato exato:\n"
        '{"titulo": "...", "gancho": "...", "cenas": '
        '[{"texto": "narração da cena", "visual": "descrição curta da imagem, '
        'com palavras-chave em português"}, ...]}\n'
        "Regras: narração descontraída, em primeira pessoa do narrador, sem "
        "palavrões; cada cena com 20 a 30 palavras; a última cena traz uma "
        "lição ou pergunta para o espectador."
    )
    corpo = json.dumps(
        {
            "model": modelo,
            "messages": [{"role": "user", "content": instrucao}],
            "stream": False,
            "options": {"temperature": 0.7},
        }
    ).encode("utf-8")
    try:
        req = urllib.request.Request(
            OLLAMA_URL + "/api/chat",
            data=corpo,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
        conteudo = dados.get("message", {}).get("content", "")
        inicio = conteudo.find("{")
        fim = conteudo.rfind("}")
        if inicio < 0 or fim <= inicio:
            return None
        roteiro = json.loads(conteudo[inicio : fim + 1])
        cenas = []
        for cena in roteiro.get("cenas", []):
            texto = str(cena.get("texto", "")).strip()
            visual = str(cena.get("visual", "")).strip() or "céu luz"
            if texto:
                cenas.append(
                    {
                        "texto": texto,
                        "visual": visual,
                        "duracao_alvo": round(_estimar_duracao(texto), 1),
                    }
                )
        if not cenas:
            return None
        # Vídeo longo: completa com repetição das cenas do meio até o alvo
        # de palavras (o LLM só escreveu até 60 cenas por chamada).
        palavras = sum(_palavras(c["texto"]) for c in cenas)
        if palavras < alvo_palavras:
            meio = [(c["texto"], c["visual"]) for c in cenas[1:-1]] or \
                   [(c["texto"], c["visual"]) for c in cenas]
            falta = alvo_palavras - palavras
            total_extra = 0
            i = 0
            while (total_extra < falta
                   and len(cenas) < LIMITE_CENAS):
                texto, visual = meio[i % len(meio)]
                cenas.append({
                    "texto": texto,
                    "visual": visual,
                    "duracao_alvo": round(_estimar_duracao(texto), 1),
                })
                total_extra += _palavras(texto)
                i += 1
        return {
            "titulo": str(roteiro.get("titulo", prompt[:60])),
            "gancho": str(roteiro.get("gancho", cenas[0]["texto"])),
            "tipo": tipo,
            "cenas": cenas,
        }
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------

def gerar_roteiro(prompt: str, duracao_min: float, tipo: str = "auto",
                  idioma: str = "pt-BR") -> dict:
    """
    Gera o roteiro completo. `tipo` pode ser "auto" (detecta pelo prompt)
    ou um dos tipos de TIPOS (ex.: "terror", "tutorial", "propaganda").
    `idioma`: pt-BR usa os templates/Ollama daqui; outros idiomas delegam
    para gerador.idiomas (templates en/es, Ollama ou textos fixos fr/de/it).
    Tenta o Ollama local primeiro; se não houver, usa os templates internos.
    Nunca quebra: sempre devolve um roteiro.
    Retorna dict com: titulo, gancho, tipo, cenas, fonte ('ollama'|'template').
    """
    if idioma and idioma != "pt-BR":
        try:
            from .idiomas import roteiro_idioma
            tipo_idioma = tipo if tipo not in ("auto", "outro", None, "") \
                else "historia"
            return roteiro_idioma(prompt, idioma, tipo_idioma, duracao_min)
        except Exception:
            pass  # cai para o fluxo pt-BR abaixo
    if tipo in ("auto", "outro", None, ""):
        tipo = detectar_tipo(prompt)
    modelo = ollama_disponivel() if tipo != "historia_real" else None
    if modelo:
        roteiro = _roteiro_ollama(prompt, duracao_min, modelo, tipo)
        if roteiro:
            roteiro["fonte"] = f"ollama ({modelo})"
            return roteiro
    roteiro = _roteiro_template(prompt, tipo, duracao_min)
    roteiro["fonte"] = "template"
    return roteiro
