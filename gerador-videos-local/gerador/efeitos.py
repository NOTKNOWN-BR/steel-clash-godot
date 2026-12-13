"""
gerador/efeitos.py — Efeitos sonoros procedurais, locais e gratuitos.

Nenhum asset baixado: cada efeito é sintetizado com numpy (senoides,
ruído filtrado e envelopes), código original. Isso evita licença
duvidosa e funciona offline, em qualquer PC, sem custo:

- moeda/contador: arpejo curto de senoides agudas com decaimento;
- confete/pop: estalinhos de ruído filtrado;
- tempestade: trovão grave (ruído marrom) + chuva (ruído agudo baixo);
- mar/navio: ruído filtrado com balanço lento de volume;
- splash: estouro de ruído com decaimento rápido.

Os efeitos entram baixos, sincronizados com o começo de cada cena, e
nunca cobrem a narração (a mixagem final ainda faz ducking da música).
"""

import math
import os
import re
import unicodedata
import wave

import numpy as np

TAXA = 22050


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _tem(texto, *palavras):
    return any(re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])",
                         texto) for p in palavras)


def _envelope(n, ataque=0.01, decaimento=3.0):
    t = np.linspace(0, 1, n, endpoint=False)
    env = np.exp(-decaimento * t)
    a = max(1, int(n * ataque))
    env[:a] *= np.linspace(0, 1, a)
    return env


def _moeda(duracao=0.55, volume=0.16):
    n = int(TAXA * duracao)
    t = np.linspace(0, duracao, n, endpoint=False)
    sinal = np.zeros(n)
    for inicio, freq in ((0.0, 1318.5), (0.09, 1760.0), (0.18, 2637.0)):
        i = int(TAXA * inicio)
        trecho = np.sin(2 * np.pi * freq * t[:n - i])
        trecho += 0.35 * np.sin(2 * np.pi * freq * 2 * t[:n - i])
        sinal[i:] += trecho * _envelope(n - i, 0.01, 7.0)
    return sinal * volume


def _pop(duracao=0.16, volume=0.12, semente=1):
    rng = np.random.default_rng(semente)
    n = int(TAXA * duracao)
    ruido = rng.standard_normal(n)
    ruido = np.diff(np.concatenate(([0], ruido)))  # realça agudos
    return ruido * _envelope(n, 0.01, 18.0) * volume


def _confete(duracao=1.1, volume=0.10):
    n = int(TAXA * duracao)
    sinal = np.zeros(n)
    for i in range(9):
        inicio = int(TAXA * (0.05 + i * 0.11))
        pop = _pop(0.14, volume, semente=40 + i)
        fim = min(n, inicio + len(pop))
        sinal[inicio:fim] += pop[:fim - inicio]
    return sinal


def _trovao(duracao=2.6, volume=0.20):
    rng = np.random.default_rng(7)
    n = int(TAXA * duracao)
    ruido = rng.standard_normal(n)
    marrom = np.cumsum(ruido)
    marrom /= max(1e-9, np.max(np.abs(marrom)))
    # Suaviza (passa-baixas simples) para virar estrondo grave.
    janela = 240
    suave = np.convolve(marrom, np.ones(janela) / janela, mode="same")
    suave /= max(1e-9, np.max(np.abs(suave)))
    return suave * _envelope(n, 0.03, 1.5) * volume


def _chuva(duracao, volume=0.035):
    rng = np.random.default_rng(11)
    n = int(TAXA * duracao)
    ruido = rng.standard_normal(n)
    agudo = np.diff(np.concatenate(([0], ruido)))
    # Média móvel curta para não virar chiado áspero.
    suave = np.convolve(agudo, np.ones(6) / 6, mode="same")
    suave /= max(1e-9, np.max(np.abs(suave)))
    fade = min(int(TAXA * 0.8), n // 4 or 1)
    env = np.ones(n)
    env[:fade] *= np.linspace(0, 1, fade)
    env[-fade:] *= np.linspace(1, 0, fade)
    return suave * env * volume


def _mar(duracao, volume=0.045):
    rng = np.random.default_rng(13)
    n = int(TAXA * duracao)
    ruido = rng.standard_normal(n)
    suave = np.convolve(ruido, np.ones(180) / 180, mode="same")
    suave /= max(1e-9, np.max(np.abs(suave)))
    t = np.linspace(0, duracao, n, endpoint=False)
    balanco = 0.55 + 0.45 * np.sin(2 * np.pi * 0.14 * t)
    fade = min(int(TAXA * 1.0), n // 4 or 1)
    env = np.ones(n)
    env[:fade] *= np.linspace(0, 1, fade)
    env[-fade:] *= np.linspace(1, 0, fade)
    return suave * balanco * env * volume


def _splash(duracao=0.8, volume=0.14):
    rng = np.random.default_rng(17)
    n = int(TAXA * duracao)
    ruido = rng.standard_normal(n)
    suave = np.convolve(ruido, np.ones(24) / 24, mode="same")
    suave /= max(1e-9, np.max(np.abs(suave)))
    return suave * _envelope(n, 0.02, 4.5) * volume


def gerar_efeitos(cenas, duracoes, caminho):
    """Gera a trilha de efeitos alinhada às cenas. Devolve o caminho
    ou None se nenhuma cena pedir efeito."""
    total = sum(duracoes)
    n_total = int(TAXA * total) + TAXA
    trilha = np.zeros(n_total)
    usou = False

    def somar(sinal, inicio_seg):
        nonlocal usou
        i = int(TAXA * max(0.0, inicio_seg))
        fim = min(n_total, i + len(sinal))
        if fim > i:
            trilha[i:fim] += sinal[:fim - i]
            usou = True

    tempo = 0.0
    for cena, dur in zip(cenas, duracoes):
        texto = _normalizar((cena.get("visual") or "") + " " +
                            (cena.get("texto") or ""))
        if _tem(texto, "contador", "ganho", "moedas", "moeda", "dinheiro",
                "saldo") or "r$" in texto:
            somar(_moeda(), tempo + 0.35)
            somar(_moeda(volume=0.11), tempo + min(dur - 0.8, 2.2))
        if _tem(texto, "confete", "festa", "celebrar", "aniversario",
                "vitoria", "capa final"):
            somar(_confete(), tempo + 0.25)
        if _tem(texto, "tempestade", "trovao", "relampago", "diluvio"):
            somar(_trovao(), tempo + 0.4)
            somar(_chuva(dur), tempo)
        elif _tem(texto, "chuva"):
            somar(_chuva(dur), tempo)
        if _tem(texto, "mar", "navio", "barco", "praia", "ondas", "peixe"):
            somar(_mar(dur), tempo)
        if _tem(texto, "lancado ao mar", "caiu na agua", "mergulhou",
                "splash"):
            somar(_splash(), tempo + min(dur - 1.0, 3.0))
        tempo += dur
    if not usou:
        return None
    trilha = np.clip(trilha[:int(TAXA * total)], -0.9, 0.9)
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    pcm = (trilha * 32767).astype(np.int16)
    with wave.open(caminho, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TAXA)
        wf.writeframes(pcm.tobytes())
    return caminho
