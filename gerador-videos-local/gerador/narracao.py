"""
gerador/narracao.py — Narração em pt-BR por cena.

Ordem de tentativa (tudo grátis, sem chave de API):
1. edge-tts — vozes neurais da Microsoft Edge, grátis e sem chave.
   Voz feminina: pt-BR-FranciscaNeural | masculina: pt-BR-AntonioNeural.
   Precisa de internet. Narração um pouco mais lenta (-5%) para ficar
   confortável de ouvir.
2. Piper — TTS neural offline (MIT), roda na CPU sem internet depois de
   baixar o modelo de voz (pt-BR, ~63 MB, baixado sozinho na primeira
   vez). Voz masculina Faber. Para voz feminina, o pitch é elevado com
   o filtro rubberband do ffmpeg.
3. pyttsx3 — TTS offline do sistema (espeak no Linux). Qualidade menor,
   mas funciona sem internet.
4. Silêncio com a duração estimada — o vídeo continua sendo montado e o
   log avisa o que aconteceu.

Motor OPCIONAL: ElevenLabs (vozes premium, precisa de chave da API —
plano grátis ~10.000 caracteres/mês). Só entra quando o usuário escolhe
o motor "elevenlabs" na interface e cola a chave (que fica só no PC
dele, em config.json). Se falhar ou não houver chave, cai para o
Edge-TTS e avisa em ULTIMO_ERRO_ELEVENLABS, sem quebrar o vídeo.
A chamada usa só a biblioteca padrão (urllib), sem dependência nova.

Motor OPCIONAL: voz clonada (Qwen3-TTS 0.6B-Base, Apache 2.0, grátis,
local, sem chave). Só entra quando o usuário escolhe o motor "clonada"
na interface e há uma amostra de voz (a amostra aprovada do usuário ou
uma enviada por ele, com a transcrição exata). A síntese é LENTA na CPU
(vários minutos por cena) — para vídeos curtos, ou deixe rodando.
Se falhar ou não houver amostra/motor, cai para o Edge-TTS e avisa em
ULTIMO_ERRO_CLONAGEM, sem quebrar o vídeo. Só clone a sua própria voz
ou vozes com permissão.

Motor OPCIONAL: vozes grátis locais (Kokoro TTS, Apache 2.0, grátis,
local, sem chave e sem limite de caracteres — a alternativa local ao
ElevenLabs). Só entra quando o usuário escolhe o motor "kokoro" na
interface. Vozes pt-BR pf_dora (feminina) e pm_alex (masculina), mais
inglês, espanhol, francês e italiano; alemão não tem voz no Kokoro.
Precisa do kokoro instalado (INSTALAR-VOZES-GRATIS.bat, 1 clique) e o
modelo (~350 MB) baixa sozinho na primeira narração. Se não estiver
instalado ou falhar, cai para o Edge-TTS e avisa em
ULTIMO_ERRO_KOKORO, sem quebrar o vídeo.

Funções principais:
- sintetizar(texto, caminho, voz) -> (caminho, duracao_seg, motor_usado)
- duracao_audio(caminho) -> segundos (via ffprobe)
- estimar_duracao(texto) -> segundos (~150 palavras/minuto)
"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import wave

PALAVRAS_POR_MINUTO = 150

VOZES = {
    "feminina": "pt-BR-FranciscaNeural",
    "masculina": "pt-BR-AntonioNeural",
}


def _voz_edge(idioma: str, genero: str) -> str:
    """Voz Edge-TTS do idioma pedido. Os nomes estão conferidos em
    gerador/idiomas.py (VOZES_EDGE); se o módulo não estiver disponível,
    cai para a voz pt-BR."""
    try:
        from .idiomas import voz_edge as _voz_edge_idioma
        return _voz_edge_idioma(idioma, genero)
    except Exception:
        return VOZES.get(genero, VOZES["feminina"])

# ElevenLabs (opcional, precisa de chave da API): vozes padrão conhecidas
# que funcionam com o modelo multilíngue (eleven_multilingual_v2).
# IDs amplamente documentados no site do ElevenLabs; se algum não
# funcionar na conta do usuário, o erro da API aparece na interface.
VOZES_ELEVENLABS = {
    "Rachel — feminina, calma": "21m00Tcm4TlvDq8ikWAM",
    "Bella — feminina, suave": "EXAVITQu4vr4xnSDxMaL",
    "Domi — feminina, jovem": "AZnzlk1XvdvUeBnXmlld",
    "Adam — masculina, grave": "pNInz6obpgDQGcFmaJgB",
    "Antoni — masculina, calma": "ErXwobaYiN019PkySvjV",
    "Josh — masculina, jovem": "TxGEqnHWrfWFTfGW9XjX",
}
# Voz padrão do ElevenLabs quando o usuário não escolhe uma específica.
VOZ_ELEVENLABS_PADRAO = {
    "feminina": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "masculina": "pNInz6obpgDQGcFmaJgB",  # Adam
}
# Última falha do ElevenLabs, em pt-BR ("" quando não houve falha).
# A interface lê esta variável depois de gerar o vídeo para avisar.
ULTIMO_ERRO_ELEVENLABS = ""
# Última falha da voz clonada, em pt-BR ("" quando não houve falha).
ULTIMO_ERRO_CLONAGEM = ""
# Última falha das vozes grátis locais (Kokoro), em pt-BR.
ULTIMO_ERRO_KOKORO = ""

# Piper (offline): modelo de voz pt-BR incluído no projeto.
_VOZES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "assets", "vozes")
_MODELO_PIPER = os.path.join(_VOZES_DIR, "pt_BR-faber-medium.onnx")
_URL_PIPER = ("https://huggingface.co/rhasspy/piper-voices/resolve/main/"
              "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx")
_VOZ_PIPER = None  # cache do modelo carregado

# Ritmo da narração (edge-tts "rate") por tipo de vídeo.
# Terror fala mais devagar, propaganda mais animada; o resto usa o padrão.
RITMO_POR_TIPO = {
    "terror": "-15%",
    "propaganda": "+10%",
    "comedia": "+5%",
    "noticia": "+0%",
    "gameplay": "+5%",
    "tutorial": "-5%",
    "explicacao": "-5%",
    "motivacional": "-5%",
    "biblica": "-5%",
    "historia": "-5%",
    "historia_real": "+0%",
    "receita": "-5%",
    "curiosidade": "-5%",
    "geral": "-5%",
}
RITMO_PADRAO = "-5%"


def estimar_duracao(texto: str) -> float:
    """Duração estimada da fala em segundos."""
    palavras = len(re.findall(r"\w+", texto))
    return max(4.0, palavras / PALAVRAS_POR_MINUTO * 60)


def duracao_audio(caminho: str) -> float:
    """Duração real de um arquivo de áudio via ffprobe. 0.0 se falhar."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", caminho],
            capture_output=True, text=True, timeout=30,
        )
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def _silencio(caminho: str, duracao: float) -> None:
    """Cria um WAV de silêncio com a duração pedida."""
    taxa = 22050
    n = int(taxa * duracao)
    with wave.open(caminho, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(taxa)
        wf.writeframes(b"\x00\x00" * n)


def _preparar_ssl_e_proxy():
    """Ajustes de rede para o edge-tts:
    - edge-tts fixa o CA bundle no certifi e ignora o SSL_CERT_FILE do
      sistema; em redes com proxy MITM (como esta VM) isso quebra a
      verificação do certificado. Trocamos o contexto SSL por um que
      confia no bundle do sistema (que inclui o CA do proxy, via
      SSL_CERT_FILE) E no certifi.
    - o proxy precisa ser passado explicitamente ao Communicate.
    Retorna a URL do proxy (ou None). Não faz nada no PC do usuário
    sem proxy: o contexto padrão continua valendo."""
    proxy = (os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
             or os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY"))
    try:
        import ssl as _ssl
        import edge_tts.communicate as _comm
        import edge_tts.network as _net
        import edge_tts.voices as _voices

        ctx = _ssl.create_default_context()  # respeita SSL_CERT_FILE
        try:
            import certifi
            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:
            pass
        # Atenção: communicate.py e voices.py importam SSL_CTX com
        # "from .network import SSL_CTX" — é preciso trocar o nome em
        # cada módulo, não só em network.
        _net.SSL_CTX = ctx
        _comm.SSL_CTX = ctx
        _voices.SSL_CTX = ctx
    except Exception as e:
        print(f"  [narracao] aviso: não consegui ajustar o SSL ({e})")
    return proxy


async def _edge_tts_async(texto: str, caminho: str, voz: str, ritmo: str,
                          proxy) -> bool:
    import edge_tts

    comunicador = edge_tts.Communicate(texto, voz, rate=ritmo, proxy=proxy)
    await comunicador.save(caminho)
    return os.path.exists(caminho) and os.path.getsize(caminho) > 0


def _sintetizar_edge_tts(texto: str, caminho: str, voz: str, ritmo: str) -> bool:
    try:
        proxy = _preparar_ssl_e_proxy()
        asyncio.run(_edge_tts_async(texto, caminho, voz, ritmo, proxy))
        return True
    except Exception as e:
        print(f"  [narracao] edge-tts falhou: {e}")
        return False


def _baixar_voz_piper() -> bool:
    """Baixa o modelo de voz do Piper na primeira vez (63 MB, HuggingFace).
    Retorna True se o arquivo .onnx (e o .json) existir no fim."""
    if os.path.exists(_MODELO_PIPER) and os.path.getsize(_MODELO_PIPER) > 1_000_000:
        return True
    try:
        import urllib.request

        os.makedirs(_VOZES_DIR, exist_ok=True)
        print("  [narracao] baixando voz do Piper (pt-BR, ~63 MB, só na 1ª vez)...")
        urllib.request.urlretrieve(_URL_PIPER, _MODELO_PIPER)
        urllib.request.urlretrieve(_URL_PIPER + ".json", _MODELO_PIPER + ".json")
        return os.path.exists(_MODELO_PIPER)
    except Exception as e:
        print(f"  [narracao] não consegui baixar a voz do Piper: {e}")
        return False


def _carregar_piper():
    global _VOZ_PIPER
    if _VOZ_PIPER is not None:
        return _VOZ_PIPER
    try:
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        _VOZ_PIPER = PiperVoice.load(_MODELO_PIPER)
        return _VOZ_PIPER
    except Exception as e:
        print(f"  [narracao] Piper falhou ao carregar: {e}")
        return None


def _sintetizar_piper(texto: str, caminho: str, voz: str) -> bool:
    """TTS neural offline com Piper. Voz feminina usa pitch elevado."""
    if not _baixar_voz_piper():
        return False
    modelo = _carregar_piper()
    if modelo is None:
        return False
    try:
        caminho_wav = os.path.splitext(caminho)[0] + ".wav"
        with wave.open(caminho_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(modelo.config.sample_rate)
            for chunk in modelo.synthesize(texto):
                wf.writeframes(chunk.audio_int16_bytes)
        if voz == "feminina":
            # Não há voz feminina pt-BR no Piper; eleva o pitch da voz
            # masculina para soar mais aguda (mantém o tempo).
            caminho_agudo = os.path.splitext(caminho)[0] + "_agudo.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", caminho_wav,
                 "-af", "rubberband=pitch=1.22", caminho_agudo],
                check=True, timeout=120,
            )
            os.replace(caminho_agudo, caminho_wav)
        os.replace(caminho_wav, caminho)
        return os.path.exists(caminho) and os.path.getsize(caminho) > 0
    except Exception as e:
        print(f"  [narracao] Piper falhou: {e}")
        return False


def _sintetizar_pyttsx3(texto: str, caminho: str) -> bool:
    """TTS offline com pyttsx3 (espeak). Salva WAV."""
    try:
        import pyttsx3

        motor = pyttsx3.init()
        motor.setProperty("rate", 150)
        # tenta escolher uma voz pt-BR, se existir
        for v in motor.getProperty("voices"):
            nome = (v.name or "").lower()
            lang = ""
            try:
                lang = (v.languages[0].decode() if isinstance(v.languages[0], bytes)
                        else str(v.languages[0])).lower()
            except Exception:
                pass
            if "pt" in nome or "portugu" in nome or "pt_br" in lang or "pt-br" in lang:
                motor.setProperty("voice", v.id)
                break
        motor.save_to_file(texto, caminho)
        motor.runAndWait()
        return os.path.exists(caminho) and os.path.getsize(caminho) > 0
    except Exception as e:
        print(f"  [narracao] pyttsx3 falhou: {e}")
        return False


def _sintetizar_elevenlabs(texto: str, caminho: str, api_key: str,
                           voice_id: str):
    """Narração via ElevenLabs (opcional, precisa de chave da API).
    Usa só a biblioteca padrão (urllib) — sem dependência nova.
    Salva mp3 em `caminho`.
    Retorna (True, "") ou (False, "mensagem de erro em pt-BR").
    Nunca levanta exceção: todo erro vira mensagem clara."""
    global ULTIMO_ERRO_ELEVENLABS
    ULTIMO_ERRO_ELEVENLABS = ""
    if not api_key or not str(api_key).strip():
        ULTIMO_ERRO_ELEVENLABS = (
            "ElevenLabs: nenhuma chave da API informada. Cole a chave no "
            "campo 'Chave da API ElevenLabs' ou escolha outro motor de voz.")
        print(f"  [narracao] {ULTIMO_ERRO_ELEVENLABS}")
        return False, ULTIMO_ERRO_ELEVENLABS
    if not voice_id or not str(voice_id).strip():
        ULTIMO_ERRO_ELEVENLABS = "ElevenLabs: nenhuma voz escolhida."
        print(f"  [narracao] {ULTIMO_ERRO_ELEVENLABS}")
        return False, ULTIMO_ERRO_ELEVENLABS
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{str(voice_id).strip()}"
    corpo = json.dumps({
        "text": texto,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=corpo, method="POST")
    req.add_header("Accept", "audio/mpeg")
    req.add_header("Content-Type", "application/json")
    req.add_header("xi-api-key", str(api_key).strip())
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            dados = resp.read()
        if not dados or len(dados) < 100:
            raise ValueError("resposta vazia da API")
        with open(caminho, "wb") as f:
            f.write(dados)
        return True, ""
    except urllib.error.HTTPError as e:
        try:
            detalhe = json.loads(e.read().decode("utf-8", "ignore"))
            msg = (detalhe.get("detail", {}) or {}).get("message", "") or str(detalhe)
        except Exception:
            msg = ""
        if e.code == 401:
            erro = ("ElevenLabs: chave da API inválida. Confira a chave "
                    "copiada em elevenlabs.io (Profile → API Keys).")
        elif e.code == 402:
            erro = ("ElevenLabs: sem créditos no plano. O plano grátis dá "
                    "~10.000 caracteres por mês — o limite do mês acabou.")
        elif e.code == 422:
            erro = ("ElevenLabs: voz inválida. Confira o ID da voz "
                    "escolhida ou use uma das vozes da lista.")
        elif e.code == 429:
            erro = ("ElevenLabs: muitas requisições. Espere um pouco "
                    "e tente de novo.")
        else:
            erro = f"ElevenLabs: erro {e.code} da API. {msg}"
        ULTIMO_ERRO_ELEVENLABS = erro
        print(f"  [narracao] {erro}")
        return False, erro
    except urllib.error.URLError as e:
        erro = ("ElevenLabs: sem internet ou API fora do ar. "
                f"Detalhe: {e.reason}")
        ULTIMO_ERRO_ELEVENLABS = erro
        print(f"  [narracao] {erro}")
        return False, erro
    except Exception as e:
        erro = f"ElevenLabs: falha inesperada ({e})."
        ULTIMO_ERRO_ELEVENLABS = erro
        print(f"  [narracao] {erro}")
        return False, erro


def _sintetizar_clonada(texto: str, caminho: str, amostra_wav, idioma: str):
    """Narração com voz clonada (Qwen3-TTS, local, grátis).
    Retorna (True, caminho_wav) ou (False, "mensagem de erro em pt-BR").
    Nunca levanta exceção: todo erro vira mensagem clara.
    Se não houver amostra, tenta a amostra padrão do usuário."""
    global ULTIMO_ERRO_CLONAGEM
    ULTIMO_ERRO_CLONAGEM = ""
    try:
        from . import clonagem as mod_clonagem
    except Exception as e:
        ULTIMO_ERRO_CLONAGEM = (
            f"Voz clonada: não consegui carregar o módulo de clonagem ({e}).")
        print(f"  [narracao] {ULTIMO_ERRO_CLONAGEM}")
        return False, ULTIMO_ERRO_CLONAGEM
    amostra = amostra_wav or mod_clonagem.amostra_padrao()
    if not amostra:
        ULTIMO_ERRO_CLONAGEM = (
            "Voz clonada: nenhuma amostra de voz. Envie um áudio de "
            "amostra (6 a 30 s) na interface ou use a amostra aprovada.")
        print(f"  [narracao] {ULTIMO_ERRO_CLONAGEM}")
        return False, ULTIMO_ERRO_CLONAGEM
    ok_disp, motivo = mod_clonagem.disponivel()
    if not ok_disp:
        ULTIMO_ERRO_CLONAGEM = f"Voz clonada: {motivo}"
        print(f"  [narracao] {ULTIMO_ERRO_CLONAGEM}")
        return False, ULTIMO_ERRO_CLONAGEM
    idioma_qwen = "en" if str(idioma).strip().lower().startswith("en") else "pt"
    caminho_wav = os.path.splitext(caminho)[0] + "_clonada.wav"
    try:
        ok, _dur, info = mod_clonagem.sintetizar_clonado(
            texto, caminho_wav, amostra, idioma=idioma_qwen)
    except Exception as e:
        ok, info = False, f"falha inesperada ({e})"
    if not ok:
        ULTIMO_ERRO_CLONAGEM = f"Voz clonada: {info}"
        print(f"  [narracao] {ULTIMO_ERRO_CLONAGEM}")
        return False, ULTIMO_ERRO_CLONAGEM
    print(f"  [narracao] voz clonada: {info}")
    return True, caminho_wav


def _sintetizar_kokoro(texto: str, caminho: str, voz: str, idioma: str,
                       ritmo: str = None, voz_nomeada: str = None,
                       velocidade: float = 1.0):
    """Narração com vozes grátis locais (Kokoro, local, sem limite).
    Retorna (True, caminho_wav) ou (False, "mensagem de erro em pt-BR").
    Nunca levanta exceção: todo erro vira mensagem clara."""
    global ULTIMO_ERRO_KOKORO
    ULTIMO_ERRO_KOKORO = ""
    try:
        from . import kokoro_vozes as mod_kokoro
    except Exception as e:
        ULTIMO_ERRO_KOKORO = (
            f"Vozes grátis locais: não consegui carregar o módulo "
            f"do Kokoro ({e}).")
        print(f"  [narracao] {ULTIMO_ERRO_KOKORO}")
        return False, ULTIMO_ERRO_KOKORO
    caminho_wav = os.path.splitext(caminho)[0] + "_kokoro.wav"
    try:
        ok, info = mod_kokoro.sintetizar(
            texto, caminho_wav, voz=voz, idioma=idioma, ritmo=ritmo,
            voz_nomeada=voz_nomeada, velocidade=velocidade)
    except Exception as e:
        ok, info = False, f"falha inesperada ({e})"
    if not ok:
        ULTIMO_ERRO_KOKORO = f"Vozes grátis locais: {info}"
        print(f"  [narracao] {ULTIMO_ERRO_KOKORO}")
        return False, ULTIMO_ERRO_KOKORO
    print(f"  [narracao] {info}")
    return True, caminho_wav



# ----------------------------------------------------------------------
# Entrega natural da narração.
#
# TTS lendo a cena inteira de uma vez soa como robô: velocidade fixa,
# pausa igual em toda pontuação e número lido de forma estranha. Aqui a
# cena é dividida em frases, cada frase é sintetizada com uma variação
# pequena e determinística de ritmo/altura e as frases são ligadas com
# pausas proporcionais à pontuação. A duração final inclui as pausas,
# então legenda/cena continuam sincronizadas pelo pipeline.
# ----------------------------------------------------------------------

_UNIDADES = ("zero", "um", "dois", "três", "quatro", "cinco", "seis",
             "sete", "oito", "nove", "dez", "onze", "doze", "treze",
             "quatorze", "quinze", "dezesseis", "dezessete", "dezoito",
             "dezenove")
_DEZENAS = ("", "", "vinte", "trinta", "quarenta", "cinquenta",
            "sessenta", "setenta", "oitenta", "noventa")
_CENTENAS = ("", "cento", "duzentos", "trezentos", "quatrocentos",
             "quinhentos", "seiscentos", "setecentos", "oitocentos",
             "novecentos")


def _numero_por_extenso(n: int) -> str:
    """Inteiro em pt-BR por extenso (0 a 999.999.999), para o TTS."""
    n = int(n)
    if n < 0:
        return "menos " + _numero_por_extenso(-n)
    if n < 20:
        return _UNIDADES[n]
    if n < 100:
        dezena, unidade = divmod(n, 10)
        return _DEZENAS[dezena] + (f" e {_UNIDADES[unidade]}" if unidade else "")
    if n == 100:
        return "cem"
    if n < 1000:
        centena, resto = divmod(n, 100)
        return _CENTENAS[centena] + (f" e {_numero_por_extenso(resto)}"
                                     if resto else "")
    if n < 1_000_000:
        milhar, resto = divmod(n, 1000)
        inicio = "mil" if milhar == 1 else f"{_numero_por_extenso(milhar)} mil"
        if not resto:
            return inicio
        ligacao = " e " if resto < 100 or resto % 100 == 0 else " "
        return inicio + ligacao + _numero_por_extenso(resto)
    milhoes, resto = divmod(n, 1_000_000)
    inicio = ("um milhão" if milhoes == 1
              else f"{_numero_por_extenso(milhoes)} milhões")
    return inicio + (f" e {_numero_por_extenso(resto)}" if resto else "")


def _preparar_texto_tts(texto: str, idioma: str = "pt-BR") -> str:
    """Texto como uma pessoa leria: dinheiro/número por extenso em pt-BR."""
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    if not str(idioma).lower().startswith("pt"):
        return texto

    def moeda(m):
        inteiro = int(m.group(1).replace(".", ""))
        centavos = int((m.group(2) or "0").ljust(2, "0")[:2])
        reais = _numero_por_extenso(inteiro)
        unidade = "real" if inteiro == 1 else "reais"
        if centavos:
            return (f"{reais} {unidade} e {_numero_por_extenso(centavos)} "
                    f"{'centavo' if centavos == 1 else 'centavos'}")
        return f"{reais} {unidade}"

    texto = re.sub(r"R\$\s*(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{1,2}))?",
                   moeda, texto)
    texto = re.sub(r"(\d+(?:[.,]\d+)?)\s*%",
                   lambda m: f"{m.group(1)} por cento", texto)

    def numero(m):
        bruto = m.group(0)
        if "," in bruto:
            inteiro, decimal = bruto.split(",", 1)
            return (_numero_por_extenso(int(inteiro.replace(".", "")))
                    + " vírgula "
                    + " ".join(_UNIDADES[int(d)] for d in decimal))
        return _numero_por_extenso(int(bruto.replace(".", "")))

    # Só expande números isolados; anos e códigos longos ficam como estão
    # para o motor decidir, sem transformar identificador em frase.
    texto = re.sub(r"(?<![\w/])\d{1,3}(?:\.\d{3})+(?:,\d+)?(?![\w/])",
                   numero, texto)
    texto = re.sub(r"(?<![\w/])\d{1,6}(?:,\d+)?(?![\w/])", numero, texto)
    return texto


def _dividir_frases(texto: str):
    """Frases da cena preservando a pontuação que manda na pausa."""
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    if not texto:
        return []
    partes = re.findall(r".+?(?:\.\.\.|[.!?;:]+[\"”']?|$)", texto)
    frases = [p.strip() for p in partes if p and p.strip()]
    # Frase curtíssima colada na anterior evita microcortes de prosódia.
    juntas = []
    for frase in frases:
        if juntas and len(frase.split()) <= 2:
            juntas[-1] = f"{juntas[-1]} {frase}"
        else:
            juntas.append(frase)
    return juntas or [texto]


def _pausa_apos_frase(frase: str) -> float:
    frase = frase.rstrip("\"”' ")
    if frase.endswith("..."):
        return 0.52
    if frase.endswith(("!", "?")):
        return 0.42
    if frase.endswith((";", ":")):
        return 0.30
    return 0.34


def _variacao_frase(indice: int, frase: str):
    """(fator de ritmo, fator de altura) pequenos e determinísticos."""
    palavras = len(frase.split())
    fator = 1.0
    if frase.rstrip("\"”' ").endswith("?"):
        fator -= 0.025
    elif frase.rstrip("\"”' ").endswith("!"):
        fator += 0.022
    if palavras >= 18:
        fator -= 0.018
    elif palavras <= 6:
        fator += 0.018
    fator += (-0.012, 0.010, -0.004, 0.014)[indice % 4]
    altura = 1.0 + (-0.004, 0.005, -0.002, 0.003)[indice % 4]
    return fator, altura


def _ritmo_variado(ritmo: str, fator: float) -> str:
    try:
        pct = float(str(ritmo).strip().rstrip("%"))
    except (TypeError, ValueError):
        pct = -5.0
    novo = (1.0 + pct / 100.0) * fator - 1.0
    # O edge-tts só aceita percentual inteiro com sinal (ex.: "-6%");
    # "-6.1%" é rejeitado e derrubava a narração para o Piper robótico.
    return f"{round(novo * 100):+d}%"


def _juntar_frases(arquivos, pausas, alturas, caminho_saida: str) -> bool:
    """Concatena frases com pausas reais e microvariação de altura."""
    if not arquivos:
        return False
    entradas, filtros, rotulos = [], [], []
    for i, (arquivo, pausa, altura) in enumerate(
            zip(arquivos, pausas, alturas)):
        entradas += ["-i", arquivo]
        # Corta o silêncio que o próprio motor coloca no começo/fim de
        # cada frase (medido ~0,2 s de cada lado no Kokoro). Sem isso,
        # ele somava com a pausa inserida e virava ~0,8 s entre frases:
        # lento e fora do ritmo da legenda. Restam 30 ms de respiro de
        # cada lado + a pausa da pontuação.
        corte = ("silenceremove=start_periods=1:start_threshold=-45dB:"
                 "start_silence=0.03,areverse,"
                 "silenceremove=start_periods=1:start_threshold=-45dB:"
                 "start_silence=0.03,areverse")
        cadeia = (f"[{i}:a]aresample=24000,pan=mono|c0=c0,{corte},"
                  f"rubberband=pitch={altura:.4f}")
        if pausa > 0:
            cadeia += f",apad=pad_dur={pausa:.3f}"
        cadeia += f"[a{i}]"
        filtros.append(cadeia)
        rotulos.append(f"[a{i}]")
    filtros.append("".join(rotulos)
                   + f"concat=n={len(arquivos)}:v=0:a=1[a]")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", *entradas,
             "-filter_complex", ";".join(filtros), "-map", "[a]",
             "-c:a", "pcm_s16le", caminho_saida],
            check=True, timeout=300, capture_output=True, text=True)
    except Exception as e:
        print(f"  [narracao] não consegui juntar as frases ({e}); "
              "usando a síntese inteira.")
        return False
    return os.path.exists(caminho_saida) and os.path.getsize(caminho_saida) > 0


def _sintetizar_bruto(texto: str, caminho: str, voz: str = "feminina", ritmo: str = None,
               motor: str = "auto", elevenlabs_api_key: str = None,
               elevenlabs_voice_id: str = None, idioma: str = "pt-BR",
               amostra_voz: str = None, kokoro_voz: str = None,
               kokoro_velocidade: float = 1.0):
    """
    Sintetiza a narração de um texto e salva em `caminho` (mp3 ou wav).
    `ritmo` é o rate do edge-tts (ex.: "-15%" para terror, "+10%" para
    propaganda); se None, usa o ritmo padrão (-5%). O ElevenLabs não usa
    ritmo — a velocidade vem da própria voz.
    `motor`: "auto" (Kokoro local, se instalado → Edge-TTS → Piper), "edge-tts", "piper"
    (offline), "elevenlabs", "clonada" (voz clonada, Qwen3-TTS local)
    ou "kokoro" (vozes grátis locais, sem chave e sem limite).
    Com "elevenlabs" é preciso passar `elevenlabs_api_key` e
    `elevenlabs_voice_id` (ou None, que usa a voz padrão do gênero:
    Rachel/Adam). Se o ElevenLabs falhar ou não houver chave, cai para
    o Edge-TTS e registra o motivo em ULTIMO_ERRO_ELEVENLABS, sem
    quebrar o vídeo. Com "clonada", `amostra_voz` é o caminho do áudio
    de referência (6-30 s + transcrição ao lado); se None, usa a amostra
    padrão do usuário. Se a clonagem falhar ou não houver amostra, cai
    para o Edge-TTS e registra o motivo em ULTIMO_ERRO_CLONAGEM. Com
    "kokoro", usa as vozes locais do Kokoro (precisa do kokoro
    instalado via INSTALAR-VOZES-GRATIS.bat); se não estiver instalado
    ou falhar, cai para o Edge-TTS e registra o motivo em
    ULTIMO_ERRO_KOKORO.
    `idioma`: código do idioma (pt-BR, en, es, fr, de, it). Muda a voz do
    Edge-TTS; o Piper offline só tem voz pt-BR (vira fallback com sotaque
    pt-BR se o Edge-TTS falhar num idioma estrangeiro).
    Retorna (caminho, duracao_seg, motor) onde motor é 'elevenlabs',
    'clonada', 'kokoro', 'edge-tts', 'piper', 'pyttsx3' ou 'silencio'.
    """
    global ULTIMO_ERRO_ELEVENLABS
    ULTIMO_ERRO_ELEVENLABS = ""
    nome_voz = _voz_edge(idioma, voz)
    ritmo = ritmo or RITMO_PADRAO
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)

    caminho_mp3 = caminho if caminho.lower().endswith(".mp3") else caminho + ".mp3"

    # Ordem de tentativa conforme o motor escolhido.
    if motor == "kokoro":
        tentativas = ["kokoro", "edge-tts", "piper", "pyttsx3"]
    elif motor == "clonada":
        tentativas = ["clonada", "edge-tts", "piper", "pyttsx3"]
    elif motor == "elevenlabs":
        tentativas = ["elevenlabs", "edge-tts", "piper", "pyttsx3"]
    elif motor == "piper":
        tentativas = ["piper", "edge-tts", "pyttsx3"]
    elif motor == "auto":
        # Padrão natural: Kokoro local quando instalado; sem ele, o
        # Edge-TTS entra sem alarde e o Piper continua só como reserva
        # offline (é o motor que soa mais robótico).
        tentativas = ["edge-tts", "piper", "pyttsx3"]
        try:
            from . import kokoro_vozes as _mod_kokoro
            if _mod_kokoro.disponivel(idioma)[0]:
                tentativas.insert(0, "kokoro")
        except Exception:
            pass
    else:  # "edge-tts"
        tentativas = ["edge-tts", "piper", "pyttsx3"]

    for tentativa in tentativas:
        if tentativa == "kokoro":
            ok, res = _sintetizar_kokoro(texto, caminho, voz, idioma, ritmo,
                                         voz_nomeada=kokoro_voz,
                                         velocidade=kokoro_velocidade)
            if ok:
                dur = duracao_audio(res)
                if dur > 0:
                    return res, dur, "kokoro"
            print("  [narracao] Vozes grátis locais falharam — usando o "
                  "Edge-TTS grátis.")
        elif tentativa == "clonada":
            ok, res = _sintetizar_clonada(texto, caminho, amostra_voz, idioma)
            if ok:
                dur = duracao_audio(res)
                if dur > 0:
                    return res, dur, "clonada"
            print("  [narracao] Voz clonada falhou — usando o Edge-TTS grátis.")
        elif tentativa == "elevenlabs":
            vid = (elevenlabs_voice_id or
                   VOZ_ELEVENLABS_PADRAO.get(voz, VOZ_ELEVENLABS_PADRAO["feminina"]))
            caminho_el = os.path.splitext(caminho)[0] + "_elevenlabs.mp3"
            ok, _erro = _sintetizar_elevenlabs(texto, caminho_el,
                                               elevenlabs_api_key, vid)
            if ok:
                dur = duracao_audio(caminho_el)
                if dur > 0:
                    return caminho_el, dur, "elevenlabs"
            print("  [narracao] ElevenLabs falhou — usando o Edge-TTS grátis.")
        elif tentativa == "edge-tts":
            if _sintetizar_edge_tts(texto, caminho_mp3, nome_voz, ritmo):
                dur = duracao_audio(caminho_mp3)
                if dur > 0:
                    return caminho_mp3, dur, "edge-tts"
        elif tentativa == "piper":
            caminho_piper = os.path.splitext(caminho)[0] + "_piper.wav"
            if _sintetizar_piper(texto, caminho_piper, voz):
                dur = duracao_audio(caminho_piper)
                if dur > 0:
                    return caminho_piper, dur, "piper"
        elif tentativa == "pyttsx3":
            caminho_wav = os.path.splitext(caminho)[0] + "_offline.wav"
            if _sintetizar_pyttsx3(texto, caminho_wav):
                dur = duracao_audio(caminho_wav)
                if dur > 0:
                    return caminho_wav, dur, "pyttsx3"

    # Último recurso: silêncio com a duração estimada (o vídeo não quebra)
    dur = estimar_duracao(texto)
    caminho_sil = os.path.splitext(caminho)[0] + "_silencio.wav"
    _silencio(caminho_sil, dur)
    print("  [narracao] AVISO: sem TTS disponível — cena ficará em silêncio "
          f"({dur:.0f}s estimados). Verifique a internet ou instale o espeak.")
    return caminho_sil, dur, "silencio"


def sintetizar(texto: str, caminho: str, voz: str = "feminina", ritmo: str = None,
               motor: str = "auto", elevenlabs_api_key: str = None,
               elevenlabs_voice_id: str = None, idioma: str = "pt-BR",
               amostra_voz: str = None, kokoro_voz: str = None,
               kokoro_velocidade: float = 1.0):
    """Narração com entrega natural (frases, pausas e microvariação).

    A assinatura e os fallbacks são os mesmos de `_sintetizar_bruto`.
    ElevenLabs e voz clonada já trazem prosódia própria (e a clonada é
    lenta), então recebem o texto preparado numa síntese só. Nos demais
    motores, cada frase é sintetizada separadamente e ligada com pausa
    proporcional à pontuação; se qualquer etapa falhar, volta para a
    síntese inteira sem quebrar o vídeo.
    """
    texto_preparado = _preparar_texto_tts(texto, idioma)
    frases = _dividir_frases(texto_preparado)
    if motor in ("elevenlabs", "clonada") or len(frases) <= 1:
        return _sintetizar_bruto(
            texto_preparado, caminho, voz, ritmo=ritmo, motor=motor,
            elevenlabs_api_key=elevenlabs_api_key,
            elevenlabs_voice_id=elevenlabs_voice_id, idioma=idioma,
            amostra_voz=amostra_voz, kokoro_voz=kokoro_voz,
            kokoro_velocidade=kokoro_velocidade)

    pasta = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(pasta, exist_ok=True)
    temporaria = tempfile.mkdtemp(prefix="_frases_", dir=pasta)
    arquivos, pausas, alturas = [], [], []
    motor_usado = None
    try:
        for i, frase in enumerate(frases):
            fator, altura = _variacao_frase(i, frase)
            destino = os.path.join(temporaria, f"frase_{i:03d}")
            arquivo, dur, motor_frase = _sintetizar_bruto(
                frase, destino, voz,
                ritmo=_ritmo_variado(ritmo or RITMO_PADRAO, fator),
                # Depois da 1ª frase, força o motor que funcionou para
                # não trocar de voz no meio da cena.
                motor=motor_usado or motor,
                elevenlabs_api_key=elevenlabs_api_key,
                elevenlabs_voice_id=elevenlabs_voice_id, idioma=idioma,
                amostra_voz=amostra_voz, kokoro_voz=kokoro_voz,
                kokoro_velocidade=kokoro_velocidade * fator)
            if dur <= 0 or motor_frase == "silencio":
                raise RuntimeError(f"frase {i + 1} sem narração")
            motor_usado = motor_frase
            arquivos.append(arquivo)
            pausas.append(_pausa_apos_frase(frase)
                          if i < len(frases) - 1 else 0.0)
            alturas.append(altura)
        saida = os.path.splitext(caminho)[0] + "_natural.wav"
        if _juntar_frases(arquivos, pausas, alturas, saida):
            dur = duracao_audio(saida)
            if dur > 0:
                return saida, dur, motor_usado
    except Exception as e:
        print(f"  [narracao] entrega por frases falhou ({e}); "
              "sintetizando a cena inteira.")
    finally:
        shutil.rmtree(temporaria, ignore_errors=True)
    return _sintetizar_bruto(
        texto_preparado, caminho, voz, ritmo=ritmo, motor=motor,
        elevenlabs_api_key=elevenlabs_api_key,
        elevenlabs_voice_id=elevenlabs_voice_id, idioma=idioma,
        amostra_voz=amostra_voz, kokoro_voz=kokoro_voz,
        kokoro_velocidade=kokoro_velocidade)
