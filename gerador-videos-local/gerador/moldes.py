"""
gerador/moldes.py — Moldes (templates por canal).

Um molde guarda a identidade de um canal: nome, nicho, tom, tipo de vídeo,
estilo de edição, estilo de thumbnail, produto/CTA e preferências padrão
(voz, formato, música, legendas). Cada vídeo gerado segue o molde escolhido.

Os moldes ficam num arquivo JSON local (moldes.json, na raiz do projeto).
Nada vai para a nuvem.
"""

import json
import os

ARQUIVO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "moldes.json"
)

CAMPOS = [
    "nome", "nicho", "tom", "tipo", "estilo", "estilo_thumbnail",
    "produto_cta", "voz", "formato", "com_musica", "com_legendas",
    "duracao_min", "modo_animacao", "kokoro_velocidade",
]

_MOLDES_EXEMPLO = [
    {
        "nome": "Histórias Reais em 3D",
        "nicho": "histórias reais que parecem mentira, em animação 3D",
        "tom": "gancho forte nos primeiros segundos, capítulos com virada, retenção até o fim, prova perto do fechamento",
        "tipo": "historia_real",
        "estilo": "3d",
        "estilo_thumbnail": "3d",
        "produto_cta": "Se inscreve no canal: toda semana tem uma história real nova, em animação 3D. Comenta a sua teoria!",
        "voz": "masculina",
        "formato": "horizontal",
        "com_musica": True,
        "com_legendas": True,
        "duracao_min": 10,
        "modo_animacao": "3d",
        "kokoro_velocidade": 0.95,
    },
    {
        "nome": "Histórias Animadas",
        "nicho": "histórias bíblicas",
        "tom": "descontraído e respeitoso, narração calma",
        "tipo": "biblica",
        "estilo": "cinema",
        "estilo_thumbnail": "cinema",
        "produto_cta": "Conheça meus ebooks no link da descrição.",
        "voz": "feminina",
        "formato": "vertical",
        "com_musica": True,
        "com_legendas": True,
    },
    {
        "nome": "Contador Viral",
        "nicho": "histórias animadas com regra do mundo e contador",
        "tom": "rápido, teatral e engraçado, cenas curtas de reação",
        "tipo": "contador",
        "estilo": "flat",
        "estilo_thumbnail": "flat",
        "produto_cta": "Comenta o que você faria e segue para a próxima história.",
        "voz": "masculina",
        "formato": "vertical",
        "com_musica": True,
        "com_legendas": True,
    },
    {
        "nome": "Canal Dark",
        "nicho": "curiosidades e mistérios",
        "tom": "misterioso e direto, sem enrolação",
        "tipo": "explicacao",
        "estilo": "dinamico",
        "estilo_thumbnail": "dinamico",
        "produto_cta": "Se inscreva no canal e ative o sininho.",
        "voz": "masculina",
        "formato": "vertical",
        "com_musica": True,
        "com_legendas": True,
    },
]


def _garantir_arquivo():
    if not os.path.exists(ARQUIVO):
        with open(ARQUIVO, "w", encoding="utf-8") as f:
            json.dump(_MOLDES_EXEMPLO, f, ensure_ascii=False, indent=2)


def listar_moldes():
    """Devolve a lista de moldes salvos (cria o arquivo com exemplos
    na primeira vez)."""
    _garantir_arquivo()
    try:
        with open(ARQUIVO, encoding="utf-8") as f:
            dados = json.load(f)
        if not isinstance(dados, list):
            return []
        # Molde novo entra sem apagar os moldes que o usuário já tem —
        # uma única vez: se ele excluir depois, o molde não ressuscita
        # (marca local .moldes-instalados.json ao lado do moldes.json).
        nomes = {m.get("nome") for m in dados if isinstance(m, dict)}
        marca = os.path.join(os.path.dirname(ARQUIVO),
                             ".moldes-instalados.json")
        ja_instalados = set()
        if os.path.exists(marca):
            try:
                with open(marca, encoding="utf-8") as f:
                    ja_instalados = set(json.load(f))
            except Exception:
                ja_instalados = set()
        faltando = [m for m in _MOLDES_EXEMPLO
                    if m["nome"] in ("Contador Viral", "Histórias Reais em 3D")
                    and m["nome"] not in nomes
                    and m["nome"] not in ja_instalados]
        if faltando:
            dados = dados + faltando
            with open(ARQUIVO, "w", encoding="utf-8") as f:
                json.dump(dados, f, ensure_ascii=False, indent=2)
        novos = ja_instalados | {m["nome"] for m in _MOLDES_EXEMPLO
                                 if m["nome"] in nomes}
        if novos != ja_instalados:
            try:
                with open(marca, "w", encoding="utf-8") as f:
                    json.dump(sorted(novos), f, ensure_ascii=False)
            except Exception:
                pass
        return dados
    except Exception:
        return []


def obter_molde(nome: str):
    for molde in listar_moldes():
        if molde.get("nome") == nome:
            return molde
    return None


def salvar_molde(molde: dict):
    """Cria um molde novo ou atualiza o de mesmo nome. Devolve a lista."""
    moldes = listar_moldes()
    molde = {k: molde.get(k) for k in CAMPOS}
    for i, existente in enumerate(moldes):
        if existente.get("nome") == molde["nome"]:
            moldes[i] = molde
            break
    else:
        moldes.append(molde)
    with open(ARQUIVO, "w", encoding="utf-8") as f:
        json.dump(moldes, f, ensure_ascii=False, indent=2)
    return moldes


def excluir_molde(nome: str):
    moldes = [m for m in listar_moldes() if m.get("nome") != nome]
    with open(ARQUIVO, "w", encoding="utf-8") as f:
        json.dump(moldes, f, ensure_ascii=False, indent=2)
    return moldes


def nomes_moldes():
    return [m.get("nome", "") for m in listar_moldes() if m.get("nome")]
