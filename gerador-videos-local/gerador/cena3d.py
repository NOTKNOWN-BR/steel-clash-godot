"""Animação 3D livre de verdade (Godot 4.3, MIT).

Personagem 3D real (Quaternius, CC0) andando, virando, parando e
gesticulando dentro de ambiente 3D real, com luz/sombra reais e
câmera livre mudando de ângulo — nada de imitação 2.5D/parallax.
O Godot renderiza cada cena offline (Movie Maker, ritmo perfeito) e
o ffmpeg junta narração, legenda e a camada gráfica (contador,
balões, etiquetas) por cima do 3D.

Se o Godot não estiver instalado, a montagem cai para o modo 2D com
aviso claro para rodar o INSTALAR-3D.bat (1 clique, grátis).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

PASTA_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_CENA3D = os.path.join(PASTA_APP, "cena3d")
FPS_3D = 24


def encontrar_godot():
    """Procura o Godot: variável, pasta do app (instalador), PATH."""
    candidatos = []
    env = os.environ.get("GERADOR_GODOT")
    if env:
        candidatos.append(env)
    for padrao in ("godot/Godot*.exe", "godot/Godot*", "Godot*.exe",
                   "cena3d/Godot*.exe"):
        candidatos.extend(sorted(glob.glob(os.path.join(PASTA_APP, padrao))))
    achado = shutil.which("godot") or shutil.which("Godot")
    if achado:
        candidatos.append(achado)
    # Ambiente de desenvolvimento/teste desta máquina.
    candidatos.extend(sorted(glob.glob(
        os.path.expanduser("~/workspace/godot/Godot*linux*"))))
    for caminho in candidatos:
        if caminho and os.path.isfile(caminho) and os.access(caminho, os.X_OK):
            return caminho
    return None


def disponivel():
    return encontrar_godot() is not None and os.path.isdir(PASTA_CENA3D)


def _sem_acento(texto):
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _tem(texto, *palavras):
    return any(re.search(r"\b" + re.escape(p) + r"\b", texto)
               for p in palavras)


def montar_spec(cena, tipo_video, duracao, seed=0):
    """Traduz a cena do roteiro para ambiente/elenco/ação 3D.

    O ambiente combina com o trecho narrado, como no modo 2D, e a
    escala/elenco se mantêm: navio maior que Jonas com marinheiros,
    Golias gigante, arca enorme.
    """
    texto = _sem_acento(" ".join(str(cena.get(k, "")) for k in
                                 ("texto", "narracao", "visual", "titulo", "chave")))
    tipo = _sem_acento(tipo_video)
    contador = tipo == "contador" or _tem(
        texto, "nesse mundo", "ganha por", "contador", "saldo")
    ambiente, clima, acao = "campo", "dia", "andar"
    elenco = [{"modelo": "Casual_Male", "papel": "heroi"}]
    rotulo = ""
    if contador or tipo in ("comedia", "noticia", "historia"):
        ambiente = "cidade"
        elenco = [{"modelo": "Casual_Male", "papel": "heroi"},
                  {"modelo": "Casual_Female", "papel": "figurante"},
                  {"modelo": "Casual2_Male", "papel": "figurante"}]
        if _tem(texto, "mercado", "loja", "comprar", "fila"):
            rotulo = "MERCADO"
        elif _tem(texto, "escola", "prova", "aula"):
            rotulo = "ESCOLA"
        elif _tem(texto, "festa", "aniversario", "bolo"):
            rotulo = "FESTA"
        if _tem(texto, "festa", "celebrar", "ganhou", "mil", "venceu"):
            acao = "celebrar"
        elif _tem(texto, "correu", "fugiu", "pressa"):
            acao = "correr"
        elif _tem(texto, "surpresa", "descobriu", "achou", "pegou"):
            acao = "reagir"
    if tipo == "historia_real":
        # História real que parece mentira: ambiente segue o capítulo
        # (cidade, campo/floresta, interior, deserto) e o elenco é
        # gente comum de hoje, nunca personagem bíblico.
        visual = _sem_acento(cena.get("visual", ""))
        if _tem(visual, "interior", "quarto", "hospital", "casa"):
            ambiente = "interior"
        elif _tem(visual, "deserto", "areia", "duna"):
            ambiente = "deserto"
        elif _tem(visual, "campo", "floresta", "arvores", "neve",
                  "montanha", "encosta"):
            ambiente = "campo"
        else:
            ambiente = "cidade"
        heroina = _tem(texto, "heroina", "vesna", "comissaria", "ela caiu",
                       "mulher que caiu")
        elenco = [{"modelo": "Casual_Female" if heroina else "Casual_Male",
                   "papel": "heroi"},
                  {"modelo": "Casual2_Female", "papel": "figurante"},
                  {"modelo": "Casual2_Male", "papel": "figurante"}]
        if _tem(texto, "festa", "celebrar"):
            acao = "celebrar"
        elif _tem(texto, "explosao", "queda", "caiu", "medo", "gritos",
                  "surpresa", "descobriu"):
            acao = "reagir"
        elif _tem(texto, "correu", "pressa"):
            acao = "correr"
    elif _tem(texto, "jonas", "navio", "barco", "marinheiro", "marinheiros"):
        if _tem(texto, "peixe", "baleia") and _tem(
                texto, "dentro", "engoliu", "barriga", "profundezas"):
            ambiente, clima = "peixe", "noite"
            elenco = [{"modelo": "Kimono_Male", "papel": "heroi"}]
            acao = "reagir"
        elif _tem(texto, "navio", "barco", "marinheiros", "tempestade"):
            ambiente = "tempestade" if _tem(
                texto, "tempestade", "onda", "ondas", "vento", "afundou") else "navio"
            clima = "tempestade" if ambiente == "tempestade" else "dia"
            elenco = [{"modelo": "Kimono_Male", "papel": "heroi"},
                      {"modelo": "Pirate_Male", "papel": "figurante"},
                      {"modelo": "Pirate_Male", "papel": "figurante"}]
            acao = "reagir" if ambiente == "tempestade" else "andar"
        elif _tem(texto, "ninive", "cidade", "pregou", "arrependeu",
                  "segunda chance", "praia", "vomitar"):
            ambiente, clima = "cidade_antiga", "amanhecer"
            elenco = [{"modelo": "Kimono_Male", "papel": "heroi"},
                      {"modelo": "Kimono_Female", "papel": "figurante"},
                      {"modelo": "Casual2_Female", "papel": "figurante"}]
        else:
            ambiente = "tempestade" if _tem(
                texto, "tempestade", "onda", "ondas", "vento", "afundar") else "navio"
            clima = "tempestade" if ambiente == "tempestade" else "dia"
            elenco = [{"modelo": "Kimono_Male", "papel": "heroi"},
                      {"modelo": "Pirate_Male", "papel": "figurante"},
                      {"modelo": "Pirate_Male", "papel": "figurante"},
                      {"modelo": "Casual2_Male", "papel": "figurante"}]
            acao = "reagir" if ambiente == "tempestade" else "andar"
    elif _tem(texto, "davi", "golias"):
        ambiente, clima = "campo", "dia"
        elenco = [{"modelo": "Casual2_Male", "papel": "heroi", "escala": 0.82},
                  {"modelo": "Knight_Male", "papel": "gigante", "escala": 2.35},
                  {"modelo": "Knight_Male", "papel": "figurante"}]
        acao = "reagir" if _tem(texto, "pedra", "funda", "caiu", "venceu") else "andar"
    elif _tem(texto, "noe", "arca", "diluvio"):
        diluvio = _tem(texto, "diluvio", "chuva", "aguas", "flutuou")
        ambiente = "diluvio" if diluvio else "arca"
        clima = "tempestade" if diluvio else (
            "amanhecer" if _tem(texto, "pomba", "arco-iris", "arcoiris") else "dia")
        elenco = [{"modelo": "Wizard", "papel": "heroi"},
                  {"modelo": "Kimono_Female", "papel": "figurante"},
                  {"modelo": "Cow", "papel": "figurante"}]
    elif _tem(texto, "jaco", "esau", "betel", "escada"):
        ambiente = "deserto"
        clima = "noite" if _tem(texto, "sonho", "escada", "noite", "dormiu") else "dia"
        elenco = [{"modelo": "Kimono_Male", "papel": "heroi"},
                  {"modelo": "Wizard", "papel": "figurante"}]
        acao = "correr" if _tem(texto, "fugiu", "fuga") else "andar"
    elif _tem(texto, "moises", "mar vermelho", "farao", "egito"):
        ambiente, clima = "deserto", "amanhecer"
        elenco = [{"modelo": "Wizard", "papel": "heroi"},
                  {"modelo": "Kimono_Female", "papel": "figurante"},
                  {"modelo": "Kimono_Male", "papel": "figurante"}]
    elif _tem(texto, "daniel", "jose", "babilonia", "prisao", "palacio", "cova"):
        ambiente = "interior" if _tem(
            texto, "prisao", "palacio", "cova", "oracao", "quarto") else "cidade_antiga"
        elenco = [{"modelo": "Kimono_Male", "papel": "heroi"},
                  {"modelo": "Suit_Male", "papel": "figurante"}]
    elif tipo in ("tutorial", "explicacao", "receita", "propaganda", "gameplay"):
        ambiente = "estudio" if tipo != "receita" else "interior"
        elenco = [{"modelo": "Suit_Male" if tipo == "propaganda" else "Casual_Male",
                   "papel": "heroi"},
                  {"modelo": "Casual_Female", "papel": "figurante"}]
        acao = "celebrar" if tipo == "propaganda" else "reagir"
    elif tipo in ("terror",):
        ambiente, clima = "interior", "noite"
        elenco = [{"modelo": "Casual_Male", "papel": "heroi"}]
        acao = "reagir"
    elif _tem(texto, "deserto", "areia", "duna"):
        ambiente = "deserto"
    elif _tem(texto, "cidade", "rua", "predio", "carro"):
        ambiente = "cidade"
        elenco.append({"modelo": "Casual_Female", "papel": "figurante"})
    if _tem(texto, "noite", "escuro", "madrugada") and clima == "dia":
        clima = "noite"
    return {"ambiente": ambiente, "clima": clima, "acao": acao,
            "duracao": round(float(duracao), 3), "seed": int(seed),
            "contador": bool(contador), "rotulo": rotulo, "elenco": elenco}


def _garantir_importacao(godot):
    marca = os.path.join(PASTA_CENA3D, ".godot", "imported")
    if os.path.isdir(marca) and os.listdir(marca):
        return
    subprocess.run([godot, "--headless", "--path", PASTA_CENA3D, "--import"],
                   check=True, timeout=900,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def renderizar_cena(cena, tipo_video, duracao, largura, altura, destino_avi,
                    seed=0):
    """Renderiza uma cena 3D com o Godot e devolve o caminho do AVI."""
    godot = encontrar_godot()
    if not godot:
        raise RuntimeError("Godot não instalado (rode o INSTALAR-3D.bat)")
    _garantir_importacao(godot)
    # Resolução interna menor + upscale no ffmpeg: render rápido na
    # RX 580 sem perder o formato final.
    fps = FPS_3D
    if os.environ.get("GERADOR_3D_RAPIDO"):
        # Modo de teste sem GPU: menor e 15 fps (só para provas).
        fps = 15
        larg_int, alt_int = (360, 640) if altura >= largura else (640, 360)
    elif altura >= largura:
        larg_int, alt_int = 540, 960
    else:
        larg_int, alt_int = 960, 540
    spec = montar_spec(cena, tipo_video, duracao, seed=seed)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                     encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
        caminho_spec = f.name
    quadros = int(round(duracao * fps)) + 2
    cmd = [godot, "--path", PASTA_CENA3D,
           "--resolution", f"{larg_int}x{alt_int}",
           "--write-movie", os.path.abspath(destino_avi),
           "--fixed-fps", str(fps),
           "--quit-after", str(quadros),
           "--", f"--spec={caminho_spec}"]
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        # Sem tela (nuvem/teste): Xvfb + OpenGL por software. No PC do
        # usuário o Godot usa a RX 580 de verdade.
        if shutil.which("xvfb-run"):
            cmd = ["xvfb-run", "-a"] + cmd[:1] + ["--rendering-driver",
                                                   "opengl3"] + cmd[1:]
    try:
        subprocess.run(cmd, check=True, timeout=max(900, int(duracao * 240)),
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    finally:
        try:
            os.unlink(caminho_spec)
        except OSError:
            pass
    if not os.path.isfile(destino_avi) or os.path.getsize(destino_avi) < 10000:
        raise RuntimeError("o Godot não gerou o vídeo da cena 3D")
    return destino_avi
