"""
gerador/modelar.py — Modelar vídeos de canais pesquisados.

O que faz:
1. `buscar_video(url)` — baixa SÓ metadados e legenda de um vídeo público
   do YouTube via yt-dlp (sem chave de API, sem baixar o vídeo).
2. `extrair_estrutura(...)` — lê título, descrição e transcrição e devolve
   a ESTRUTURA do vídeo (gancho, temas, blocos na ordem, CTA, tom) com
   regras simples sobre o texto — sem inventar nada que não esteja lá.
3. `roteiro_modelado(...)` — gera um roteiro NOVO modelado nessa estrutura:
   mesmo formato, ritmo e ordem de blocos, mas texto 100% ORIGINAL
   (nunca copia frases da transcrição). Usa Ollama local se houver;
   senão, usa templates internos.

Rede na VM: o proxy da VM faz MITM com CA própria (SSL_CERT_FILE).
O yt-dlp carrega só o bundle do certifi e ignora o CA do sistema, então
o módulo aplica o mesmo truque do `narracao.py`: carrega o bundle do
certifi E os certificados padrão do sistema. Se ainda assim falhar por
SSL, tenta de novo com a verificação desativada e registra isso no
resultado (`ssl_sem_verificacao=True`) — nunca falha em silêncio.
"""

import json
import os
import re
import urllib.request

PALAVRAS_POR_MINUTO = 150

# Ordem de preferência das legendas (manual primeiro, automática depois).
_IDIOMAS_LEGENDA = ["pt", "pt-BR", "en", "es", "fr", "de", "it"]

# Palavras sem conteúdo para a extração de temas (pt-BR + inglês).
_STOPWORDS = set(
    """a o e de do da em um uma os as que se não na no por com para como
    mais mas foi ser seu sua seus suas ele ela eles elas isso isto esse essa
    este esta aquele aquela ao aos das dos nos nas pelo pela pelos pelas
    quando onde quem qual quais muito muito pouco cada sobre entre depois
    antes agora então também ainda já só sem sob até desde entre contra
    você voce todo toda todos todas disse dizer falou falar coisa coisas
    vez vezes mesmo mesma aqui lá bem vai vou era foram tinha tenho
    tem pode podem fazer fez deu dar ver viu saber sabe ir vir estar estava
    estão sou és é são ter houve há nunca sempre outro outra outros outras
    alguém ninguém nada tudo algo algum alguma alguns algumas nenhum nenhuma
    quanto quantos porque pois além próprio própria durante através após
    dentro fora junto menos tão tal tais cujo cuja esses essas estes
    estas aqueles aquelas meu minha meus minhas teu tua teus tuas
    nosso nossa nossos nossas lhe lhes mim ti si consigo comigo contigo
    sim claro certo ok bom
    the a an and of to in is it you that he was for on are as with his they
    i at be this have from or one had by word but not what all were we when
    your can said there use an each which she do how their if will up other
    about out many then them these so some her would make like him into
    time has look two more write go see number no way could people my than
    first water been call who oil its now find long down day did get come
    made may part over new sound take only little work know place year
    live me back give most very after thing our just name good sentence
    man think say great where help through much before line right too mean
    old any same tell boy follow came want show also around form three
    small set put end does another well large must big even such because
    turn here why ask went men read need land different home us move try
    kind hand picture again change off play spell air away animal house
    point page letter mother answer found study still learn should world
    high every near add food between own below country plant last school
    father keep tree never start city earth eye light thought head under
    story saw left few while along might close something seem next hard
    open example begin life always those both paper together got group
    often run""".split()
)

# Marcadores de blocos (regex, pt-BR + inglês). Ordem de aparição no texto
# decide a ordem dos blocos no roteiro modelado.
_MARCADORES_BLOCO = [
    ("contexto", [r"\bantes de tudo\b", r"\bno começo\b", r"\btudo começa\b",
                  r"\ba história começa\b", r"\bin the beginning\b",
                  r"\bit all started\b", r"\blet me start\b"]),
    ("desenvolvimento", [r"\bprimeiro\b", r"\bsegundo\b", r"\bterceiro\b",
                         r"\bpasso (um|1|dois|2|três|3)\b",
                         r"\bfirst\b", r"\bsecond\b", r"\bthird\b",
                         r"\bstep (one|1|two|2|three|3)\b"]),
    ("exemplo", [r"\bpor exemplo\b", r"\bimagina\b", r"\bimagine\b",
                 r"\bpense em\b", r"\bfor example\b", r"\bimagine\b",
                 r"\bthink of\b"]),
    ("conclusao", [r"\bno final\b", r"\bem resumo\b", r"\bpara concluir\b",
                   r"\bconclusão\b", r"\bpor isso\b", r"\bin the end\b",
                   r"\bin conclusion\b", r"\bto sum up\b", r"\bso,? the lesson\b"]),
    ("cta", [r"\bse inscrev", r"\bdeixa o like\b", r"\bdeixe o like\b",
             r"\bcomenta\b", r"\blink na descrição\b", r"\bse inscreva\b",
             r"\bsubscribe\b", r"\bleave a like\b", r"\bcomment below\b",
             r"\bcheck the link\b"]),
]

# Marcadores de tom (cada acerto soma 1 ponto; o maior vence).
_MARCADORES_TOM = {
    "urgente": [r"\burgente\b", r"\bnão perca\b", r"\bantes que seja tarde\b",
                r"\bright now\b", r"\bdon't miss\b"],
    "didático": [r"\bvamos aprender\b", r"\bpasso a passo\b", r"\bentenda\b",
                 r"\bcomo funciona\b", r"\bexplicar\b", r"\blet me explain\b",
                 r"\bhow (it|this) works\b", r"\bstep by step\b"],
    "descontraído": [r"\bgalera\b", r"\bolha só\b", r"\bsabe o que\b",
                     r"\bimagina\b", r"\brelaxa\b", r"\bhey\b",
                     r"\bcheck this out\b", r"\bpretty cool\b"],
    "inspirador": [r"\bnunca desist", r"\bvocê consegue\b", r"\bacredite\b",
                   r"\bseu sonho\b", r"\bnever give up\b", r"\byou can do it\b",
                   r"\bbelieve in yourself\b"],
    "suspense": [r"\bninguém imaginava\b", r"\bo que aconteceu\b",
                 r"\bmistério\b", r"\bninguém esperava\b", r"\bwhat happened\b",
                 r"\bnobody expected\b", r"\bmystery\b"],
}


# ---------------------------------------------------------------------------
# yt-dlp: SSL + legenda
# ---------------------------------------------------------------------------

_SSL_PATCH_APLICADO = False


def _aplicar_patch_ssl():
    """Faz o yt-dlp confiar no CA do sistema (que inclui o CA do proxy
    da VM, via SSL_CERT_FILE) além do bundle do certifi. Igual ao truque
    do narracao.py para o edge-tts."""
    global _SSL_PATCH_APLICADO
    if _SSL_PATCH_APLICADO:
        return
    _SSL_PATCH_APLICADO = True
    try:
        import yt_dlp.networking._helper as _helper

        _orig = _helper.ssl_load_certs

        def _com_sistema(context, use_certifi=True):
            _orig(context, use_certifi)
            try:
                context.load_default_certs()  # respeita SSL_CERT_FILE
            except Exception:
                pass

        _helper.ssl_load_certs = _com_sistema
    except Exception:
        pass


def _palavras(texto: str) -> int:
    return len(re.findall(r"\w+", texto or ""))


def _limpar_vtt(texto: str) -> str:
    """Transforma um arquivo .vtt em texto corrido: tira cabeçalho,
    timestamps, tags HTML e linhas repetidas em sequência."""
    linhas = []
    for linha in (texto or "").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith(("WEBVTT", "Kind:", "Language:")):
            continue
        if "-->" in linha:
            continue
        # tira tags <c.color>, <b>, timestamps inline <00:00:01.000> etc.
        linha = re.sub(r"<[^>]+>", "", linha)
        linha = re.sub(r"\d{2}:\d{2}:\d{2}\.\d{3}", "", linha).strip()
        if not linha:
            continue
        if not linhas or linhas[-1] != linha:
            linhas.append(linha)
    return " ".join(linhas)


def _baixar_texto(url: str, timeout: float = 30.0) -> str:
    """Baixa o conteúdo textual de uma URL (usa o proxy do ambiente e o
    CA do sistema, que inclui o CA do proxy da VM)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _escolher_legenda(info: dict):
    """Escolhe a melhor legenda: manual pt > pt-BR > en > es...; depois
    automática na mesma ordem. Devolve (texto, idioma, automatica) ou
    (None, None, False). Prefere o formato vtt (fácil de limpar)."""
    for fonte, automatica in (("subtitles", False), ("automatic_captions", True)):
        legendas = info.get(fonte) or {}
        for idioma in _IDIOMAS_LEGENDA:
            formatos = legendas.get(idioma) or []
            for fmt in formatos:
                if fmt.get("ext") == "vtt" and fmt.get("url"):
                    try:
                        texto = _limpar_vtt(_baixar_texto(fmt["url"]))
                    except Exception:
                        continue
                    if len(texto) > 100:
                        return texto, idioma, automatica
    return None, None, False


def buscar_video(url: str) -> dict:
    """
    Busca metadados e legenda de um vídeo público do YouTube.
    NUNCA baixa o vídeo (skip_download=True).
    Devolve: url, titulo, descricao, canal, duracao_seg, transcricao,
    idioma_legenda, legenda_automatica, tem_legenda, aviso,
    ssl_sem_verificacao.
    """
    _aplicar_patch_ssl()
    try:
        import yt_dlp
    except ImportError:
        return {"url": url, "erro": "yt-dlp não instalado (pip install yt-dlp)",
                "tem_legenda": False}
    opcoes = {"skip_download": True, "quiet": True, "noplaylist": True}
    info = None
    ssl_sem_verificacao = False
    try:
        with yt_dlp.YoutubeDL(opcoes) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        # Último recurso (só nesta VM com proxy MITM): sem verificação SSL.
        if "CERTIFICATE" in str(e).upper() or "SSL" in str(e).upper():
            opcoes["nocheckcertificate"] = True
            try:
                with yt_dlp.YoutubeDL(opcoes) as ydl:
                    info = ydl.extract_info(url, download=False)
                ssl_sem_verificacao = True
            except Exception as e2:
                return {"url": url, "erro": f"yt-dlp falhou: {e2}",
                        "tem_legenda": False}
        else:
            return {"url": url, "erro": f"yt-dlp falhou: {e}",
                    "tem_legenda": False}
    transcricao, idioma_legenda, automatica = _escolher_legenda(info)
    aviso = None
    if not transcricao:
        aviso = ("Sem legenda disponível neste vídeo (nem manual nem "
                 "automática): só título e descrição foram usados.")
    return {
        "url": url,
        "titulo": info.get("title") or "",
        "descricao": info.get("description") or "",
        "canal": info.get("uploader") or info.get("channel") or "",
        "duracao_seg": info.get("duration"),
        "transcricao": transcricao or "",
        "idioma_legenda": idioma_legenda,
        "legenda_automatica": automatica,
        "tem_legenda": bool(transcricao),
        "aviso": aviso,
        "ssl_sem_verificacao": ssl_sem_verificacao,
    }


# ---------------------------------------------------------------------------
# Estrutura
# ---------------------------------------------------------------------------

def _detectar_tom(texto: str) -> str:
    texto_l = (texto or "").lower()
    pontos = {}
    for tom, padroes in _MARCADORES_TOM.items():
        pontos[tom] = sum(len(re.findall(p, texto_l)) for p in padroes)
    melhor = max(pontos, key=lambda t: pontos[t])
    return melhor if pontos[melhor] > 0 else "descontraído"


def _extrair_temas(texto: str, n: int = 5) -> list:
    palavras = re.findall(r"[a-zà-ú]{4,}", (texto or "").lower())
    contagem = {}
    for p in palavras:
        if p not in _STOPWORDS:
            contagem[p] = contagem.get(p, 0) + 1
    ordenadas = sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))
    return [p for p, _ in ordenadas[:n]]


def _detectar_blocos(texto: str) -> list:
    """Blocos na ordem em que aparecem no texto. O gancho é sempre o
    primeiro bloco (abertura do vídeo)."""
    texto_l = (texto or "").lower()
    achados = []  # (posição, nome)
    for nome, padroes in _MARCADORES_BLOCO:
        for p in padroes:
            m = re.search(p, texto_l)
            if m:
                achados.append((m.start(), nome))
                break
    achados.sort()
    blocos = [{"bloco": "gancho",
               "detalhe": "abertura do vídeo (primeiros ~15 s)"}]
    for _, nome in achados:
        if blocos[-1]["bloco"] != nome:
            detalhe = {
                "contexto": "apresenta o cenário e os personagens",
                "desenvolvimento": "desenvolve o assunto em passos",
                "exemplo": "traz um exemplo concreto",
                "conclusao": "fecha com a lição ou resumo",
                "cta": "chamada para ação no final",
            }[nome]
            blocos.append({"bloco": nome, "detalhe": detalhe})
    # Garante fechamento com conclusão/CTA se o texto tiver marcadores de fim.
    if not any(b["bloco"] in ("conclusao", "cta") for b in blocos):
        blocos.append({"bloco": "conclusao",
                       "detalhe": "fecha com a lição ou resumo"})
    return blocos


def extrair_estrutura(titulo: str, descricao: str, transcricao: str,
                      duracao_seg: float | None = None) -> dict:
    """
    Extrai a estrutura de um vídeo a partir do texto. Não inventa nada:
    tudo vem do título, da descrição ou da transcrição.
    Devolve: titulo_origem, gancho, temas, blocos, cta, tom,
    duracao_aproximada_seg, n_palavras.
    """
    texto = (transcricao or "").strip() or (descricao or "").strip()
    n_pal = _palavras(texto)
    # Gancho: primeiras frases até ~40 palavras (~15 s de narração).
    palavras = texto.split()
    gancho = " ".join(palavras[:40])
    if len(palavras) > 40:
        gancho = gancho.rsplit(".", 1)[0] if "." in gancho else gancho
        gancho = gancho.strip() + "…"
    # CTA: última frase com marcador de CTA, se houver.
    cta = None
    for padrao in _MARCADORES_BLOCO[-1][1]:
        m = list(re.finditer(padrao, texto.lower()))
        if m:
            inicio = m[-1].start()
            trecho = texto[inicio:inicio + 200].split(".")[0].strip()
            cta = trecho[:200] if trecho else None
            break
    duracao = duracao_seg
    if not duracao and n_pal:
        duracao = round(n_pal / PALAVRAS_POR_MINUTO * 60)
    return {
        "titulo_origem": titulo or "",
        "gancho": gancho,
        "temas": _extrair_temas(texto),
        "blocos": _detectar_blocos(texto),
        "cta": cta,
        "tom": _detectar_tom(texto),
        "duracao_aproximada_seg": duracao,
        "n_palavras": n_pal,
    }


# ---------------------------------------------------------------------------
# Roteiro modelado (texto 100% original)
# ---------------------------------------------------------------------------

# Bancos de frases ORIGINAIS por tipo e por bloco. {tema} é substituído
# pelo tema novo do usuário. Cada frase tem 20-30 palavras.
_BANCOS = {
    "historia": {
        "gancho": [
            "E se {tema} escondesse algo que ninguém te contou? Fica até o fim, "
            "porque essa história vai te surpreender de verdade.",
            "Você já ouviu falar de {tema}? O que aconteceu depois disso mudou "
            "tudo, e quase ninguém conhece o final.",
        ],
        "contexto": [
            "Tudo começa com {tema}. Antes de qualquer coisa, é preciso entender "
            "o cenário: o que estava em jogo e por que isso importa.",
            "Para entender {tema}, é preciso voltar ao começo, quando ninguém "
            "imaginava o que estava prestes a acontecer de verdade.",
        ],
        "desenvolvimento": [
            "O primeiro passo da história sobre {tema} é entender o que estava "
            "acontecendo. Cada detalhe conta, e nenhum deles é por acaso.",
            "Depois disso, a história sobre {tema} toma um rumo inesperado. O que "
            "parecia certo começa a mudar, e uma decisão precisa ser tomada.",
            "E então chega o momento decisivo de {tema}: tudo o que foi construído "
            "até aqui é colocado à prova de uma só vez.",
        ],
        "exemplo": [
            "Pensa num exemplo: {tema} mostra que até as situações mais comuns "
            "podem esconder uma lição. É só olhar com atenção para perceber.",
            "Um exemplo deixa tudo mais claro: {tema} prova que os detalhes "
            "pequenos são os que mais mudam o rumo de uma história.",
        ],
        "conclusao": [
            "No final, {tema} deixa uma lição clara: as grandes histórias não "
            "são sobre o que aconteceu, e sim sobre o que a gente aprende.",
            "E a lição de {tema} fica para sempre: quem presta atenção nos "
            "detalhes entende a história antes de todo mundo.",
        ],
        "cta": [
            "E você, o que achou de {tema}? Comenta aqui embaixo e se inscreve "
            "no canal, porque a próxima história é ainda melhor.",
            "Se {tema} te fez pensar, deixa o like e compartilha com alguém que "
            "precisa ouvir essa história hoje mesmo.",
        ],
    },
    "tutorial": {
        "gancho": [
            "Você quer aprender {tema}? Fica até o fim, porque hoje eu vou te "
            "mostrar o passo a passo completo, do zero, sem complicação.",
        ],
        "contexto": [
            "Antes de começar {tema}, deixa eu te mostrar o que você vai "
            "precisar. Não é quase nada, e você provavelmente já tem tudo.",
        ],
        "desenvolvimento": [
            "O primeiro passo de {tema} é entender o básico. Sem pressa: se "
            "você fizer essa parte com calma, o resto fica muito mais fácil.",
            "Agora vem o segundo passo de {tema}, e é aqui que a maioria das "
            "pessoas erra. Então presta atenção e não pula essa parte.",
            "O terceiro passo de {tema} é colocar a mão na massa. Repete comigo, "
            "no seu ritmo, e vê como tudo começa a tomar forma.",
        ],
        "exemplo": [
            "Um exemplo prático: quando você aplica {tema} desse jeito, o "
            "resultado aparece na hora. Testa aí e vê com os próprios olhos.",
        ],
        "conclusao": [
            "Resumindo {tema}: o segredo é fazer com calma, passo a passo, sem "
            "pular etapas. Quem segue a ordem chega lá mais rápido.",
        ],
        "cta": [
            "Pronto, agora você já sabe {tema}. Se te ajudou, deixa o like, se "
            "inscreve no canal e comenta o que quer aprender no próximo vídeo.",
        ],
    },
    "motivacional": {
        "gancho": [
            "Você já sentiu que está prestes a desistir de {tema}? Então escuta "
            "isso, porque essa mensagem é exatamente para você.",
        ],
        "contexto": [
            "Todo mundo que venceu em {tema} já pensou em parar. A diferença "
            "entre quem vence e quem desiste é continuar um dia de cada vez.",
        ],
        "desenvolvimento": [
            "Os dias difíceis de {tema} não são o fim da sua história. Eles são "
            "o treino, e é na dificuldade que a sua força é construída.",
            "Pensa em tudo que você já superou até aqui. Você já venceu dias que "
            "achava que não ia vencer, e vai vencer esse também.",
            "Não precisa resolver {tema} hoje. Só precisa dar o próximo passo: "
            "um passo pequeno, mas na direção certa, muda tudo.",
        ],
        "exemplo": [
            "Olha o exemplo de quem superou {tema}: ninguém chegou lá de uma "
            "vez. Foi um passo por dia, mesmo nos dias em que doía.",
        ],
        "conclusao": [
            "A lição é simples: {tema} não se vence com pressa, e sim com "
            "constância. Levante a cabeça e continue, porque você consegue.",
        ],
        "cta": [
            "Se essa mensagem falou com você, compartilha com alguém que precisa "
            "ouvir isso hoje. E não desiste: o seu futuro agradece.",
        ],
    },
    "terror": {
        "gancho": [
            "Era uma noite como qualquer outra... até {tema} mudar tudo. Não "
            "assista sozinho, porque essa história é de arrepiar.",
        ],
        "contexto": [
            "Tudo começou com {tema}. No começo parecia só impressão, um barulho "
            "distante, uma sombra no canto do olho. Mas não era impressão.",
        ],
        "desenvolvimento": [
            "Os sinais de {tema} foram ficando mais claros. Uma porta que se abre "
            "sozinha, um passo no corredor vazio, um sussurro chamando pelo nome.",
            "O relógio marcou três da manhã, a hora em que o silêncio pesa mais. "
            "E foi então que {tema} mostrou a sua verdadeira face.",
        ],
        "exemplo": [
            "Quem viveu {tema} conta a mesma coisa: primeiro o frio, depois o "
            "silêncio, e por último aquela sensação de estar sendo observado.",
        ],
        "conclusao": [
            "Até hoje ninguém explica {tema}. E se você ouvir um barulho hoje à "
            "noite... não olha para trás. Você teria coragem de voltar lá?",
        ],
        "cta": [
            "Se você chegou até aqui, deixa o like e se inscreve, porque a "
            "próxima história de terror é ainda mais assustadora que essa.",
        ],
    },
    "explicacao": {
        "gancho": [
            "Você sabe o que é {tema}? Hoje eu vou explicar de um jeito tão "
            "simples que qualquer pessoa entende. Fica até o fim.",
        ],
        "contexto": [
            "A ideia básica de {tema} é simples: por trás de algo que parece "
            "difícil, existe uma lógica clara. E quando você entende, tudo faz sentido.",
        ],
        "desenvolvimento": [
            "Pensa num exemplo do dia a dia: {tema} aparece em situações que "
            "você já viveu sem perceber. Quando você vê a ligação, o mistério acaba.",
            "E tem mais: quando você entende o básico de {tema}, consegue entender "
            "os detalhes. Cada parte se encaixa na outra, como um quebra-cabeça.",
        ],
        "exemplo": [
            "Um exemplo prático de {tema}: basta olhar ao redor para ver como "
            "isso funciona na vida real, todos os dias, sem que a gente note.",
        ],
        "conclusao": [
            "Resumindo: {tema} não é um bicho de sete cabeças. Agora que você "
            "entendeu, compartilha com alguém que também precisa saber disso.",
        ],
        "cta": [
            "E me diz nos comentários: qual assunto você quer que eu explique no "
            "próximo vídeo? Se inscreve e não perde o próximo.",
        ],
    },
    "comedia": {
        "gancho": [
            "Se você já passou por {tema}, vai se identificar. E se não passou... "
            "espera só, porque a sua hora vai chegar.",
        ],
        "contexto": [
            "Imagina a cena: tudo normal, um dia comum, quando de repente "
            "acontece {tema}. E aí, meu amigo, o caos começou.",
        ],
        "desenvolvimento": [
            "A primeira reação foi fingir que estava tudo bem. Sorriso amarelo, "
            "cabeça erguida, e por dentro um grito de socorro com {tema}.",
            "Aí {tema} só piorou. Cada tentativa de consertar deixava tudo dez "
            "vezes pior. Era como tentar apagar fogo com gasolina.",
        ],
        "exemplo": [
            "E no pior momento possível, claro, apareceu justamente aquela pessoa "
            "que não podia ver {tema} acontecendo. O timing da vergonha é perfeito.",
        ],
        "conclusao": [
            "No final, {tema} virou a melhor história para contar. Porque os "
            "maiores micos são as melhores lembranças, no fundo.",
        ],
        "cta": [
            "E você, já passou por algo assim com {tema}? Conta nos comentários "
            "e deixa o like, porque a próxima é ainda pior.",
        ],
    },
}

_VISUAIS = {
    "gancho": "close-up personagem curioso luz dramática",
    "contexto": "cenário amplo dia claro",
    "desenvolvimento": "cena ação detalhe movimento",
    "exemplo": "exemplo cotidiano luz natural",
    "conclusao": "por do sol esperança luz",
    "cta": "celebração luz colorida",
}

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


def _estimar_duracao(texto: str) -> float:
    return max(4.0, _palavras(texto) / PALAVRAS_POR_MINUTO * 60)


def _cena_de_bloco(banco, nome, tema, usados):
    """Uma cena original do bloco `nome`, ciclando as variantes."""
    frases = banco.get(nome) or banco["desenvolvimento"]
    idx = usados.get(nome, 0)
    frase = frases[idx % len(frases)]
    usados[nome] = idx + 1
    texto = frase.format(tema=tema)
    return {
        "texto": texto,
        "visual": _VISUAIS.get(nome, "cena luz"),
        "duracao_alvo": round(_estimar_duracao(texto), 1),
    }


# Ordem canônica dos blocos de um vídeo narrado.
_ORDEM_CANONICA = ["gancho", "contexto", "desenvolvimento", "exemplo",
                   "conclusao", "cta"]


def _roteiro_template_modelado(estrutura, tema_novo, tipo, duracao_min):
    """Monta o roteiro a partir dos blocos extraídos, com texto original.
    Os marcadores são esparsos (nem todo vídeo marca 'contexto' ou
    'exemplo' com palavras detectáveis), então os blocos do corpo
    (contexto, desenvolvimento, exemplo) são sempre preenchidos na
    ordem canônica; o CTA só entra se o vídeo original tiver um."""
    banco = _BANCOS.get(tipo, _BANCOS["historia"])
    extraidos = [b.get("bloco", "desenvolvimento")
                 for b in estrutura.get("blocos") or []]
    nomes = [n for n in _ORDEM_CANONICA
             if n in extraidos
             or n in ("contexto", "desenvolvimento", "exemplo")]
    if "gancho" not in nomes:
        nomes.insert(0, "gancho")
    if "conclusao" not in nomes:
        nomes.append("conclusao")
    tema = (tema_novo or "esse assunto").strip()
    titulo = f"{tema[:60].capitalize()} — modelado de um vídeo de sucesso"
    usados = {}
    cenas = [_cena_de_bloco(banco, nome, tema, usados) for nome in nomes]
    # Ajusta a duração: gera mais cenas do meio (cicla as variantes),
    # nunca repetindo o gancho nem o fim.
    alvo = int(duracao_min * PALAVRAS_POR_MINUTO)
    total = sum(_palavras(c["texto"]) for c in cenas)
    meio = [n for n in nomes[1:-1]] or nomes
    i = 0
    while total < alvo and len(cenas) < 1000:
        nova = _cena_de_bloco(banco, meio[i % len(meio)], tema, usados)
        cenas.insert(len(cenas) - 1, nova)
        total += _palavras(nova["texto"])
        i += 1
    gancho = cenas[0]["texto"] if cenas else ""
    return {
        "titulo": titulo,
        "gancho": gancho,
        "tipo": tipo,
        "cenas": cenas,
        "fonte": "template (modelado)",
        "modelado_de": estrutura.get("titulo_origem", ""),
        "tom_modelado": estrutura.get("tom", ""),
    }


def _roteiro_ollama_modelado(estrutura, tema_novo, tipo, duracao_min, modelo):
    """Pede ao Ollama local um roteiro original seguindo a estrutura."""
    blocos_txt = ", ".join(b.get("bloco", "") for b in estrutura.get("blocos", []))
    alvo = int(duracao_min * PALAVRAS_POR_MINUTO)
    n_cenas = max(3, min(12, round(duracao_min * 6)))
    instrucao = (
        "Você é um roteirista de vídeos narrados em português brasileiro. "
        "Crie um roteiro 100% ORIGINAL sobre: " + tema_novo + "\n"
        f"Tipo: {tipo}. Tom: {estrutura.get('tom', 'descontraído')}. "
        f"Estrutura a seguir, nesta ordem: {blocos_txt}. "
        f"Temas do vídeo original (só como referência de assunto): "
        f"{', '.join(estrutura.get('temas', []))}.\n"
        "ATENÇÃO: modele SÓ o formato, o ritmo e a ordem dos blocos. "
        "NÃO copie nenhuma frase do vídeo original — escreva tudo com "
        "suas próprias palavras.\n"
        f"O vídeo tem cerca de {duracao_min:.0f} minuto(s), com {n_cenas} cenas. "
        f"O texto narrado total deve ter cerca de {alvo} palavras. "
        "Responda SOMENTE com JSON válido, neste formato exato:\n"
        '{"titulo": "...", "gancho": "...", "cenas": '
        '[{"texto": "narração da cena", "visual": "descrição curta da imagem"}, ...]}\n'
        "Regras: narração descontraída; cada cena com 20 a 30 palavras; "
        "a última cena traz uma lição ou pergunta para o espectador."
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
            visual = str(cena.get("visual", "")).strip() or "céu luz"
            if texto:
                cenas.append({"texto": texto, "visual": visual,
                              "duracao_alvo": round(_estimar_duracao(texto), 1)})
        if not cenas:
            return None
        return {
            "titulo": str(roteiro.get("titulo", tema_novo[:60])),
            "gancho": str(roteiro.get("gancho", cenas[0]["texto"])),
            "tipo": tipo,
            "cenas": cenas,
            "fonte": f"ollama ({modelo}) — modelado",
            "modelado_de": estrutura.get("titulo_origem", ""),
            "tom_modelado": estrutura.get("tom", ""),
        }
    except Exception:
        return None


def roteiro_modelado(estrutura: dict, tema_novo: str, tipo: str = "historia",
                     duracao_min: float = 1.0) -> dict:
    """
    Gera um roteiro NOVO modelado na estrutura extraída: mesmo formato,
    ritmo e ordem de blocos, texto 100% original. Tenta o Ollama local;
    sem ele, usa os templates internos. Nunca quebra.
    Devolve dict no formato do app: titulo, gancho, tipo, cenas
    (cada cena: texto, visual, duracao_alvo), mais fonte, modelado_de
    e tom_modelado.
    """
    modelo = _ollama_disponivel()
    if modelo:
        roteiro = _roteiro_ollama_modelado(estrutura, tema_novo, tipo,
                                           duracao_min, modelo)
        if roteiro:
            return roteiro
    return _roteiro_template_modelado(estrutura, tema_novo, tipo, duracao_min)
