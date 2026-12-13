"""
gerador/clonagem.py — Clonagem de voz (narração com a voz do usuário).

Motor: Qwen3-TTS-12Hz-0.6B-Base (Apache 2.0, grátis, roda local na CPU,
sem chave de API). Reutiliza o setup já existente e aprovado pelo usuário:
modelo em cache do HuggingFace (``Qwen/Qwen3-TTS-12Hz-0.6B-Base``),
amostra de voz em
``workspace/goals/hist-rias-animadas-3-anima-es-por-dia-no-facebook/hidden_files/vozes/``
e o script original ``~/workspace/.venv-vozes/clonar_ashura_qwen.py``
(``Qwen3TTSModel.from_pretrained(..., device_map="cpu",
dtype=torch.bfloat16)`` + ``generate_voice_clone(text, language="Portuguese",
ref_audio=..., ref_text=...)``).

Por que NÃO XTTS-v2 (Coqui): avaliado e descartado. O Qwen3-TTS já está
baixado, instalado e com a voz do usuário aprovada ("Ficou ótimo"); o
XTTS-v2 exigiria baixar outro pacote (``TTS``) e outro modelo (~2 GB),
também seria lento na CPU, e não traria nenhuma vantagem para este uso.
Se um dia o Qwen falhar, o XTTS-v2 continua sendo o plano B óbvio.

RESTRIÇÃO DE USO — só clone a SUA PRÓPRIA voz ou vozes de pessoas que
deram permissão explícita para isso. Nunca clone a voz de terceiros sem
autorização. Este módulo não verifica identidade; a responsabilidade é
de quem chama.

Como funciona a execução:
- O app roda num venv próprio (``gerador-videos-local/venv``) que NÃO tem
  torch/qwen-tts. Por isso este módulo importa o modelo SOB DEMANDA
  (nunca no topo do arquivo) e, se o interpretador atual não tiver o
  motor, delega para o venv de vozes (``~/workspace/.venv-vozes``, onde o
  Qwen3-TTS já está instalado) via subprocesso, rodando este mesmo arquivo
  como runner (``python clonagem.py --runner trabalho.json resultado.json``).
- Se o motor não estiver disponível em lugar nenhum, as funções retornam
  ``(False, 0, "mensagem clara em pt-BR")`` — nunca levantam exceção e
  nunca quebram a importação do app.

Funções principais:
- disponivel() -> (bool, motivo)
- validar_amostra(caminho) -> (bool, info)
- amostra_padrao() -> str | None
- sintetizar_clonado(texto, caminho, amostra_wav, idioma="pt")
    -> (bool, duracao_seg, info)

Limitação real conhecida: na CPU desta VM o Qwen3-TTS é LENTO
(~vários minutos por frase curta; o teste original registrou ~10 min por
frase). Para vídeos longos, gere a narração com antecedência ou use GPU.
"""

import json
import os
import re
import subprocess
import sys
import threading
import wave

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

MODELO_QWEN = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
# Taxa de amostragem que o Qwen3-TTS usa na saída (e na referência).
TAXA_QWEN = 24000
# Amostra de referência: entre 6 s (pouco material p/ clonar) e 30 s
# (o Qwen aceita no máximo ~30 s de referência útil).
AMOSTRA_MIN_SEG = 6.0
AMOSTRA_MAX_SEG = 30.0
# Tamanho máximo de um trecho enviado de uma vez ao modelo.
TRECHO_MAX_CARACTERES = 250
# Pausa entre frases na narração final.
PAUSA_ENTRE_FRASES_SEG = 0.5

# Pasta com a amostra de voz do usuário (setup existente).
_DIR_VOZES_USUARIO = os.path.expanduser(
    "~/workspace/goals/hist-rias-animadas-3-anima-es-por-dia-no-facebook"
    "/hidden_files/vozes")
_AMOSTRA_REF_WAV = os.path.join(_DIR_VOZES_USUARIO,
                                "amostra-voz-ashura-ref.wav")
_AMOSTRA_MP3 = os.path.join(_DIR_VOZES_USUARIO, "amostra-voz-ashura.mp3")
_REF_TEXT_PADRAO = os.path.join(_DIR_VOZES_USUARIO, "ref_text.txt")

# Venv onde o Qwen3-TTS já está instalado (setup existente, Linux).
_VENV_VOZES_PYTHON = os.path.expanduser("~/workspace/.venv-vozes/bin/python")


def _achar_python_vozes():
    """Python com Qwen3-TTS instalado, se houver. Procura o venv de vozes
    do setup existente (Linux), um venv-vozes dentro do app (Linux e
    Windows) e o venv no perfil do usuário (Windows)."""
    base_app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidatos = [
        _VENV_VOZES_PYTHON,
        os.path.join(base_app, "venv-vozes", "bin", "python"),
        os.path.join(base_app, "venv-vozes", "Scripts", "python.exe"),
        os.path.expanduser("~/.venv-vozes/Scripts/python.exe"),
        os.path.expanduser("~/workspace/.venv-vozes/Scripts/python.exe"),
    ]
    for cand in candidatos:
        if _tem_qwen_no_venv(cand):
            return cand
    return None

_IDIOMAS_QWEN = {
    "pt": "Portuguese",
    "pt-br": "Portuguese",
    "pt_br": "Portuguese",
    "portuguese": "Portuguese",
    "português": "Portuguese",
    "en": "English",
    "english": "English",
}

_MODELO = None          # cache do modelo carregado (in-process)
_MODELO_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Utilidades internas (sem dependências pesadas)
# ---------------------------------------------------------------------------

def _duracao_audio(caminho):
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


def _info_audio(caminho):
    """(duracao, taxa_amostragem, canais, formato) via ffprobe."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_name,sample_rate,channels",
             "-show_entries", "format=format_name,duration",
             "-of", "json", caminho],
            capture_output=True, text=True, timeout=30,
        )
        dados = json.loads(out.stdout)
        stream = (dados.get("streams") or [{}])[0]
        formato = dados.get("format", {})
        return (
            float(formato.get("duration") or 0.0),
            int(stream.get("sample_rate") or 0),
            int(stream.get("channels") or 0),
            str(stream.get("codec_name") or formato.get("format_name") or ""),
        )
    except Exception:
        return 0.0, 0, 0, ""


def _procurar_modelo_em_cache():
    """Caminho do snapshot local do Qwen3-TTS, ou None se não baixado."""
    candidatos = [
        os.path.expanduser("~/.cache/huggingface/hub"),
        os.path.expanduser("~/workspace/.tmp/hf-cache/hub"),
    ]
    for base in candidatos:
        pasta = os.path.join(base, "models--Qwen--Qwen3-TTS-12Hz-0.6B-Base")
        snaps = os.path.join(pasta, "snapshots")
        if not os.path.isdir(snaps):
            continue
        for snap in sorted(os.listdir(snaps)):
            modelo = os.path.join(snaps, snap, "model.safetensors")
            if os.path.exists(modelo) and os.path.getsize(modelo) > 100_000_000:
                return os.path.join(snaps, snap)
    return None


def _tem_qwen_no_venv(venv_python):
    """True se o venv indicado tem qwen_tts + torch instalados (só disco)."""
    if not (venv_python and os.path.exists(venv_python)):
        return False
    raiz = os.path.dirname(os.path.dirname(venv_python))  # venv/
    # Windows: venv/Lib/site-packages. Linux: venv/lib/<versao>/site-packages.
    site_win = os.path.join(raiz, "Lib", "site-packages")
    if (os.path.isdir(os.path.join(site_win, "qwen_tts"))
            and os.path.isdir(os.path.join(site_win, "torch"))):
        return True
    lib = os.path.join(raiz, "lib")
    if not os.path.isdir(lib):
        return False
    for versao in os.listdir(lib):
        site = os.path.join(lib, versao, "site-packages")
        if (os.path.isdir(os.path.join(site, "qwen_tts"))
                and os.path.isdir(os.path.join(site, "torch"))):
            return True
    return False


def _tem_qwen_neste_interpretador():
    """True se qwen_tts + torch são importáveis aqui (sem importar)."""
    try:
        import importlib.util
        return (importlib.util.find_spec("qwen_tts") is not None
                and importlib.util.find_spec("torch") is not None)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Funções públicas
# ---------------------------------------------------------------------------

def disponivel():
    """Diz se a clonagem de voz pode rodar nesta máquina.

    Retorna (bool, motivo): motivo é uma frase em pt-BR explicando o
    estado — qual motor, onde está, ou o que falta instalar.
    Não importa torch nem o modelo: só olha o disco e os pacotes.
    """
    modelo_local = _procurar_modelo_em_cache()
    if _tem_qwen_neste_interpretador():
        onde = "neste interpretador"
    elif _achar_python_vozes():
        onde = "via venv de vozes"
    else:
        return (False,
                "Clonagem indisponível: o Qwen3-TTS não está instalado. "
                "Clique duas vezes em INSTALAR-VOZ-CLONADA.bat na pasta do "
                "app — ele instala tudo sozinho — ou rode no terminal, um "
                "comando de cada vez: venv\\Scripts\\python.exe -m pip "
                "install torch --index-url "
                "https://download.pytorch.org/whl/cpu e depois "
                "venv\\Scripts\\python.exe -m pip install qwen-tts. "
                "(o modelo Qwen/Qwen3-TTS-12Hz-0.6B-Base, ~1,8 GB, baixa "
                "sozinho na primeira síntese).")
    if modelo_local:
        return (True,
                f"Qwen3-TTS pronto {onde}; modelo em cache em {modelo_local}.")
    return (True,
            f"Qwen3-TTS instalado {onde}, mas o modelo "
            f"{MODELO_QWEN} ainda não está em cache — será baixado "
            f"(~1,8 GB) na primeira síntese, com internet.")


def validar_amostra(caminho):
    """Valida uma amostra de voz para clonagem.

    Regras: arquivo precisa existir e ser legível (ffprobe), duração
    entre 6 e 30 segundos, taxa de amostragem conhecida.
    Retorna (bool, info): info é um dict com duracao_seg,
    taxa_amostragem, canais, formato e mensagem (pt-BR).
    """
    info = {"duracao_seg": 0.0, "taxa_amostragem": 0, "canais": 0,
            "formato": "", "mensagem": ""}
    if not caminho or not os.path.exists(caminho):
        info["mensagem"] = f"Amostra não encontrada: {caminho}"
        return False, info
    duracao, taxa, canais, formato = _info_audio(caminho)
    info.update({"duracao_seg": round(duracao, 2), "taxa_amostragem": taxa,
                 "canais": canais, "formato": formato})
    if duracao <= 0 or taxa <= 0:
        info["mensagem"] = (
            f"Não consegui ler o áudio {caminho} "
            f"(formato não reconhecido ou arquivo corrompido).")
        return False, info
    if duracao < AMOSTRA_MIN_SEG:
        info["mensagem"] = (
            f"Amostra muito curta: {duracao:.1f}s. "
            f"Grave pelo menos {AMOSTRA_MIN_SEG:.0f}s de voz limpa, "
            f"sem música de fundo.")
        return False, info
    if duracao > AMOSTRA_MAX_SEG:
        info["mensagem"] = (
            f"Amostra com {duracao:.1f}s — o Qwen usa no máximo "
            f"{AMOSTRA_MAX_SEG:.0f}s de referência; só os primeiros "
            f"{AMOSTRA_MAX_SEG:.0f}s serão usados.")
        # Não é erro fatal: dá para cortar. Avisa e aceita.
        return True, info
    info["mensagem"] = (
        f"Amostra válida: {duracao:.1f}s, {taxa} Hz, "
        f"{canais} canal(is), formato {formato}.")
    return True, info


def amostra_padrao():
    """Caminho da amostra de voz do usuário, se existir; None se não houver.

    Preferência: a referência já preparada (30 s, mono, 24 kHz) e depois
    o mp3 original de 60 s. Também aceita uma cópia dentro do app
    (assets/vozes/amostra-voz-ashura-ref.wav ou .mp3).
    """
    app_vozes = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "vozes")
    for caminho in (
        _AMOSTRA_REF_WAV,
        _AMOSTRA_MP3,
        os.path.join(app_vozes, "amostra-voz-ashura-ref.wav"),
        os.path.join(app_vozes, "amostra-voz-ashura.mp3"),
    ):
        if os.path.exists(caminho) and os.path.getsize(caminho) > 0:
            return caminho
    return None


def _achar_ref_text(amostra_wav):
    """Transcrição do áudio de referência (obrigatória p/ o Qwen).

    Procura: <mesmo-nome>.txt ao lado da amostra, ref_text.txt ao lado
    da amostra, e o ref_text.txt padrão da pasta de vozes do usuário.
    Retorna o texto ou None.
    """
    candidatos = [
        os.path.splitext(amostra_wav)[0] + ".txt",
        os.path.join(os.path.dirname(amostra_wav), "ref_text.txt"),
        _REF_TEXT_PADRAO,
    ]
    for caminho in candidatos:
        try:
            if os.path.exists(caminho):
                texto = open(caminho, encoding="utf-8").read().strip()
                if texto:
                    return texto
        except Exception:
            continue
    return None


def _preparar_referencia(amostra_wav, trabalho_dir):
    """Deixa a referência no formato que o Qwen espera: WAV mono 24 kHz,
    até 30 s. Retorna (caminho_wav, ref_text) ou (None, mensagem_erro)."""
    valido, info = validar_amostra(amostra_wav)
    if not valido:
        return None, info["mensagem"]
    ref_text = _achar_ref_text(amostra_wav)
    if not ref_text:
        return None, (
            "Falta a transcrição da amostra de voz (ref_text.txt): o "
            "Qwen3-TTS precisa do texto exato do que é falado na amostra. "
            "Crie um arquivo ref_text.txt ao lado da amostra com a "
            "transcrição.")
    duracao, taxa, canais, _fmt = _info_audio(amostra_wav)
    _, ext = os.path.splitext(amostra_wav)
    if (ext.lower() == ".wav" and taxa == TAXA_QWEN and canais == 1
            and duracao <= AMOSTRA_MAX_SEG):
        return amostra_wav, ref_text
    # Converte: primeiros 30 s, mono, 24 kHz.
    saida = os.path.join(trabalho_dir, "referencia-24k.wav")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-t", str(int(AMOSTRA_MAX_SEG)),
             "-i", amostra_wav, "-ac", "1", "-ar", str(TAXA_QWEN), saida],
            check=True, timeout=120,
        )
    except Exception as e:
        return None, f"Não consegui converter a amostra p/ WAV 24 kHz: {e}"
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        return None, "A conversão da amostra gerou um arquivo vazio."
    return saida, ref_text


def _dividir_em_trechos(texto):
    """Divide o texto em frases de até TRECHO_MAX_CARACTERES."""
    frases = [f.strip() for f in
              re.split(r"(?<=[.!?…])\s+", texto.replace("\n", " "))
              if f.strip()]
    trechos = []
    for frase in frases:
        while len(frase) > TRECHO_MAX_CARACTERES:
            corte = frase.rfind(", ", 0, TRECHO_MAX_CARACTERES)
            corte = corte if corte > 40 else TRECHO_MAX_CARACTERES
            trechos.append(frase[:corte].strip())
            frase = frase[corte:].strip(" ,")
        if frase:
            trechos.append(frase)
    return trechos


def _salvar_wav(amostras, taxa, caminho):
    """Salva amostras float32 como WAV 16-bit (soundfile ou wave puro)."""
    try:
        import numpy as np
        import soundfile as sf
        sf.write(caminho, np.asarray(amostras, dtype=np.float32), taxa)
        return True
    except Exception:
        pass
    try:
        import numpy as np
        dados = np.asarray(amostras, dtype=np.float32)
        pcm = (np.clip(dados, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    except Exception:
        # Sem numpy: assume lista de floats.
        import struct
        pcm = b"".join(struct.pack("<h", max(-32767, min(32767,
                        int(round(float(x) * 32767))))) for x in amostras)
    try:
        with wave.open(caminho, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(taxa)
            wf.writeframes(pcm)
        return True
    except Exception as e:
        print(f"  [clonagem] não consegui salvar o WAV: {e}")
        return False


def _carregar_modelo():
    """Carrega o Qwen3-TTS na CPU (uma vez por processo). Levanta se falhar."""
    global _MODELO
    with _MODELO_LOCK:
        if _MODELO is not None:
            return _MODELO
        import torch
        torch.set_num_threads(max(1, (os.cpu_count() or 4)))
        from qwen_tts import Qwen3TTSModel
        # Se o modelo já está em cache, não precisa de rede p/ carregar.
        if _procurar_modelo_em_cache():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        _MODELO = Qwen3TTSModel.from_pretrained(
            MODELO_QWEN, device_map="cpu", dtype=torch.bfloat16)
        return _MODELO


def _sintetizar_inprocess(texto, caminho, amostra_wav, idioma):
    """Síntese de verdade, no interpretador atual (precisa de torch)."""
    import numpy as np

    if not texto or not texto.strip():
        return False, 0.0, "Texto vazio: nada para narrar."
    trabalho_dir = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(trabalho_dir, exist_ok=True)
    ref_wav, ref_text = _preparar_referencia(amostra_wav, trabalho_dir)
    if ref_wav is None:
        return False, 0.0, ref_text  # aqui ref_text é a mensagem de erro
    lingua = _IDIOMAS_QWEN.get(str(idioma).strip().lower(), "Portuguese")

    try:
        modelo = _carregar_modelo()
    except Exception as e:
        return False, 0.0, (
            f"Não consegui carregar o Qwen3-TTS: {e}. "
            f"Confira se o modelo {MODELO_QWEN} está em cache e se há "
            f"memória livre (o modelo usa ~2 GB de RAM).")

    trechos = _dividir_em_trechos(texto)
    partes = []
    taxa = TAXA_QWEN
    try:
        for i, trecho in enumerate(trechos):
            print(f"  [clonagem] trecho {i + 1}/{len(trechos)}: "
                  f"{trecho[:60]}...", flush=True)
            wavs, taxa = modelo.generate_voice_clone(
                text=trecho, language=lingua,
                ref_audio=ref_wav, ref_text=ref_text,
            )
            partes.append(np.asarray(wavs[0], dtype=np.float32))
            if i < len(trechos) - 1:
                partes.append(np.zeros(int(taxa * PAUSA_ENTRE_FRASES_SEG),
                                       dtype=np.float32))
    except Exception as e:
        return False, 0.0, f"A síntese falhou no Qwen3-TTS: {e}"
    if not partes:
        return False, 0.0, "Nenhum áudio foi gerado."
    audio = np.concatenate(partes)

    base, ext = os.path.splitext(caminho)
    caminho_wav = caminho if ext.lower() == ".wav" else base + ".wav"
    if not _salvar_wav(audio, taxa, caminho_wav):
        return False, 0.0, "Não consegui salvar o áudio gerado."
    caminho_final = caminho_wav
    if ext.lower() == ".mp3":
        caminho_final = base + ".mp3"
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", caminho_wav,
                 "-codec:a", "libmp3lame", "-q:a", "4", caminho_final],
                check=True, timeout=120,
            )
        except Exception as e:
            return False, 0.0, f"Áudio gerado, mas falhou converter p/ mp3: {e}"
    duracao = _duracao_audio(caminho_final)
    if duracao <= 0:
        return False, 0.0, "O áudio foi salvo, mas ficou com duração zero."
    return True, duracao, (
        f"Qwen3-TTS (voz clonada, {lingua.lower()}); "
        f"{len(trechos)} trecho(s), {duracao:.1f}s.")


def _sintetizar_via_venv(texto, caminho, amostra_wav, idioma, timeout_seg):
    """Roda a síntese no venv de vozes (subprocesso deste mesmo arquivo)."""
    venv_python = _achar_python_vozes()
    if not venv_python:
        return False, 0.0, (
            "Clonagem indisponível: o Qwen3-TTS não está instalado neste "
            "interpretador nem no venv de vozes. Veja a seção 'Voz clonada' "
            "do README para instalar.")
    trabalho = {"texto": texto, "caminho": caminho,
                "amostra_wav": amostra_wav, "idioma": idioma}
    pasta = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(pasta, exist_ok=True)
    job = os.path.join(pasta, ".clonagem-job.json")
    resultado = os.path.join(pasta, ".clonagem-resultado.json")
    try:
        with open(job, "w", encoding="utf-8") as f:
            json.dump(trabalho, f, ensure_ascii=False)
        proc = subprocess.run(
            [venv_python, os.path.abspath(__file__),
             "--runner", job, resultado],
            capture_output=True, text=True, timeout=timeout_seg,
        )
        if proc.stdout:
            print(proc.stdout, end="")
        if proc.stderr:
            print(proc.stderr, end="")
        if not os.path.exists(resultado):
            return False, 0.0, (
                "O venv de vozes não devolveu resultado "
                f"(saída: {proc.returncode}).")
        with open(resultado, encoding="utf-8") as f:
            res = json.load(f)
        return bool(res.get("ok")), float(res.get("duracao") or 0.0), \
            str(res.get("info") or "")
    except subprocess.TimeoutExpired:
        return False, 0.0, (
            f"A clonagem passou de {timeout_seg // 60} min sem terminar "
            f"(Qwen3-TTS na CPU é lento). Tente um texto mais curto.")
    except Exception as e:
        return False, 0.0, f"Falha ao chamar o venv de vozes: {e}"
    finally:
        for arq in (job, resultado):
            try:
                os.remove(arq)
            except Exception:
                pass


def sintetizar_clonado(texto, caminho, amostra_wav, idioma="pt",
                       timeout_seg=3600):
    """Gera narração com a voz clonada da amostra.

    texto: o que será falado (pt-BR por padrão).
    caminho: onde salvar (.wav ou .mp3).
    amostra_wav: áudio de referência da voz (6-30 s; precisa de um
        ref_text.txt com a transcrição ao lado — o da amostra padrão
        já existe).
    idioma: "pt" (padrão) ou "en".
    timeout_seg: tempo máximo da síntese (padrão 60 min; na CPU é lento:
        2 frases curtas levaram mais de 25 min nesta VM).

    Retorna (bool, duracao_seg, info): info descreve o motor usado ou,
    se falhou, o motivo em pt-BR. Nunca levanta exceção.
    """
    try:
        if _tem_qwen_neste_interpretador():
            return _sintetizar_inprocess(texto, caminho, amostra_wav, idioma)
        return _sintetizar_via_venv(texto, caminho, amostra_wav, idioma,
                                    timeout_seg)
    except Exception as e:
        return False, 0.0, f"Falha inesperada na clonagem: {e}"


# ---------------------------------------------------------------------------
# Runner p/ o subprocesso do venv de vozes (não é API pública)
# ---------------------------------------------------------------------------

def _main_runner(argv):
    """Uso interno: python clonagem.py --runner job.json resultado.json"""
    if len(argv) != 4 or argv[1] != "--runner":
        print("Uso: python clonagem.py --runner <job.json> <resultado.json>")
        return 2
    with open(argv[2], encoding="utf-8") as f:
        job = json.load(f)
    ok, duracao, info = _sintetizar_inprocess(
        job["texto"], job["caminho"], job["amostra_wav"], job.get("idioma", "pt"))
    with open(argv[3], "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "duracao": duracao, "info": info}, f,
                  ensure_ascii=False)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main_runner(sys.argv))
