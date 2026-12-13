"""
gerador/montagem.py — Monta o vídeo final com ffmpeg.

Etapas:
1. Gera o SRT das legendas (texto do roteiro, quebrado por frase, com o
   tempo distribuído proporcionalmente às palavras de cada cena).
2. Para cada cena, cria um segmento animado de verdade (personagem
   articulado se movendo + fundo com parallax, desenhado quadro a quadro
   em gerador/animacao.py) ou, com a animação desligada/fallback, a
   imagem com efeito Ken Burns (zoom/pan). O áudio da narração fica
   sincronizado com a duração exata da cena nos dois modos.
3. Concatena os segmentos (vídeo + áudio).
4. Mistura a música de fundo bem baixa (amix, sem normalizar para não
   abaixar a narração).
5. Queima as legendas no vídeo (filtro subtitles/libass, texto amarelo
   com contorno preto) quando ligadas.

Saída: mp4 (H.264 + AAC, yuv420p), pronto para YouTube Shorts / Reels /
TikTok (vertical) ou YouTube (horizontal).
"""

import os
import re
import subprocess
import tempfile

FPS = 30
FONTE_LEGENDAS = "/usr/share/fonts/truetype/dejavu"

# Encoder de vídeo por hardware (AMD): detectado em tempo de execução.
# None = ainda não testado; True/False = resultado do teste.
_AMF_DISPONIVEL = None

# Estatísticas da última montagem (cenas animadas x fallback ilustrado).
ULTIMAS_ESTATISTICAS = {"animacao": False, "cenas_animadas": 0,
                        "cenas_fallback": 0, "cenas_3d": 0, "modo": "2d"}


def _encoder_video():
    """Escolhe o encoder: h264_amf (AMD, aceleração por hardware — funciona
    numa RX 580 no Windows) quando o ffmpeg do sistema suporta, senão
    libx264 (software, funciona em qualquer lugar). A detecção é em tempo
    de execução e nunca quebra a geração."""
    global _AMF_DISPONIVEL
    if _AMF_DISPONIVEL is None:
        try:
            out = subprocess.run(
                ["ffmpeg", "-hide_banner", "-encoders"],
                capture_output=True, text=True, timeout=30,
            )
            _AMF_DISPONIVEL = "h264_amf" in out.stdout
        except Exception:
            _AMF_DISPONIVEL = False
        if _AMF_DISPONIVEL:
            print("  [montagem] encoder por hardware detectado: h264_amf (AMD)")
    return "h264_amf" if _AMF_DISPONIVEL else "libx264"


def _args_codec_video(encoder):
    """Argumentos de codec conforme o encoder. O AMF usa quality (QP) em
    vez de crf/preset; o libx264 usa preset superfast + crf 23."""
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced",
                "-qp_i", "23", "-qp_p", "23"]
    return ["-c:v", "libx264", "-preset", "superfast", "-crf", "23"]


def _rodar_com_fallback(montar_cmd, timeout):
    """Roda um comando ffmpeg montado por `montar_cmd(encoder)`. Se o AMF
    falhar, tenta de novo com libx264 e desliga o AMF para o resto da
    geração (sem quebrar o vídeo). O ffmpeg já usa todos os núcleos por
    padrão — nenhum limite de threads é aplicado em lugar nenhum."""
    global _AMF_DISPONIVEL
    encoder = _encoder_video()
    try:
        subprocess.run(montar_cmd(encoder), check=True, timeout=timeout)
    except subprocess.CalledProcessError:
        if encoder == "h264_amf":
            print("  [montagem] h264_amf falhou — tentando de novo com "
                  "libx264 (o resto da geração usa libx264)")
            _AMF_DISPONIVEL = False
            subprocess.run(montar_cmd("libx264"), check=True, timeout=timeout)
        else:
            raise


# ---------------------------------------------------------------------------
# Legendas (SRT)
# ---------------------------------------------------------------------------

def _quebrar_frases(texto: str, palavras_por_frase: int = 5):
    """Quebra o texto em frases curtas de legenda (máx. 2 linhas na tela).

    Respeita a pontuação: cada sentença é quebrada em pedaços de até
    `palavras_por_frase` palavras, sem misturar o fim de uma sentença com
    o começo da próxima (a legenda troca junto com a pausa da narração).
    """
    frases = []
    for sentenca in re.split(r"(?<=[.!?…])\s+", texto.strip()):
        palavras = sentenca.split()
        for i in range(0, len(palavras), palavras_por_frase):
            frases.append(" ".join(palavras[i:i + palavras_por_frase]))
    return [f for f in frases if f]


def _tempo_srt(segundos: float) -> str:
    ms = int(round(segundos * 1000))
    h, resto = divmod(ms, 3_600_000)
    m, resto = divmod(resto, 60_000)
    s, ms = divmod(resto, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def gerar_srt(cenas, duracoes, caminho: str, largura: int = 720,
              altura: int = 1280, gap: float = 0.5) -> str:
    """cenas: lista de dicts com 'texto'; duracoes: segundos de cada cena
    (narração + pausa entre cenas). Escreve o SRT e devolve o caminho.

    Sincronia: as frases de cada cena preenchem EXATAMENTE o tempo da
    narração daquela cena (duração da cena menos a pausa `gap` do fim),
    distribuídas pelo tamanho de cada frase (caracteres + pausa extra
    depois de pontuação). Nada de duração mínima estourando a cena: a
    última frase termina junto com a fala e a cena seguinte começa no
    tempo certo — sem atraso acumulado ao longo do vídeo.
    """
    # Vertical (estreito): frases mais curtas para caber em 2 linhas.
    palavras_por_frase = 5 if largura < altura else 8
    linhas = []
    indice = 1
    tempo = 0.0
    for cena, dur in zip(cenas, duracoes):
        frases = _quebrar_frases(cena["texto"], palavras_por_frase)
        fala = max(0.4, dur - gap)
        pesos = []
        for frase in frases:
            peso = max(4, len(frase))
            if frase.endswith((".", "!", "?", "…")):
                peso += 6  # pausa da narração no fim da sentença
            elif frase.endswith((",", ";", ":")):
                peso += 3
            pesos.append(peso)
        total_peso = max(1, sum(pesos))
        inicio_cena = tempo
        acumulado = 0.0
        for frase, peso in zip(frases, pesos):
            inicio = inicio_cena + fala * acumulado / total_peso
            acumulado += peso
            fim = inicio_cena + fala * acumulado / total_peso
            linhas.append(str(indice))
            linhas.append(f"{_tempo_srt(inicio)} --> {_tempo_srt(fim)}")
            linhas.append(frase)
            linhas.append("")
            indice += 1
        tempo += dur
    with open(caminho, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    return caminho


# Palavras que nunca são a palavra-chave amarela da legenda.
_SEM_DESTAQUE = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da",
    "dos", "das", "em", "no", "na", "nos", "nas", "e", "que", "para",
    "por", "com", "se", "ao", "aos", "à", "às", "ele", "ela", "eu",
    "você", "foi", "era", "são", "está", "mais", "muito", "já", "não",
    "sim", "mas", "como", "quando", "onde", "isso", "esse", "essa",
    "neste", "nesse", "nesta", "nessa", "dele", "dela", "seu", "sua",
}


def _blocos_legenda(texto: str, max_chars: int = 17):
    """Blocos curtos de 2 a 4 palavras (e poucos caracteres, para a
    fonte grande caber sem vazar), respeitando sentenças."""
    texto = re.sub(r"R\$\s+", "R$", texto.strip())
    blocos = []
    for sentenca in re.split(r"(?<=[.!?…])\s+", texto):
        palavras = sentenca.split()
        i = 0
        while i < len(palavras):
            resto = len(palavras) - i
            if resto <= 2:
                tamanho = resto
            else:
                tamanho = 1
                while (tamanho < min(4, resto)
                       and len(" ".join(palavras[i:i + tamanho + 1])) <= max_chars
                       and resto - (tamanho + 1) != 1):
                    tamanho += 1
                if tamanho == 1 and resto > 1:
                    tamanho = 2
            blocos.append(" ".join(palavras[i:i + tamanho]))
            i += tamanho
    return [b for b in blocos if b]


def _palavra_chave(bloco: str) -> int:
    """Índice da palavra-chave do bloco (número/dinheiro ou a mais forte)."""
    palavras = bloco.split()
    melhor, melhor_peso = 0, -1
    for i, palavra in enumerate(palavras):
        limpa = re.sub(r"[^\wÀ-ÿ$%]", "", palavra, flags=re.UNICODE).lower()
        peso = len(limpa)
        if any(c.isdigit() for c in palavra) or "$" in palavra:
            peso += 30
        if limpa in ("nunca", "sempre", "deus", "dinheiro", "rico",
                     "milagre", "gigante", "medo", "fé", "bem", "mal"):
            peso += 12
        if limpa in _SEM_DESTAQUE:
            peso -= 20
        if peso > melhor_peso:
            melhor, melhor_peso = i, peso
    return melhor


def _tempo_ass(segundos: float) -> str:
    cs = int(round(segundos * 100))
    h, resto = divmod(cs, 360000)
    m, resto = divmod(resto, 6000)
    seg, cs = divmod(resto, 100)
    return f"{h}:{m:02d}:{seg:02d}.{cs:02d}"


def gerar_ass(cenas, duracoes, caminho: str, largura: int = 720,
              altura: int = 1280, gap: float = 0.5, estilo=None) -> str:
    """Legenda flat queimada: blocos de 2-4 palavras em CAIXA ALTA,
    grandes, brancas com contorno preto grosso e palavra-chave amarela,
    centralizadas a cerca de 78% da altura — sem cobrir o rosto dos
    personagens e sem vazar das bordas (fonte encolhe se o bloco for
    largo). A sincronia é a mesma do SRT: os blocos preenchem
    exatamente o tempo da narração de cada cena."""
    vertical = largura < altura
    fonte_base = int(round(altura * 0.054 if vertical else altura * 0.078))
    margem_v = int(altura * 0.185 if vertical else altura * 0.155)
    margem_l = int(largura * 0.055)
    contorno = max(4, int(fonte_base * 0.11))
    cor_primaria = "FFFFFF"
    # Gate de perfil aprendido (Gap 2): SÓ estilo perfil:<nome> muda a
    # legenda — posição/tamanho/cor medidos, com limites seguros. Os
    # estilos fixos saem byte a byte iguais ao de antes.
    cfg_leg = (estilo or {}).get("legenda") or {}
    if str((estilo or {}).get("chave") or "").startswith("perfil:") \
            and cfg_leg.get("detectada"):
        if cfg_leg.get("altura_texto_frac"):
            # letra medida ≈ 70% do corpo da fonte
            fonte_medida = altura * float(cfg_leg["altura_texto_frac"]) / 0.7
            fonte_base = int(round(max(altura * 0.030,
                                       min(altura * 0.085, fonte_medida))))
            contorno = max(4, int(fonte_base * 0.11))
        if cfg_leg.get("centro_y_frac") is not None:
            centro = max(0.55, min(0.96, float(cfg_leg["centro_y_frac"])))
            margem_v = int(altura * (1.0 - centro) - fonte_base / 2)
            margem_v = max(int(altura * 0.02), margem_v)
        cor = str(cfg_leg.get("cor") or "").upper()
        if len(cor) == 6 and all(c in "0123456789ABCDEF" for c in cor):
            cor_primaria = cor
    cabecalho = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {largura}",
        f"PlayResY: {altura}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
         "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
         "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
         "Alignment, MarginL, MarginR, MarginV, Encoding"),
        (f"Style: Flat,DejaVu Sans,{fonte_base},&H00{cor_primaria},&H0000FFFF,"
         f"&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,{contorno},0,2,"
         f"{margem_l},{margem_l},{margem_v},1"),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    eventos = []
    tempo = 0.0
    for cena, dur in zip(cenas, duracoes):
        blocos = _blocos_legenda(cena["texto"], 17 if vertical else 26)
        fala = max(0.4, dur - gap)
        pesos = []
        for bloco in blocos:
            peso = max(4, len(bloco))
            if bloco.endswith((".", "!", "?", "…")):
                peso += 6
            elif bloco.endswith((",", ";", ":")):
                peso += 3
            pesos.append(peso)
        total_peso = max(1, sum(pesos))
        acumulado = 0.0
        for bloco, peso in zip(blocos, pesos):
            inicio = tempo + fala * acumulado / total_peso
            acumulado += peso
            fim = tempo + fala * acumulado / total_peso
            palavras = bloco.upper().split()
            chave = _palavra_chave(bloco)
            partes = []
            for i, palavra in enumerate(palavras):
                palavra = palavra.replace("{", "(").replace("}", ")")
                if i == chave:
                    partes.append(r"{\c&H00FFFF&}" + palavra
                                  + r"{\c&H" + cor_primaria + r"&}")
                else:
                    partes.append(palavra)
            texto_ass = " ".join(partes)
            # Encolhe a fonte se o bloco ameaçar vazar das bordas.
            largura_est = len(bloco) * fonte_base * 0.62
            if largura_est > largura * 0.82:
                fonte = max(24, int(fonte_base * largura * 0.89 / largura_est))
                texto_ass = r"{\fs" + str(fonte) + "}" + texto_ass
            eventos.append(
                f"Dialogue: 0,{_tempo_ass(inicio)},{_tempo_ass(fim)},"
                f"Flat,,0,0,0,,{texto_ass}")
        tempo += dur
    with open(caminho, "w", encoding="utf-8") as f:
        f.write("\n".join(cabecalho + eventos) + "\n")
    return caminho


# ---------------------------------------------------------------------------
# Segmentos por cena (Ken Burns)
# ---------------------------------------------------------------------------

def _filtro_ken_burns(efeito: int, largura: int, altura: int, duracao: float) -> str:
    """Filtro de vídeo com zoom/pan animado. Efeito alterna por cena."""
    frames = max(1, int(duracao * FPS))
    taxa_zoom = 0.10 / frames  # zoom total de ~10% ao longo da cena
    grande_w, grande_h = largura * 2, altura * 2
    if efeito % 4 == 0:      # zoom in
        crop = (f"crop=w='iw*(1-{taxa_zoom:.6f}*n)':h='ih*(1-{taxa_zoom:.6f}*n)':"
                "x='(iw-ow)/2':y='(ih-oh)/2'")
    elif efeito % 4 == 1:    # pan para a direita
        crop = (f"crop=w='iw*0.92':h='ih*0.92':"
                f"x='(iw-ow)*n/{frames}':y='(ih-oh)/2'")
    elif efeito % 4 == 2:    # zoom out
        crop = (f"crop=w='iw*(0.90+{taxa_zoom:.6f}*n)':h='ih*(0.90+{taxa_zoom:.6f}*n)':"
                "x='(iw-ow)/2':y='(ih-oh)/2'")
    else:                    # pan para a esquerda
        crop = (f"crop=w='iw*0.92':h='ih*0.92':"
                f"x='(iw-ow)*(1-n/{frames})':y='(ih-oh)/2'")
    return (f"scale={grande_w}:{grande_h},{crop},"
            f"scale={largura}:{altura},fps={FPS},format=yuv420p")


def _criar_segmento(imagem: str, audio: str, duracao: float, efeito: int,
                    largura: int, altura: int, saida: str,
                    audio_inicio: float = 0.0) -> None:
    filtro = _filtro_ken_burns(efeito, largura, altura, duracao)

    def montar_cmd(encoder):
        return (["ffmpeg", "-y", "-v", "error",
                 "-loop", "1", "-t", f"{duracao:.2f}", "-i", imagem,
                 "-ss", f"{audio_inicio:.2f}", "-i", audio,
                 "-filter_complex",
                 f"[0:v]{filtro}[v];[1:a]apad,atrim=0:{duracao:.2f}[a]",
                 "-map", "[v]", "-map", "[a]",
                 "-t", f"{duracao:.2f}"]
                + _args_codec_video(encoder) +
                ["-c:a", "aac", "-b:a", "128k", saida])

    _rodar_com_fallback(montar_cmd, timeout=max(300, int(duracao * 30)))



def _criar_segmento_animado(cena, tipo_video, estilo, audio, duracao,
                            largura, altura, saida, duracao_total,
                            audio_inicio=0.0, animacao_inicio=0.0, seed=0):
    """Renderiza a cena animada quadro a quadro e encoda com o áudio.

    Os quadros nascem numa resolução interna menor (ver
    animacao.parametros_render) e o ffmpeg amplia para a saída. Se o
    h264_amf falhar, renderiza de novo com libx264 — sem quebrar o vídeo.
    """
    from . import animacao as mod_animacao

    larg_int, alt_int, fps = mod_animacao.parametros_render(
        largura, altura, duracao_total)
    cena_animada = mod_animacao.CenaAnimada(
        cena, tipo_video, estilo, larg_int, alt_int, seed=seed)

    def tentar(encoder):
        cmd = (["ffmpeg", "-y", "-v", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{larg_int}x{alt_int}", "-r", str(fps), "-i", "-",
                "-ss", f"{audio_inicio:.2f}", "-i", audio,
                "-filter_complex",
                f"[0:v]scale={largura}:{altura}:flags=lanczos,fps={FPS},"
                f"format=yuv420p[v];[1:a]apad,atrim=0:{duracao:.2f}[a]",
                "-map", "[v]", "-map", "[a]",
                "-t", f"{duracao:.2f}"]
               + _args_codec_video(encoder)
               + ["-c:a", "aac", "-b:a", "128k", saida])
        with tempfile.TemporaryFile() as erros:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=erros)
            try:
                for quadro in cena_animada.quadros(
                        duracao, fps, inicio=animacao_inicio):
                    proc.stdin.write(quadro)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            codigo = proc.wait(timeout=max(1800, int(duracao * 60)))
            if codigo != 0:
                erros.seek(0)
                detalhe = erros.read().decode("utf-8", "replace")[-800:]
                raise subprocess.CalledProcessError(codigo, cmd, output=detalhe)

    global _AMF_DISPONIVEL
    encoder = _encoder_video()
    try:
        tentar(encoder)
    except subprocess.CalledProcessError:
        if encoder == "h264_amf":
            print("  [montagem] h264_amf falhou na cena animada — tentando "
                  "de novo com libx264")
            _AMF_DISPONIVEL = False
            tentar("libx264")
        else:
            raise


def _criar_segmento_3d(cena, tipo_video, estilo, audio, duracao,
                       largura, altura, saida, audio_inicio=0.0, seed=0):
    """Cena 3D livre de verdade (Godot) + camada gráfica por cima.

    O Godot renderiza o ambiente 3D com câmera livre; a camada
    gráfica aprovada (contador em pílula, balões, etiqueta, moedas)
    é desenhada transparente e sobreposta pelo ffmpeg, sem cobrir o
    personagem. Legenda grande sincronizada entra no passe final.
    """
    from . import animacao as mod_animacao
    from . import cena3d as mod_cena3d
    from PIL import Image

    # Temporários na pasta de saída (disco), nunca no temp do sistema:
    # capítulo longo gera centenas de PNGs da camada gráfica + o AVI,
    # e temp pequeno (ex.: tmpfs) enche no meio do render.
    pasta_tmp = os.path.dirname(os.path.abspath(saida))
    os.makedirs(pasta_tmp, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=pasta_tmp) as tmp:
        avi = os.path.join(tmp, "cena3d.avi")
        mod_cena3d.renderizar_cena(cena, tipo_video, duracao, largura,
                                   altura, avi, seed=seed)
        # Camada gráfica transparente a 12 fps (pop/contagem suaves).
        fps_grafico = 12
        cena_grafica = mod_animacao.CenaAnimada(
            cena, tipo_video, estilo, largura, altura, seed=seed)
        total = max(1, int(round(duracao * fps_grafico)))
        for i in range(total):
            t = i / fps_grafico
            img = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
            img = cena_grafica._desenhar_camada_grafica(img, t, duracao)
            img.save(os.path.join(tmp, f"grafico_{i:05d}.png"))
        padrao = os.path.join(tmp, "grafico_%05d.png")

        def montar_cmd(encoder):
            return (["ffmpeg", "-y", "-v", "error",
                     "-i", avi,
                     "-framerate", str(fps_grafico), "-i", padrao,
                     "-ss", f"{audio_inicio:.2f}", "-i", audio,
                     "-filter_complex",
                     f"[0:v]scale={largura}:{altura}:flags=lanczos,"
                     f"fps={FPS}[base];[base][1:v]overlay=0:0:"
                     f"eof_action=repeat,format=yuv420p[v];"
                     f"[2:a]apad,atrim=0:{duracao:.2f}[a]",
                     "-map", "[v]", "-map", "[a]",
                     "-t", f"{duracao:.2f}"]
                    + _args_codec_video(encoder)
                    + ["-c:a", "aac", "-b:a", "128k", saida])

        _rodar_com_fallback(montar_cmd,
                            timeout=max(600, int(duracao * 60)))


# ---------------------------------------------------------------------------
# Montagem final
# ---------------------------------------------------------------------------

def montar_video(cenas, imagens, audios, duracoes, musica_path, srt_path,
                 saida, largura, altura, com_legendas=True, estilo=None,
                 animacao=True, tipo_video="geral", progresso=None,
                 efeitos_path=None, modo_animacao="3d"):
    """
    cenas/imagens/audios/duracoes: listas paralelas por cena.
    musica_path: caminho do WAV da música (ou None).
    srt_path: caminho do SRT (ou None).
    estilo: dict de gerador.estilos (ou None = padrão). Muda legendas,
    filtros de cor, barras/pixel e cortes rápidos.
    animacao: True = personagem/fundo animados de verdade por cena;
    False = cena ilustrada com Ken Burns (como antes). Se uma cena
    animada falhar, ela cai para a ilustrada sem quebrar o vídeo.
    Retorna o caminho do mp4 final. As contagens ficam em
    ULTIMAS_ESTATISTICAS.
    """
    from . import estilos as mod_estilos

    estilo = estilo or {}
    os.makedirs(os.path.dirname(os.path.abspath(saida)), exist_ok=True)
    trabalho = os.path.join(os.path.dirname(os.path.abspath(saida)), "_tmp_montagem")
    os.makedirs(trabalho, exist_ok=True)

    # 1) segmentos por cena (cortes rápidos dividem cada cena em 2)
    from . import animacao as mod_animacao

    cortes_rapidos = bool(estilo.get("cortes_rapidos"))
    duracao_total = sum(duracoes)
    usar_animacao = bool(animacao) and mod_animacao.suportada(
        tipo_video, estilo.get("chave"))
    if animacao and not usar_animacao:
        print(f"  [montagem] tipo '{tipo_video}' sem animação pronta — "
              "usando cenas ilustradas (Ken Burns)")
    # 3D livre é o modo principal; sem Godot cai para o 2D com aviso.
    usar_3d = bool(animacao) and modo_animacao == "3d"
    if usar_3d:
        from . import cena3d as mod_cena3d
        if not mod_cena3d.disponivel():
            print("  [montagem] Godot não instalado — usando o modo 2D. "
                  "Rode o INSTALAR-3D.bat (1 clique, grátis) para ligar "
                  "a animação 3D livre.")
            usar_3d = False
    ULTIMAS_ESTATISTICAS.update({"animacao": usar_animacao or usar_3d,
                                 "cenas_animadas": 0, "cenas_fallback": 0,
                                 "cenas_3d": 0,
                                 "modo": "3d" if usar_3d else "2d"})
    segmentos = []
    for i, (cena, img, aud, dur) in enumerate(
            zip(cenas, imagens, audios, duracoes)):
        if cortes_rapidos and dur >= 6:
            partes = [(dur / 2, 0.0), (dur - dur / 2, dur / 2)]
        else:
            partes = [(dur, 0.0)]
        for j, (d_sub, inicio) in enumerate(partes):
            seg = os.path.join(trabalho, f"seg_{i:03d}_{j}.mp4")
            feito_animado = False
            if usar_3d:
                try:
                    _criar_segmento_3d(
                        cena, tipo_video, estilo, aud, d_sub, largura,
                        altura, seg, audio_inicio=inicio, seed=i)
                    feito_animado = True
                    ULTIMAS_ESTATISTICAS["cenas_3d"] += 1
                    ULTIMAS_ESTATISTICAS["cenas_animadas"] += 1
                except Exception as e:
                    print(f"  [montagem] cena {i + 1} em 3D falhou ({e}) — "
                          "usando o modo 2D nesta cena")
                    ULTIMAS_ESTATISTICAS["cenas_fallback"] += 1
            if not feito_animado and usar_animacao:
                try:
                    _criar_segmento_animado(
                        cena, tipo_video, estilo, aud, d_sub, largura, altura,
                        seg, duracao_total, audio_inicio=inicio,
                        animacao_inicio=inicio, seed=i)
                    feito_animado = True
                    ULTIMAS_ESTATISTICAS["cenas_animadas"] += 1
                except Exception as e:
                    print(f"  [montagem] cena {i + 1} animada falhou ({e}) — "
                          "usando a cena ilustrada nesta cena")
                    ULTIMAS_ESTATISTICAS["cenas_fallback"] += 1
            if not feito_animado:
                _criar_segmento(img, aud, d_sub, 2 * i + j, largura, altura,
                                seg, audio_inicio=inicio)
            segmentos.append(seg)
        if progresso:
            progresso(0.70 + 0.20 * (i + 1) / max(1, len(cenas)),
                      f"Cena {i + 1}/{len(cenas)} "
                      f"{'animada' if usar_animacao else 'montada'}")

    # 2) concatena os segmentos. Todos têm o mesmo codec/resolução/fps,
    # então tenta copiar sem re-encodar (bem mais rápido em vídeo longo);
    # se o copy falhar, volta ao concat com re-encode.
    sem_musica = os.path.join(trabalho, "sem_musica.mp4")
    lista_concat = os.path.join(trabalho, "segmentos.txt")
    with open(lista_concat, "w", encoding="utf-8") as f:
        for seg in segmentos:
            caminho = os.path.abspath(seg).replace("'", "'\\''")
            f.write(f"file '{caminho}'\n")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", lista_concat, "-c", "copy", sem_musica],
            check=True, timeout=max(600, int(duracao_total * 2)))
    except subprocess.CalledProcessError:
        print("  [montagem] concat sem re-encode falhou — re-encodando")
        entradas = []
        for seg in segmentos:
            entradas += ["-i", seg]
        filtro_concat = "".join(
            f"[{i}:v][{i}:a]" for i in range(len(segmentos)))
        filtro_concat += f"concat=n={len(segmentos)}:v=1:a=1[vc][ac]"

        def montar_cmd_concat(encoder):
            return (["ffmpeg", "-y", "-v", "error"] + entradas +
                    ["-filter_complex", filtro_concat,
                     "-map", "[vc]", "-map", "[ac]"]
                    + _args_codec_video(encoder) +
                    ["-c:a", "aac", "-b:a", "128k", sem_musica])

        _rodar_com_fallback(montar_cmd_concat,
                            timeout=max(1800, int(duracao_total * 6)))

    # 3) música + legendas + filtros do estilo (passe final)
    tem_musica = musica_path and os.path.exists(musica_path)
    tem_legenda = com_legendas and srt_path and os.path.exists(srt_path)
    cfg_leg = estilo.get("legenda") or {}
    # Legenda PEQUENA, embaixo, máx. 2 linhas, sem cobrir o personagem e
    # sem vazar do quadro. O PlayResX/PlayResY no force_style é
    # essencial: sem ele o libass interpreta o FontSize numa grade
    # padrão de 384x288 e amplia ~4,4x no vertical — era isso que fazia
    # a legenda cobrir a cena inteira. Com PlayRes = tamanho do vídeo,
    # FontSize/margens são pixels reais (conferido em quadro de teste).
    vertical = largura < altura
    fator_estilo = min(1.12, max(0.8, cfg_leg.get("tamanho", 30) / 30.0))
    tamanho_fonte = int(round((altura * 0.034 if vertical
                               else altura * 0.050) * fator_estilo))
    margem_v = int(altura * 0.033) if vertical else int(altura * 0.042)
    margem_l = int(largura * 0.07)
    contorno = min(3, max(2, int(cfg_leg.get("borda", 2))))

    # Cadeia de filtros de vídeo: legendas -> cor do estilo -> barras/pixel
    etapas_video = ["0:v"]
    if tem_legenda and str(srt_path).lower().endswith(".ass"):
        ass_esc = srt_path.replace("\\", "/").replace(":", r"\:").replace("'", r"'\''")
        etapas_video.append(
            f"subtitles='{ass_esc}':fontsdir='{FONTE_LEGENDAS}'")
    elif tem_legenda:
        srt_esc = srt_path.replace("\\", "/").replace(":", r"\:").replace("'", r"'\''")
        estilo_leg = (
            f"FontName={cfg_leg.get('fonte', 'DejaVu Sans')},"
            f"FontSize={tamanho_fonte},"
            f"PrimaryColour=&H{cfg_leg.get('cor', '00FFFF')}&,"
            f"OutlineColour=&H{cfg_leg.get('contorno', '80000000')}&,"
            f"BorderStyle=1,Outline={contorno},"
            f"Shadow={cfg_leg.get('sombra', 1)},Alignment=2,"
            f"MarginV={margem_v},MarginL={margem_l},MarginR={margem_l},"
            f"WrapStyle=0,PlayResX={largura},PlayResY={altura}")
        etapas_video.append(
            f"subtitles='{srt_esc}':fontsdir='{FONTE_LEGENDAS}':"
            f"force_style='{estilo_leg}'")
    if estilo.get("filtro_video"):
        etapas_video.append(estilo["filtro_video"])
    if estilo.get("barras"):
        etapas_video.append(mod_estilos.filtro_barras(largura, altura))
    if estilo.get("pixelado"):
        etapas_video.append(mod_estilos.filtro_pixelado(largura, altura))

    filtros = []
    # monta a cadeia de vídeo com rótulos intermediários
    rotulo_atual = "0:v"
    for n, etapa in enumerate(etapas_video[1:], 1):
        proximo = f"[v{n}]" if n < len(etapas_video) - 1 else "[v]"
        filtros.append(f"[{rotulo_atual}]{etapa}{proximo}")
        rotulo_atual = f"v{n}"
    mapa_v = "[v]" if len(etapas_video) > 1 else "0:v"

    # Mixagem: voz limpa/realçada na frente, música com ducking
    # (sidechain: abaixa sozinha quando a narração fala), efeitos
    # procedurais baixos e normalização final para rede social
    # (loudnorm -16 LUFS, teto -1,5 dBTP). Técnicas padrão de mixagem
    # aplicadas com filtros abertos do ffmpeg; sem asset externo.
    entradas_finais = ["-i", sem_musica]
    indice = 1
    indice_musica = indice_efeitos = None
    if tem_musica:
        entradas_finais += ["-i", musica_path]
        indice_musica = indice; indice += 1
    tem_efeitos = efeitos_path and os.path.exists(efeitos_path)
    if tem_efeitos:
        entradas_finais += ["-i", efeitos_path]
        indice_efeitos = indice; indice += 1
    cadeia_voz = ("[0:a]aresample=48000,highpass=f=70,"
                  "acompressor=threshold=-18dB:ratio=3:attack=5:release=140")
    if indice_musica is not None:
        filtros.append(cadeia_voz + ",asplit=2[voz][side]")
    else:
        filtros.append(cadeia_voz + "[voz]")
    partes_mix = ["[voz]"]
    if indice_musica is not None:
        filtros.append(f"[{indice_musica}:a]aresample=48000,volume=0.55[mus]")
        filtros.append(
            "[mus][side]sidechaincompress=threshold=0.02:ratio=9:"
            "attack=18:release=320:makeup=1[duck]")
        partes_mix.append("[duck]")
    if indice_efeitos is not None:
        filtros.append(f"[{indice_efeitos}:a]aresample=48000,volume=0.85[fx]")
        partes_mix.append("[fx]")
    if len(partes_mix) > 1:
        filtros.append(
            "".join(partes_mix) +
            f"amix=inputs={len(partes_mix)}:duration=first:"
            "dropout_transition=0:normalize=0[mix]")
        rotulo_mix = "mix"
    else:
        rotulo_mix = "voz"
    # O loudnorm de uma passada acerta o volume integrado, mas a
    # reamostragem/AAC pode recriar pico acima do teto. O limitador
    # final segura o pico real sem mudar ducking nem o alvo de -16 LUFS
    # (medido: -16,9 LUFS e -1,6 dBTP no Contador de prova).
    filtros.append(
        f"[{rotulo_mix}]loudnorm=I=-16:TP=-1.5:LRA=11,"
        "aresample=48000,alimiter=limit=0.75:attack=5:release=50:"
        "level=false[a]")
    mapa_a = "[a]"

    filtro_final = ";".join(filtros) if filtros else None

    def montar_cmd_final(encoder):
        cmd = ["ffmpeg", "-y", "-v", "error"] + entradas_finais
        if filtro_final:
            cmd += ["-filter_complex", filtro_final]
        cmd += ["-map", mapa_v, "-map", mapa_a]
        cmd += _args_codec_video(encoder)
        cmd += ["-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                saida]
        return cmd

    _rodar_com_fallback(montar_cmd_final,
                        timeout=max(1800, int(duracao_total * 6)))

    # limpa os intermediários
    for seg in segmentos:
        try:
            os.remove(seg)
        except OSError:
            pass
    try:
        os.remove(sem_musica)
        os.rmdir(trabalho)
    except OSError:
        pass

    return saida
