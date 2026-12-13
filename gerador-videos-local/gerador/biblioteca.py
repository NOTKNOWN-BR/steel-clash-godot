"""
gerador/biblioteca.py — Painel "Meus vídeos".

Registra cada vídeo gerado num arquivo JSON local (videos.json, na raiz
do projeto): título, data, duração, molde, estilo, tipo e os caminhos do
vídeo, da thumbnail e do arquivo de SEO. A aba "Meus vídeos" da interface
lista tudo isso, sem upload automático para o YouTube.
"""

import json
import os

ARQUIVO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "videos.json"
)


def listar_videos():
    if not os.path.exists(ARQUIVO):
        return []
    try:
        with open(ARQUIVO, encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, list) else []
    except Exception:
        return []


def registrar_video(registro: dict):
    videos = listar_videos()
    videos.insert(0, registro)  # mais recente primeiro
    with open(ARQUIVO, "w", encoding="utf-8") as f:
        json.dump(videos, f, ensure_ascii=False, indent=2)
    return videos
