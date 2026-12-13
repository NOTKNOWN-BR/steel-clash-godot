"""
gerador/seo.py — Título, descrição e tags (SEO) do vídeo.

Gera 3 opções de título chamativo, uma descrição com CTA e uma lista de
tags, tudo a partir do prompt e do roteiro. Os títulos são honestos: usam
o tema real do vídeo e não inventam promessas que o vídeo não cumpre
(nada de "você não vai acreditar" para conteúdo que não entrega isso).

Salvo num arquivo .txt junto com o vídeo, para o upload manual no YouTube
ficar rápido (copiar e colar).
"""

import re

_TAGS_BASE = ["vídeo narrado", "história", "para você", "assista até o fim"]

_TAGS_POR_TIPO = {
    "tutorial": ["tutorial", "passo a passo", "aprenda", "como fazer", "dicas"],
    "terror": ["terror", "história de terror", "suspense", "medo", "assustador"],
    "comedia": ["comédia", "humor", "engraçado", "risada", "meme"],
    "propaganda": ["oferta", "promoção", "lançamento", "produto"],
    "explicacao": ["explicação", "curiosidade", "você sabia", "aprender"],
    "motivacional": ["motivação", "superação", "inspiração", "não desista"],
    "biblica": ["bíblia", "história bíblica", "fé", "deus", "palavra de deus"],
    "receita": ["receita", "culinária", "cozinha", "fácil", "delicioso"],
    "noticia": ["notícia", "últimas notícias", "aconteceu", "urgente"],
    "gameplay": ["gameplay", "jogos", "gamer", "game"],
    "historia": ["história", "conto", "narrativa"],
    "historia_real": ["história real", "parece mentira", "histórias reais", "animação 3d", "caso real", "inacreditável"],
    "curiosidade": ["curiosidade", "você sabia", "fatos", "incrível"],
    "geral": ["vídeo", "conteúdo"],
}


def _tema_limpo(prompt: str) -> str:
    tema = re.sub(r"^(faça|faca|fazer|crie|criar|gere|gerar)\s+(um|uma|o|a)?\s*"
                  r"(vídeo|video)?\s*(de|do|da|sobre)?\s*", "",
                  prompt.strip(), flags=re.IGNORECASE)
    tema = re.sub(r"^(vídeo de terror|video de terror|tutorial de|"
                  r"propaganda d[oa]|receita de|notícia sobre|noticia sobre)\s*",
                  "", tema, flags=re.IGNORECASE)
    tema = re.sub(r"^histórias? rea(?:l|is) (em 3d |que parece[m]? mentira)?[:\-—]\s*",
                  "", tema, flags=re.IGNORECASE)
    # corta qualificadores do fim (", contada de forma descontraída", etc.)
    tema = re.split(r",\s*(?:contad[oa]|narrad[oa]|de forma|em tom)\b",
                    tema, flags=re.IGNORECASE)[0].strip()
    # corta sufixo de gênero ("— uma história de terror", "— um vídeo de terror")
    tema = re.split(r"\s*[—\-–]\s*(?:uma?\s+)?(?:história|historia|vídeo|video)"
                    r"\s+de\s+(?:terror|suspense|com[eé]dia|motivacional|"
                    r"b[ií]blica|drama|romance|aventura|fantasia|fic[cç][aã]o)\b",
                    tema, flags=re.IGNORECASE)[0].strip()
    return tema.strip().strip(".") or prompt.strip()


def gerar_titulos(tema: str, tipo: str) -> list:
    """3 opções de título honestas, no tom do tipo do vídeo."""
    t = _tema_limpo(tema)[:70]
    T = t[0].upper() + t[1:] if t else "Este vídeo"
    if tipo == "tutorial":
        return [f"Como {t} — Passo a Passo Completo",
                f"{T}: Aprenda do Zero (Guia Simples)",
                f"Como {t} em Poucos Passos"]
    if tipo == "terror":
        return [f"{T} — A História de Terror Que Ninguém Conta",
                f"Terror: {T}",
                f"{T} | História de Terror para Ouvir à Noite"]
    if tipo == "propaganda":
        return [f"{T} — Você Precisa Conhecer",
                f"{T}: Veja Por Que Todo Mundo Está Falando Disso",
                f"Conheça {T}"]
    if tipo == "receita":
        return [f"Receita: {T} (Fácil e Deliciosa)",
                f"Como Fazer {T} — Receita Simples",
                f"{T} | Receita Passo a Passo"]
    if tipo == "noticia":
        return [f"{T} — O Que Aconteceu?",
                f"Notícia: {T}",
                f"{T} | Entenda o Que Aconteceu"]
    if tipo == "gameplay":
        return [f"Gameplay: {T}",
                f"{T} — O Momento Mais Insano da Partida",
                f"Jogando {T}"]
    if tipo == "motivacional":
        return [f"{T} — A Mensagem Que Você Precisava Ouvir",
                f"Motivação: {T}",
                f"{T} | Não Desista"]
    if tipo == "biblica":
        base = re.sub(r"^(a\s+)?história\s+de\s+", "", t, flags=re.IGNORECASE)
        base = base[0].upper() + base[1:] if base else T
        return [f"{T} — A História Completa da Bíblia",
                f"{T} | História Bíblica Narrada",
                f"A História de {base}"]
    if tipo == "explicacao":
        return [f"{T} — Explicado de Um Jeito Simples",
                f"O Que É {T}? Entenda Agora",
                f"{T}: Tudo o Que Você Precisa Saber"]
    if tipo == "historia_real":
        return [f"{T} — A História Real Que Parece Mentira",
                f"Isso Aconteceu de Verdade: {t}",
                f"{T} | Histórias Reais em 3D"]
    if tipo == "comedia":
        return [f"{T} — Você Vai Rir Disso",
                f"Comédia: {T}",
                f"{T} | O Vídeo Mais Engraçado do Dia"]
    return [f"{T} — A História Completa",
            f"{T} | Vídeo Narrado",
            f"{T} — Assista Até o Fim"]


def gerar_descricao(roteiro: dict, prompt: str, molde: dict | None) -> str:
    titulo = roteiro.get("titulo", prompt)
    gancho = roteiro.get("gancho", "")
    cta = (molde or {}).get("produto_cta") or (
        "Se inscreva no canal e ative o sininho para não perder os próximos vídeos.")
    linhas = [
        titulo,
        "",
        gancho,
        "",
        "Neste vídeo você vai ver a história completa, narrada do começo ao fim.",
        "",
        cta,
        "",
        "Deixe seu like e comente o que achou — sua opinião ajuda muito o canal!",
    ]
    return "\n".join(linhas)


def gerar_tags(prompt: str, tipo: str) -> list:
    palavras = [p for p in re.findall(r"[a-zA-Zà-úÀ-Ú]{4,}", _tema_limpo(prompt).lower())]
    vistas = set()
    tags = []
    for palavra in palavras:
        if palavra not in vistas and len(tags) < 6:
            vistas.add(palavra)
            tags.append(palavra)
    tags += _TAGS_POR_TIPO.get(tipo, _TAGS_POR_TIPO["geral"])
    tags += _TAGS_BASE
    # remove duplicadas mantendo a ordem
    unicas = list(dict.fromkeys(tags))
    return unicas[:15]


def gerar_seo(roteiro: dict, prompt: str, molde: dict | None) -> dict:
    tipo = roteiro.get("tipo", "geral")
    tema = _tema_limpo(prompt)
    titulos = gerar_titulos(tema, tipo)
    titulo_roteiro = (roteiro.get("titulo") or "").strip()
    if titulo_roteiro and titulo_roteiro not in titulos:
        titulos = [titulo_roteiro] + titulos[:2]
    return {
        "titulos": titulos,
        "descricao": gerar_descricao(roteiro, prompt, molde),
        "tags": gerar_tags(prompt, tipo),
    }


def texto_seo(seo: dict) -> str:
    linhas = ["TÍTULOS (escolha 1):"]
    for i, titulo in enumerate(seo["titulos"], 1):
        linhas.append(f"{i}. {titulo}")
    linhas += ["", "DESCRIÇÃO:", seo["descricao"], "", "TAGS:"]
    linhas.append(", ".join(seo["tags"]))
    return "\n".join(linhas)
