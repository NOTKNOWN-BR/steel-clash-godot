"""
gerador/kokoro_vozes.py — Vozes locais grátis e ilimitadas (Kokoro TTS).

O Kokoro (hexgrad/Kokoro-82M, Apache 2.0) é um motor de voz neural
pequeno (82M de parâmetros) que roda 100% no PC, na CPU, sem chave de
API, sem internet depois de baixar o modelo (~350 MB na 1ª vez) e sem
limite de caracteres — diferente do ElevenLabs, cujo plano grátis dá
~10.000 caracteres/mês. É a opção "vozes boas, grátis e sem limite"
do app: qualidade bem acima do Piper, velocidade de CPU comum (cada
cena leva segundos num PC com vários núcleos; bem mais rápido que a
voz clonada, que leva minutos por cena).

Vozes pt-BR: pf_dora (feminina), pm_alex e pm_santa (masculinas).
Também tem vozes em inglês, espanhol, francês e italiano. Alemão não
tem voz no Kokoro 82M — nesse idioma o app avisa e usa o Edge-TTS.

Instalação (só na 1ª vez, no PC do usuário): clique duas vezes em
INSTALAR-VOZES-GRATIS.bat na pasta do app — ele instala o torch de
CPU e o kokoro sozinho, sem terminal. Enquanto não estiver instalado,
`disponivel()` devolve False com a explicação em pt-BR e a narração
cai para o Edge-TTS grátis, sem travar o vídeo.
"""

import importlib.util
import os
import wave

MODELO_KOKORO = "hexgrad/Kokoro-82M"
TAXA_AMOSTRAGEM = 24000

# Idioma do app -> (lang_code do Kokoro, {gênero: voz}).
# Alemão (de) não tem voz no Kokoro 82M: fica de fora de propósito e
# a narração usa o Edge-TTS nesse idioma (aviso claro, sem travar).
VOZES_POR_IDIOMA = {
    "pt-BR": ("p", {"feminina": "pf_dora", "masculina": "pm_alex"}),
    "en": ("a", {"feminina": "af_heart", "masculina": "am_adam"}),
    "es": ("e", {"feminina": "ef_dora", "masculina": "em_alex"}),
    "fr": ("f", {"feminina": "ff_siwis", "masculina": "ff_siwis"}),
    "it": ("i", {"feminina": "if_sara", "masculina": "im_nicola"}),
}

# Catálogo de vozes com nome para o seletor da interface (experiência
# de estúdio de voz, código e vozes 100% abertos — nada do ElevenLabs).
# Cada item: (rótulo na interface, nome da voz no Kokoro, lang_code,
# idioma do app). Escolher uma voz aqui manda na narração: a voz e o
# idioma dela vencem o padrão automático (idioma do vídeo + gênero).
VOZES_NOMEADAS = [
    ("Dora — feminina, português (pf_dora)", "pf_dora", "p", "pt-BR"),
    ("Alex — masculina, português (pm_alex)", "pm_alex", "p", "pt-BR"),
    ("Santa — masculina, português (pm_santa)", "pm_santa", "p", "pt-BR"),
    ("Heart — feminina, inglês (af_heart)", "af_heart", "a", "en"),
    ("Bella — feminina, inglês (af_bella)", "af_bella", "a", "en"),
    ("Adam — masculina, inglês (am_adam)", "am_adam", "a", "en"),
    ("Michael — masculina, inglês (am_michael)", "am_michael", "a", "en"),
    ("Dora — feminina, espanhol (ef_dora)", "ef_dora", "e", "es"),
    ("Alex — masculina, espanhol (em_alex)", "em_alex", "e", "es"),
    ("Santa — masculina, espanhol (em_santa)", "em_santa", "e", "es"),
    ("Siwis — feminina, francês (ff_siwis)", "ff_siwis", "f", "fr"),
    ("Sara — feminina, italiano (if_sara)", "if_sara", "i", "it"),
    ("Nicola — masculina, italiano (im_nicola)", "im_nicola", "i", "it"),
]
ROTULO_VOZ_AUTOMATICA = "(automática pelo idioma e gênero do vídeo)"

# Frase de teste do botão "Ouvir a voz", por idioma da voz.
FRASES_TESTE = {
    "pt-BR": "Olá! Eu sou uma voz local, grátis e sem limite. "
             "Posso narrar o seu vídeo inteiro.",
    "en": "Hello! I am a local voice, free and unlimited. "
          "I can narrate your whole video.",
    "es": "¡Hola! Soy una voz local, gratis y sin límite. "
          "Puedo narrar tu video entero.",
    "fr": "Bonjour ! Je suis une voix locale, gratuite et sans limite. "
          "Je peux narrer toute votre vidéo.",
    "it": "Ciao! Sono una voce locale, gratuita e senza limiti. "
          "Posso narrare tutto il tuo video.",
}

# Cache de pipelines por lang_code: carregar o modelo leva segundos e
# ele é reaproveitado em todas as cenas do vídeo.
_PIPELINES = {}


def _tem_kokoro_neste_interpretador():
    """True se kokoro + torch são importáveis aqui (sem importar)."""
    try:
        return (importlib.util.find_spec("kokoro") is not None
                and importlib.util.find_spec("torch") is not None)
    except Exception:
        return False


def _tem_kokoro_no_venv_do_app():
    """True se o venv do app tem kokoro + torch instalados (só disco)."""
    raiz_app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    venv = os.path.join(raiz_app, "venv")
    # Windows: venv/Lib/site-packages. Linux: venv/lib/<versao>/site-packages.
    site_win = os.path.join(venv, "Lib", "site-packages")
    if (os.path.isdir(os.path.join(site_win, "kokoro"))
            and os.path.isdir(os.path.join(site_win, "torch"))):
        return True
    lib = os.path.join(venv, "lib")
    if not os.path.isdir(lib):
        return False
    for versao in os.listdir(lib):
        site = os.path.join(lib, versao, "site-packages")
        if (os.path.isdir(os.path.join(site, "kokoro"))
                and os.path.isdir(os.path.join(site, "torch"))):
            return True
    return False


def disponivel(idioma="pt-BR"):
    """Diz se as vozes grátis locais podem rodar nesta máquina.

    Retorna (bool, motivo): motivo é uma frase em pt-BR explicando o
    estado — ou o que falta instalar. Não importa torch nem o modelo:
    só olha os pacotes. `idioma` entra porque alemão não tem voz no
    Kokoro: nesse caso devolve False com o aviso para usar Edge-TTS.
    """
    if idioma not in VOZES_POR_IDIOMA:
        return (False,
                f"Vozes grátis locais: o Kokoro não tem voz em "
                f"'{idioma}' — usando o Edge-TTS grátis nesse idioma.")
    if _tem_kokoro_neste_interpretador() or _tem_kokoro_no_venv_do_app():
        return (True,
                "Kokoro instalado: vozes locais grátis e ilimitadas "
                "(pt-BR pf_dora/pm_alex). O modelo (~350 MB) baixa "
                "sozinho na primeira narração, com internet.")
    return (False,
            "Vozes grátis locais indisponíveis: o Kokoro ainda não "
            "está instalado. Clique duas vezes em "
            "INSTALAR-VOZES-GRATIS.bat na pasta do app — ele instala "
            "tudo sozinho, sem terminal — ou rode no terminal, um "
            "comando de cada vez: venv\\Scripts\\python.exe -m pip "
            "install torch --index-url "
            "https://download.pytorch.org/whl/cpu e depois "
            "venv\\Scripts\\python.exe -m pip install kokoro "
            "\"transformers==4.57.3\".")


def _pipeline(lang_code):
    """Devolve o KPipeline do idioma, criando e cacheando na 1ª vez."""
    if lang_code not in _PIPELINES:
        from kokoro import KPipeline
        _PIPELINES[lang_code] = KPipeline(lang_code=lang_code,
                                          repo_id=MODELO_KOKORO)
    return _PIPELINES[lang_code]


def _velocidade(ritmo):
    """Converte o ritmo do Edge-TTS (ex.: '-15%') em speed do Kokoro."""
    try:
        pct = float(str(ritmo).strip().rstrip("%"))
    except (TypeError, ValueError):
        return 1.0
    return max(0.7, min(1.3, 1.0 + pct / 100.0))


def sintetizar(texto, caminho_wav, voz="feminina", idioma="pt-BR",
               ritmo=None, voz_nomeada=None, velocidade=1.0):
    """Sintetiza `texto` com o Kokoro e salva em `caminho_wav`.

    `voz_nomeada`: rótulo de VOZES_NOMEADAS escolhido no seletor da
    interface — quando informado, a voz e o idioma dela vencem o
    padrão automático (`voz` + `idioma`). `velocidade`: multiplicador
    ajustável pelo usuário (0.7 a 1.3; 1.0 = normal), aplicado por
    cima do ritmo do tipo de vídeo.
    Retorna (True, info) ou (False, "mensagem de erro em pt-BR").
    Nunca levanta exceção: todo erro vira mensagem clara para a
    narração cair no Edge-TTS sem quebrar o vídeo.
    """
    escolhida = None
    if voz_nomeada and voz_nomeada != ROTULO_VOZ_AUTOMATICA:
        for rotulo, nome, lang, idi in VOZES_NOMEADAS:
            if rotulo == voz_nomeada:
                escolhida = (nome, lang, idi)
                break
    idioma_efetivo = escolhida[2] if escolhida else idioma
    ok_disp, motivo = disponivel(idioma_efetivo)
    if not ok_disp:
        return False, motivo
    if escolhida:
        nome_voz, lang_code = escolhida[0], escolhida[1]
    else:
        lang_code, vozes = VOZES_POR_IDIOMA[idioma]
        nome_voz = vozes.get(voz, vozes["feminina"])
    try:
        import numpy as np
        pipe = _pipeline(lang_code)
        partes = []
        speed = _velocidade(ritmo) * max(0.7, min(1.3, float(velocidade or 1.0)))
        for _grafemas, _fonemas, audio in pipe(
                texto, voice=nome_voz, speed=speed):
            partes.append(np.asarray(audio, dtype=np.float32))
        if not partes:
            return False, "Kokoro não gerou áudio para este texto."
        completo = np.concatenate(partes)
        if completo.size == 0:
            return False, "Kokoro gerou áudio vazio para este texto."
        pcm = (np.clip(completo, -1.0, 1.0) * 32767).astype("<i2")
        os.makedirs(os.path.dirname(os.path.abspath(caminho_wav)),
                    exist_ok=True)
        with wave.open(caminho_wav, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(TAXA_AMOSTRAGEM)
            wav.writeframes(pcm.tobytes())
        dur = completo.size / TAXA_AMOSTRAGEM
        return True, f"Kokoro {nome_voz}: {dur:.1f}s de narração local."
    except Exception as e:
        return False, f"Kokoro falhou ({e})."


def testar_voz(voz_nomeada=None, voz="feminina", idioma="pt-BR",
               velocidade=1.0, pasta=None):
    """Gera uma frase curta de teste para o botão "Ouvir a voz".

    Retorna (caminho_wav ou None, mensagem em pt-BR). Nunca levanta
    exceção: sem o Kokoro instalado, devolve a explicação de como
    instalar (1 clique) em vez do áudio.
    """
    idioma_efetivo = idioma
    if voz_nomeada and voz_nomeada != ROTULO_VOZ_AUTOMATICA:
        for rotulo, _nome, _lang, idi in VOZES_NOMEADAS:
            if rotulo == voz_nomeada:
                idioma_efetivo = idi
                break
    frase = FRASES_TESTE.get(idioma_efetivo, FRASES_TESTE["pt-BR"])
    base = pasta or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "saida")
    caminho = os.path.join(base, "_teste_voz_kokoro.wav")
    ok, info = sintetizar(frase, caminho, voz=voz, idioma=idioma,
                          voz_nomeada=voz_nomeada, velocidade=velocidade)
    if not ok:
        return None, info
    return caminho, info
