"""
gerador/musica.py — Música de fundo instrumental, gerada localmente.

Ordem de tentativa:
1. Se existir algum .mp3/.wav em `assets/musica/` (música CC0 colocada pelo
   usuário), usa ele: ajusta o volume para bem baixo e repete/corta até a
   duração do vídeo com ffmpeg. Nunca baixa nada.
2. Senão, gera um pad ambiente com numpy: acordes suaves (Am – F – C – G)
   com senoides + harmônicos, ataque lento e volume baixo. É música
   original, sem direitos autorais, feita na hora.

Função principal:
- preparar_musica(duracao_seg, caminho_wav) -> caminho do WAV final
  (ou None, se a música estiver desligada / falhar)
"""

import glob
import math
import os
import subprocess
import wave

import numpy as np

ASSETS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "musica"
)

TAXA = 22050  # Hz — suficiente para música de fundo e leve para a CPU


# Acordes (frequências em Hz) — progressão calma: Am, F, C, G
_ACORDES = [
    [110.00, 164.81, 220.00, 261.63],   # Am
    [87.31, 174.61, 220.00, 261.63],    # F
    [130.81, 164.81, 196.00, 261.63],   # C
    [98.00, 146.83, 196.00, 246.94],    # G
]


def _pad_acorde(freqs, duracao, taxa=TAXA, volume=0.10):
    """Um acorde com ataque e liberação suaves (fade in/out)."""
    n = int(taxa * duracao)
    t = np.linspace(0, duracao, n, endpoint=False)
    sinal = np.zeros(n)
    for i, f in enumerate(freqs):
        # fundamental + harmônicos suaves (oitava e quinta)
        sinal += np.sin(2 * np.pi * f * t)
        sinal += 0.35 * np.sin(2 * np.pi * f * 2 * t)
        sinal += 0.15 * np.sin(2 * np.pi * f * 3 * t)
        # leve vibrato no acorde
        sinal += 0.08 * np.sin(2 * np.pi * (f * 1.005) * t)
    sinal /= len(freqs)
    # envelope: sobe em 1,5 s, desce nos últimos 1,5 s
    ataque = min(int(taxa * 1.5), n // 4)
    envelope = np.ones(n)
    envelope[:ataque] = np.linspace(0, 1, ataque)
    envelope[-ataque:] = np.linspace(1, 0, ataque)
    return sinal * envelope * volume


def _gerar_pad(duracao: float, caminho: str) -> str:
    """Gera o pad ambiente completo e salva como WAV 16-bit mono."""
    duracao_acorde = 8.0
    n_acordes = max(1, math.ceil(duracao / duracao_acorde))
    partes = []
    for i in range(n_acordes):
        acorde = _ACORDES[i % len(_ACORDES)]
        partes.append(_pad_acorde(acorde, duracao_acorde))
    audio = np.concatenate(partes)[: int(TAXA * duracao)]
    # fade geral de entrada/saída (2 s)
    fade = int(TAXA * 2)
    if len(audio) > 2 * fade:
        audio[:fade] *= np.linspace(0, 1, fade)
        audio[-fade:] *= np.linspace(1, 0, fade)
    audio = np.clip(audio, -1, 1)
    pcm = (audio * 32767).astype(np.int16)
    with wave.open(caminho, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TAXA)
        wf.writeframes(pcm.tobytes())
    return caminho


def _musica_de_asset(duracao: float, caminho: str):
    """Usa um mp3/wav CC0 de assets/musica/ (loop + volume baixo)."""
    arquivos = sorted(glob.glob(os.path.join(ASSETS_DIR, "*.mp3")) +
                      glob.glob(os.path.join(ASSETS_DIR, "*.wav")))
    if not arquivos:
        return None
    origem = arquivos[0]
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", origem,
             "-t", str(duracao), "-af", "volume=0.12,afade=t=in:st=0:d=2,"
             "afade=t=out:st={:.1f}:d=2".format(max(0, duracao - 2)),
             "-ar", str(TAXA), "-ac", "1", caminho],
            check=True, timeout=120,
        )
        if os.path.exists(caminho) and os.path.getsize(caminho) > 0:
            print(f"  [musica] usando arquivo de assets: {os.path.basename(origem)}")
            return caminho
    except Exception as e:
        print(f"  [musica] arquivo de assets falhou ({e}); gerando pad local.")
    return None


def preparar_musica(duracao: float, caminho: str):
    """Prepara a música de fundo com a duração do vídeo. Retorna o caminho
    do WAV, ou None se não for possível gerar."""
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    pronto = _musica_de_asset(duracao, caminho)
    if pronto:
        return pronto
    try:
        return _gerar_pad(duracao, caminho)
    except Exception as e:
        print(f"  [musica] não foi possível gerar música: {e}")
        return None
