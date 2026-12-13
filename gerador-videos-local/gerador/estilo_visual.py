"""
gerador/estilo_visual.py — Aprender o ESTILO VISUAL de um vídeo de referência.

Gap 2 do Gerador: em vez de só ter estilos fixos (gerador/estilos.py), o
Gerador passa a MEDIR o formato visual de um vídeo de referência e salvar
essa medição como um "perfil de estilo" reutilizável, que pode ser
convertido de volta para o formato de estilo que a montagem entende.

O que este módulo mede (só FORMATO, nunca conteúdo):
- duração, resolução, proporção e fps;
- paleta dominante (5 cores + % aproximada dos pixels amostrados);
- brilho médio, contraste (desvio-padrão da luminância) e saturação
  média (HSV);
- ritmo de corte (nº de cortes, cortes/minuto, duração média/mediana
  de cena) por diferença entre quadros amostrados;
- legenda: estimativa honesta de presença, posição, altura do texto e
  cor predominante do texto, com confiança declarada — ou "não
  detectado" quando o sinal não é claro;
- movimento: variação média entre quadros dentro da cena (mistura
  personagem + câmera + legenda; NÃO separa movimento de câmera).

Regras do projeto respeitadas aqui:
- só ferramentas grátis/open-source (ffmpeg/ffprobe, PIL, numpy, yt-dlp);
- mede formato/estilo sem copiar conteúdo, marca, texto ou asset de
  ninguém — nenhum quadro, frase ou imagem da referência é guardado;
- número que não dá para medir é declarado como não medido, nunca
  inventado (ver campos "confianca", "nao_aplica" e "limites");
- nada é publicado por este módulo; baixar_referencia baixa só para
  análise local, em qualidade baixa (<= 480p).

Método de amostragem (medir_estilo):
O vídeo é decodificado pelo ffmpeg a `fps_amostra` quadros/segundo
(padrão 4 fps) e reduzido para `largura_amostra` px de largura (padrão
180, mantendo a proporção). Todas as medidas de cor/ritmo/legenda vêm
desses quadros amostrados — por isso percentuais são aproximados e o
instante de um corte tem resolução de 1/fps_amostra segundos (0,25 s
no padrão). A duração/resolução/fps "oficiais" vêm do ffprobe.

Limiar de corte (justificado):
Um corte é marcado quando, entre dois quadros amostrados vizinhos,
  (a) a diferença absoluta média por canal (MAD) é >= 25 (em 0-255,
      ou seja, a imagem muda em média ~10% em todos os canais), E
  (b) a distância de histograma RGB (4x4x4 faixas, 1 - interseção)
      é >= 0,15 (a distribuição de cores muda de verdade).
Na referência nossa (video-final-v2.mp4, animação com personagens se
mexendo e legenda trocando), a MAD dentro da cena fica tipicamente
abaixo de ~20 e os cortes claros passam de 30; o limiar 25 separa os
dois regimes. A condição (b) evita contar pan/zoom rápido de câmera
(MAD alta, mas histograma parecido) como corte. Candidatos a menos de
0,5 s um do outro são fundidos num corte só (transição que dura mais
de um quadro amostrado). Limites declarados: dissolve/fade escapa,
corte entre cenas muito parecidas pode escapar e explosão/flash pode
contar como corte — o ritmo é uma ESTIMATIVA de formato, não uma
contagem editorial exata.

Método da legenda (estimativa, declarado):
Texto queimado tem muitas transições horizontais fortes (traço claro
contra fundo escuro ou vice-versa) concentradas numa faixa horizontal
que persiste o vídeo inteiro. Para cada linha da imagem, mede-se a
densidade média de bordas horizontais fortes (|Δluminância| > 60
entre pixels vizinhos) ao longo dos quadros amostrados; a faixa com o
pico dessa densidade é a candidata a legenda. Só conta como detectada
se o pico suavizado for >= 0,08 (8% dos pares de pixels da linha são
borda forte, em média) — cor sólida e cena comum ficam bem abaixo
disso. Posição = onde fica o centro da faixa (superior/central/
inferior); altura do texto = altura mediana das linhas de texto
dentro da faixa; cor do texto = mediana dos pixels claros da faixa
(assume texto claro, o caso comum; sem pixel claro suficiente, a cor
vem como None). Título/logo no topo também gera faixa candidata: ela
é listada em "faixas_candidatas", mas a legenda escolhida é a faixa
inferior quando existe (é onde a legenda mora no formato vertical).
Isto NÃO é OCR: nenhum texto é lido, e cena muito detalhada na parte
de baixo pode gerar falso positivo — por isso o campo "confianca".

Este módulo não tem efeito colateral ao importar: só define funções e
constantes. numpy/PIL são importados dentro das funções que usam, com
erro claro em português se faltarem.
"""

import datetime
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import unicodedata

# ---------------------------------------------------------------------------
# Constantes (limiares declarados — ver docstring do módulo)
# ---------------------------------------------------------------------------

FPS_AMOSTRA_PADRAO = 4          # quadros/segundo amostrados p/ medir
LARGURA_AMOSTRA_PADRAO = 180    # largura (px) dos quadros amostrados
LIMIAR_MAD_CORTE = 25.0         # diferença média por canal (0-255)
LIMIAR_HIST_CORTE = 0.15        # distância de histograma RGB (0-1)
REFRATARIO_CORTE_SEG = 0.5      # candidatos mais perto que isso fundem
LIMIAR_BORDA_LEGENDA = 60       # |Δluminância| p/ contar como borda forte
LIMIAR_PICO_LEGENDA = 0.08      # densidade de borda mínima p/ detectar
CORTES_RAPIDOS_POR_MIN = 12.0   # ritmo >= isso vira cortes_rapidos=True

# Pasta dos perfis salvos: ao lado do app (pasta acima do pacote
# gerador/), igual ao cache-cacada do ideias.py — funciona no Windows
# e no Linux sem depender de pasta do sistema.
_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_PERFIS = os.path.join(_RAIZ, "perfis-estilo")

VERSAO_FORMATO_PERFIL = 1


# ---------------------------------------------------------------------------
# Utilidades internas
# ---------------------------------------------------------------------------

def _slug(nome: str) -> str:
    """Nome de perfil -> nome de arquivo seguro (sem acento/espaço)."""
    texto = unicodedata.normalize("NFKD", (nome or "").strip().lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9]+", "-", texto).strip("-")
    return texto or "perfil-sem-nome"


def _clamp(valor, minimo, maximo):
    return max(minimo, min(maximo, valor))


def _hex_rgb(cor) -> str:
    """(r, g, b) 0-255 -> '#RRGGBB'."""
    r, g, b = (int(round(_clamp(c, 0, 255))) for c in cor)
    return f"#{r:02X}{g:02X}{b:02X}"


def _rgb_de_hex(texto: str):
    texto = (texto or "").lstrip("#")
    if len(texto) != 6:
        return None
    try:
        return tuple(int(texto[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _importar_numpy_pil():
    """Importa numpy e PIL com erro claro em português se faltarem."""
    try:
        import numpy
        from PIL import Image
    except ImportError as e:
        raise RuntimeError(
            "Para medir estilo visual faltam numpy/Pillow. Instale com: "
            "pip install numpy Pillow"
        ) from e
    return numpy, Image


def _rodar(comando, timeout=120):
    """Roda um comando e devolve o CompletedProcess (bytes)."""
    try:
        return subprocess.run(comando, capture_output=True, timeout=timeout)
    except FileNotFoundError as e:
        raise RuntimeError(
            f"Programa não encontrado: {comando[0]}. "
            "Instale o ffmpeg (que traz ffmpeg e ffprobe) e tente de novo."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            f"O comando {comando[0]} demorou demais e foi cancelado."
        ) from e


def _metadados(caminho: str) -> dict:
    """Duração/resolução/fps oficiais via ffprobe."""
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    proc = _rodar([
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate,duration",
        "-show_entries", "format=duration",
        "-of", "json", caminho,
    ], timeout=60)
    if proc.returncode != 0:
        detalhe = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        motivo = detalhe[-1] if detalhe else "erro desconhecido"
        raise RuntimeError(
            f"Não consegui ler o vídeo com o ffprobe: {motivo}")
    try:
        dados = json.loads(proc.stdout.decode("utf-8", "replace"))
        stream = (dados.get("streams") or [{}])[0]
    except (ValueError, IndexError) as e:
        raise RuntimeError("O ffprobe devolveu dados ilegíveis.") from e
    if not stream.get("width") or not stream.get("height"):
        raise RuntimeError(
            "Este arquivo não tem faixa de vídeo legível (só áudio?).")

    def _fracao(texto):
        try:
            num, den = str(texto).split("/")
            return float(num) / float(den) if float(den) else None
        except (ValueError, AttributeError):
            return None

    fps = _fracao(stream.get("avg_frame_rate")) or _fracao(
        stream.get("r_frame_rate"))
    duracao = None
    for fonte in (stream.get("duration"),
                  (dados.get("format") or {}).get("duration")):
        try:
            if fonte is not None:
                duracao = float(fonte)
                break
        except (TypeError, ValueError):
            continue
    return {
        "largura": int(stream["width"]),
        "altura": int(stream["height"]),
        "fps": round(fps, 3) if fps else None,
        "duracao_seg": round(duracao, 3) if duracao else None,
    }


def _amostrar_quadros(caminho, largura_original, altura_original,
                      fps_amostra, largura_amostra):
    """Decodifica quadros amostrados (rgb24) via ffmpeg.

    Devolve (array numpy uint8 [n, h, w, 3], largura, altura) dos
    quadros amostrados. A altura amostral mantém a proporção e é par
    (exigência de vários codecs/filtros).
    """
    np, _Image = _importar_numpy_pil()
    largura = max(16, int(largura_amostra))
    altura = int(round(largura * altura_original / largura_original))
    altura = max(16, altura + (altura % 2))
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    filtro = f"fps={fps_amostra},scale={largura}:{altura}"
    proc = _rodar([
        ffmpeg, "-v", "error", "-i", caminho,
        "-vf", filtro, "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], timeout=900)
    if proc.returncode != 0:
        detalhe = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        motivo = detalhe[-1] if detalhe else "erro desconhecido"
        raise RuntimeError(f"O ffmpeg não conseguiu ler o vídeo: {motivo}")
    tamanho_quadro = largura * altura * 3
    n = len(proc.stdout) // tamanho_quadro
    if n == 0:
        raise RuntimeError(
            "Nenhum quadro foi amostrado deste vídeo "
            "(arquivo vazio ou formato não suportado?).")
    quadros = np.frombuffer(
        proc.stdout[:n * tamanho_quadro], dtype=np.uint8
    ).reshape(n, altura, largura, 3).copy()
    return quadros, largura, altura


# ---------------------------------------------------------------------------
# Medições sobre os quadros amostrados
# ---------------------------------------------------------------------------

def _paleta_dominante(quadros, n_cores=5):
    """Paleta dominante via quantização (PIL, median-cut).

    Amostra pixels de TODOS os quadros amostrados (passo fixo), então
    o percentual de cada cor reflete quanto tempo ela ocupa na tela,
    não só um quadro. Quantiza para 8 cores e funde centros muito
    parecidos (distância euclidiana < 24) antes de ficar com as
    `n_cores` maiores. Percentual é aproximado (amostragem).
    """
    np, Image = _importar_numpy_pil()
    pixels = quadros.reshape(-1, 3)
    passo = max(1, len(pixels) // 600_000)
    amostra = pixels[::passo]
    # Recorta para um quadrado exato: sem pixel de enchimento, que
    # viraria uma cor falsa (preto) na paleta.
    lado = int(math.sqrt(len(amostra)))
    amostra = amostra[:lado * lado]
    img = Image.fromarray(amostra.reshape(lado, lado, 3), "RGB")
    quantizada = img.quantize(colors=8, method=Image.MEDIANCUT)
    paleta = quantizada.getpalette() or []
    contagens = quantizada.getcolors() or []
    total = sum(c for c, _ in contagens) or 1
    cores = []
    for contagem, indice in contagens:
        rgb = tuple(paleta[indice * 3:indice * 3 + 3])
        if len(rgb) == 3 and contagem > 0:
            cores.append([rgb, contagem / total * 100.0])
    # Funde cores quase iguais (a quantização às vezes parte uma cor
    # sólida em dois centros vizinhos por causa do ruído de compressão).
    fundidas = []
    for rgb, pct in sorted(cores, key=lambda c: -c[1]):
        for existente in fundidas:
            dist = math.sqrt(sum((a - b) ** 2
                                 for a, b in zip(rgb, existente[0])))
            if dist < 24:
                peso = existente[1] + pct
                existente[0] = tuple(
                    (existente[0][i] * existente[1] + rgb[i] * pct) / peso
                    for i in range(3))
                existente[1] = peso
                break
        else:
            fundidas.append([tuple(float(c) for c in rgb), pct])
    fundidas.sort(key=lambda c: -c[1])
    return [{"cor": _hex_rgb(rgb), "percentual": round(pct, 1)}
            for rgb, pct in fundidas[:n_cores]]


def _cor_e_luz(quadros):
    """Brilho médio, contraste e saturação média dos quadros.

    Brilho = média da luminância (Rec. 709) em 0-255. Contraste =
    desvio-padrão da luminância (0 = imagem chapada). Saturação =
    média do S do HSV em 0-1 (0 = cinza, 1 = cor pura).
    """
    np, _Image = _importar_numpy_pil()
    f = quadros.astype(np.float32)
    luminancia = f @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    maximo = f.max(axis=3)
    minimo = f.min(axis=3)
    saturacao = np.where(maximo > 0,
                         (maximo - minimo) / np.maximum(maximo, 1.0), 0.0)
    return {
        "brilho_medio": round(float(luminancia.mean()), 1),
        "contraste_desvio_luminancia": round(float(luminancia.std()), 1),
        "saturacao_media_hsv": round(float(saturacao.mean()), 3),
    }


def _diferencas_entre_quadros(quadros):
    """MAD e distância de histograma entre quadros vizinhos.

    Devolve (mad, dist_hist): arrays de tamanho n-1. MAD em 0-255
    (diferença absoluta média por canal); dist_hist em 0-1 sobre
    histograma RGB de 4x4x4 faixas normalizado.
    """
    np, _Image = _importar_numpy_pil()
    f = quadros.astype(np.float32)
    mad = np.abs(np.diff(f, axis=0)).mean(axis=(1, 2, 3))
    faixas = (quadros // 64).astype(np.int32)
    indice = faixas[..., 0] * 16 + faixas[..., 1] * 4 + faixas[..., 2]
    histogramas = np.stack([
        np.bincount(indice[i].ravel(), minlength=64)
        for i in range(len(quadros))
    ]).astype(np.float32)
    histogramas /= np.maximum(histogramas.sum(axis=1, keepdims=True), 1)
    dist_hist = 1.0 - np.minimum(
        histogramas[:-1], histogramas[1:]).sum(axis=1)
    return mad, dist_hist


def _ritmo_de_corte(mad, dist_hist, fps_amostra, duracao_seg):
    """Cortes a partir das diferenças entre quadros (ver limiares).

    Candidatos (MAD e histograma acima do limiar) a menos de
    REFRATARIO_CORTE_SEG um do outro fundem num corte só, no instante
    do candidato mais forte. O instante do corte é o começo do quadro
    amostrado novo: resolução de 1/fps_amostra segundos.
    """
    candidatos = [i for i in range(len(mad))
                  if mad[i] >= LIMIAR_MAD_CORTE
                  and dist_hist[i] >= LIMIAR_HIST_CORTE]
    # Funde candidatos próximos (transição longa / flash duplo).
    grupos = []
    for i in candidatos:
        if grupos and (i - grupos[-1][-1]) / fps_amostra <= REFRATARIO_CORTE_SEG:
            grupos[-1].append(i)
        else:
            grupos.append([i])
    tempos = []
    for grupo in grupos:
        mais_forte = max(grupo, key=lambda i: mad[i])
        tempos.append(round((mais_forte + 1) / fps_amostra, 3))
    tempos = [t for t in tempos if 0 < t < duracao_seg]
    fronteiras = [0.0] + tempos + [float(duracao_seg)]
    duracoes_cena = [round(b - a, 3)
                     for a, b in zip(fronteiras, fronteiras[1:])]
    minutos = duracao_seg / 60.0 if duracao_seg else 0
    return {
        "cortes": len(tempos),
        "cenas": len(duracoes_cena),
        "cortes_por_minuto": round(len(tempos) / minutos, 2) if minutos else None,
        "duracao_media_cena_seg": (
            round(statistics.mean(duracoes_cena), 2) if duracoes_cena else None),
        "duracao_mediana_cena_seg": (
            round(statistics.median(duracoes_cena), 2) if duracoes_cena else None),
        "tempos_cortes_seg": tempos,
        "limiar_mad": LIMIAR_MAD_CORTE,
        "limiar_histograma": LIMIAR_HIST_CORTE,
        "metodo": ("diferença entre quadros amostrados: corte quando a "
                   "diferença média por canal (MAD) e a distância de "
                   "histograma RGB passam dos limiares; candidatos a "
                   "menos de 0,5 s fundem num corte só"),
    }, set(tempos)


def _movimento(mad, fps_amostra, tempos_cortes):
    """Variação média dentro da cena (proxy de movimento).

    Mediana da MAD entre quadros vizinhos EXCLUINDO os pares que são
    corte. Mistura movimento de personagem, de câmera e troca de
    legenda — não separa câmera, e o campo diz isso.
    """
    dentro = [float(mad[i]) for i in range(len(mad))
              if round((i + 1) / fps_amostra, 3) not in tempos_cortes]
    if not dentro:
        return {"variacao_mediana_entre_quadros": None,
                "nivel": "não medido",
                "camera": "não medido (quadros insuficientes)"}
    variacao = statistics.median(dentro)
    if variacao < 1.0:
        nivel = "parado"
    elif variacao < 4.0:
        nivel = "leve"
    elif variacao < 8.0:
        nivel = "moderado"
    else:
        nivel = "alto"
    return {
        "variacao_mediana_entre_quadros": round(variacao, 2),
        "nivel": nivel,
        "camera": ("não separável: a variação mistura personagem, "
                   "câmera e troca de legenda"),
        "metodo": ("mediana da diferença média por canal (MAD, 0-255) "
                   "entre quadros amostrados vizinhos dentro da cena, "
                   f"a {fps_amostra} fps"),
    }


def _faixas_de_texto(perfil_bordas, altura_amostra):
    """Faixas horizontais candidatas a texto a partir do perfil de
    densidade de bordas por linha (já suavizado).

    Uma faixa nasce num pico local >= LIMIAR_PICO_LEGENDA e se expande
    enquanto a densidade ficar acima de 35% do pico; faixas separadas
    por menos de 2% da altura fundem (linhas da mesma legenda).
    Devolve lista de dicts com inicio/fim (frações da altura) e pico.
    """
    # Pico primeiro: acha o pico mais forte restante e expande só
    # enquanto a densidade ficar acima de 35% DELE. Expandir a partir
    # de um limiar baixo engoliria a cena detalhada vizinha (pernas de
    # personagem acima da caixa da legenda, por exemplo) e sujaria a
    # altura/cor do texto medidas depois.
    restante = [float(v) for v in perfil_bordas]
    faixas = []
    while restante:
        pico_idx = max(range(len(restante)), key=lambda i: restante[i])
        pico = restante[pico_idx]
        if pico < LIMIAR_PICO_LEGENDA:
            break
        limiar_faixa = max(0.35 * pico, LIMIAR_PICO_LEGENDA * 0.6)
        inicio = fim = pico_idx
        while inicio > 0 and restante[inicio - 1] >= limiar_faixa:
            inicio -= 1
        while (fim + 1 < len(restante)
               and restante[fim + 1] >= limiar_faixa):
            fim += 1
        faixas.append({"inicio_idx": inicio, "fim_idx": fim,
                       "pico": float(pico)})
        for i in range(inicio, fim + 1):
            restante[i] = -1.0  # já virou faixa; procura o próximo pico
    faixas.sort(key=lambda fx: fx["inicio_idx"])
    # Funde faixas vizinhas (linhas da mesma legenda / título) — só
    # se tiverem força parecida: a borda da caixa da legenda e a cena
    # logo acima geram faixa fraca vizinha, que não pode ser fundida
    # com o texto (sujaria altura/cor medidas).
    fundidas = []
    for faixa in faixas:
        # Procura para trás a última faixa de força parecida e perto
        # o bastante (o espaço entre linhas pode gerar uma faixa
        # fraca no meio, que não deve bloquear a fusão das linhas).
        alvo = None
        for candidata in reversed(fundidas):
            if (faixa["inicio_idx"] - candidata["fim_idx"]
                    <= max(2, int(0.02 * altura_amostra))
                    and (faixa["fim_idx"] - candidata["inicio_idx"])
                    <= 0.20 * altura_amostra
                    and min(faixa["pico"], candidata["pico"])
                    >= 0.45 * max(faixa["pico"], candidata["pico"])):
                alvo = candidata
                break
        if alvo is None:
            fundidas.append(dict(faixa))
        else:
            alvo["fim_idx"] = faixa["fim_idx"]
            alvo["pico"] = max(alvo["pico"], faixa["pico"])
            # Faixas fracas que ficaram dentro da faixa fundida
            # (o respiro entre as linhas) saem da lista.
            fundidas = [fx for fx in fundidas
                        if fx is alvo
                        or not (alvo["inicio_idx"] <= fx["inicio_idx"]
                                and fx["fim_idx"] <= alvo["fim_idx"])]
    for faixa in fundidas:
        faixa["inicio_frac"] = round(faixa["inicio_idx"] / altura_amostra, 3)
        faixa["fim_frac"] = round((faixa["fim_idx"] + 1) / altura_amostra, 3)
        faixa["centro_frac"] = round(
            (faixa["inicio_frac"] + faixa["fim_frac"]) / 2, 3)
        faixa["pico"] = round(faixa["pico"], 3)
    return fundidas


def _legenda(quadros, altura_original):
    """Estimativa de legenda queimada (método na docstring do módulo).

    Devolve dict com detectada (bool), posicao, centro/altura em
    fração da altura, altura estimada do texto, cor predominante do
    texto (hex RGB ou None), confianca (0-1, heurística declarada) e
    faixas_candidatas. Sem sinal claro: detectada=False e o resto
    None — nunca um número inventado.
    """
    np, _Image = _importar_numpy_pil()
    n, altura, largura, _ = quadros.shape
    f = quadros.astype(np.float32)
    luminancia = f @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    # Densidade de bordas horizontais fortes por linha, por quadro.
    bordas = (np.abs(np.diff(luminancia, axis=2))
              > LIMIAR_BORDA_LEGENDA).mean(axis=2)  # [n, altura]
    perfil = bordas.mean(axis=0)
    # Suaviza com janela de ~1,5% da altura (mínimo 3 linhas).
    janela = max(3, int(round(0.015 * altura)) | 1)
    suavizado = np.convolve(perfil, np.ones(janela) / janela, mode="same")

    faixas = _faixas_de_texto(suavizado, altura)
    candidatas = [{
        "inicio_frac": fx["inicio_frac"],
        "fim_frac": fx["fim_frac"],
        "centro_frac": fx["centro_frac"],
        "pico_bordas": fx["pico"],
    } for fx in faixas]
    metodo = ("densidade de bordas horizontais fortes por linha, "
              "média dos quadros amostrados; faixa persistente com "
              f"pico >= {LIMIAR_PICO_LEGENDA} é candidata a texto "
              "(sem OCR, nenhum texto é lido)")
    if not faixas:
        return {
            "detectada": False,
            "posicao": None,
            "centro_y_frac": None,
            "altura_faixa_frac": None,
            "altura_texto_frac": None,
            "altura_texto_px": None,
            "cor_texto": None,
            "confianca": 0.0,
            "faixas_candidatas": candidatas,
            "metodo": metodo,
            "observacao": ("não detectado: nenhuma faixa horizontal com "
                           "bordas fortes e persistentes (pode não ter "
                           "legenda queimada, ou ela é discreta demais "
                           "para este método)"),
        }

    # A legenda mora embaixo no formato vertical: prefere a faixa
    # inferior (centro >= 0,55) mais forte; sem ela, a mais forte
    # de todas (pode ser título/legenda no topo — a posição diz).
    inferiores = [fx for fx in faixas if fx["centro_frac"] >= 0.55]
    escolhida = max(inferiores or faixas, key=lambda fx: fx["pico"])
    ini, fim = escolhida["inicio_idx"], escolhida["fim_idx"]
    centro = escolhida["centro_frac"]
    posicao = ("superior" if centro < 0.35
               else "central" if centro < 0.65 else "inferior")

    # Persistência: em quantos quadros a faixa tem bordas de texto.
    densidade_faixa = bordas[:, ini:fim + 1].mean(axis=1)
    persistencia = float((densidade_faixa > 0.03).mean())

    # Altura do texto: POR QUADRO, linhas dentro da faixa onde há
    # pixel claro em quantidade de texto (>= 2% da largura central),
    # agrupadas em corridas (cada corrida ≈ uma linha de texto); a
    # mediana das corridas aproxima a altura da letra. Por quadro,
    # não na média: legenda que alterna 1 e 2 linhas preencheria o
    # respiro entre linhas na média e inflaria a altura. Só a faixa
    # central horizontal (10%-90%): as laterais fora da caixa da
    # legenda são cena clara e sujariam altura e cor.
    claro = luminancia > 180
    x_ini, x_fim = int(0.10 * largura), int(0.90 * largura)
    fracao_clara = claro[:, ini:fim + 1, x_ini:x_fim].mean(axis=2)
    corridas = []
    for linha_quadro in fracao_clara:
        corrida = 0
        for fracao in linha_quadro:
            if fracao >= 0.02:
                corrida += 1
            elif corrida:
                corridas.append(corrida)
                corrida = 0
        if corrida:
            corridas.append(corrida)
    altura_texto_frac = None
    if corridas:
        altura_texto_frac = round(
            statistics.median(corridas) / altura, 4)

    # Cor do texto: mediana dos pixels claros da faixa (assume texto
    # claro). Sem pixel claro suficiente, None — não inventa.
    pixels_faixa = quadros[:, ini:fim + 1, x_ini:x_fim].reshape(-1, 3)
    mascara_clara = claro[:, ini:fim + 1, x_ini:x_fim].reshape(-1)
    cor_texto = None
    if mascara_clara.mean() >= 0.01:
        mediana = np.median(pixels_faixa[mascara_clara], axis=0)
        cor_texto = _hex_rgb(mediana)

    # Confiança heurística declarada: força do pico (60%) +
    # persistência da faixa ao longo do vídeo (40%).
    # Teto 0,95: é heurística por bordas, nunca certeza absoluta.
    confianca = round(_clamp(
        min(1.0, escolhida["pico"] / 0.35) * 0.6 + persistencia * 0.4,
        0.0, 0.95), 2)
    return {
        "detectada": True,
        "posicao": posicao,
        "centro_y_frac": centro,
        "altura_faixa_frac": round(
            escolhida["fim_frac"] - escolhida["inicio_frac"], 3),
        "altura_texto_frac": altura_texto_frac,
        "altura_texto_px": (
            round(altura_texto_frac * altura_original)
            if altura_texto_frac else None),
        "cor_texto": cor_texto,
        "confianca": confianca,
        "persistencia_frac_quadros": round(persistencia, 2),
        "faixas_candidatas": candidatas,
        "metodo": metodo,
        "observacao": ("estimativa por bordas, sem OCR: título/logo "
                       "também gera faixa candidata (ver "
                       "faixas_candidatas); cena muito detalhada pode "
                       "gerar falso positivo; a cor do texto pode vir "
                       "dessaturada porque os quadros são reduzidos "
                       "antes de medir"),
    }


# ---------------------------------------------------------------------------
# Medição completa
# ---------------------------------------------------------------------------

def medir_estilo(caminho_video: str, fps_amostra: int = FPS_AMOSTRA_PADRAO,
                 largura_amostra: int = LARGURA_AMOSTRA_PADRAO) -> dict:
    """Mede o estilo visual de um vídeo local e devolve um dict.

    Campos: arquivo, duracao_seg, largura, altura, proporcao (decimal),
    proporcao_rotulo (ex.: "9:16"), orientacao, fps, paleta (5 cores
    hex + percentual aproximado), cor (brilho/contraste/saturação),
    ritmo (cortes e durações de cena), legenda (estimativa com
    confiança), movimento (proxy declarado), amostragem (como foi
    medido) e limites (o que esta medição não garante).

    Levanta RuntimeError com mensagem em português se o arquivo não
    existir, não tiver vídeo legível ou faltar ffmpeg/numpy/Pillow.
    """
    if not caminho_video or not os.path.isfile(caminho_video):
        raise RuntimeError(
            f"Vídeo não encontrado: {caminho_video!r}. "
            "Confira o caminho e tente de novo.")
    meta = _metadados(caminho_video)
    quadros, largura_am, altura_am = _amostrar_quadros(
        caminho_video, meta["largura"], meta["altura"],
        fps_amostra, largura_amostra)
    duracao = meta["duracao_seg"] or round(len(quadros) / fps_amostra, 3)

    mad, dist_hist = _diferencas_entre_quadros(quadros)
    ritmo, tempos_cortes = _ritmo_de_corte(
        mad, dist_hist, fps_amostra, duracao)

    divisor = math.gcd(meta["largura"], meta["altura"])
    rotulo = f"{meta['largura'] // divisor}:{meta['altura'] // divisor}"
    if meta["largura"] < meta["altura"]:
        orientacao = "vertical"
    elif meta["largura"] > meta["altura"]:
        orientacao = "horizontal"
    else:
        orientacao = "quadrado"

    return {
        "arquivo": os.path.basename(caminho_video),
        "duracao_seg": duracao,
        "largura": meta["largura"],
        "altura": meta["altura"],
        "proporcao": round(meta["largura"] / meta["altura"], 4),
        "proporcao_rotulo": rotulo,
        "orientacao": orientacao,
        "fps": meta["fps"],
        "paleta": _paleta_dominante(quadros),
        "cor": _cor_e_luz(quadros),
        "ritmo": ritmo,
        "legenda": _legenda(quadros, meta["altura"]),
        "movimento": _movimento(mad, fps_amostra, tempos_cortes),
        "amostragem": {
            "fps_amostra": fps_amostra,
            "largura_amostra_px": largura_am,
            "altura_amostra_px": altura_am,
            "quadros_amostrados": int(len(quadros)),
            "resolucao_tempo_corte_seg": round(1.0 / fps_amostra, 3),
        },
        "limites": [
            "percentuais da paleta e médias de cor vêm de quadros "
            "amostrados e reduzidos: são aproximados",
            "ritmo de corte é estimativa por diferença de quadros: "
            "dissolve/fade escapa, corte entre cenas parecidas pode "
            "escapar, flash/explosão pode contar como corte",
            "legenda é estimativa por bordas, sem OCR: posição/altura/"
            "cor são aproximadas e título/logo também gera faixa",
            "movimento não separa câmera de personagem/legenda",
            "fonte da legenda, ritmo da narração e conteúdo não são "
            "medidos (só formato visual)",
        ],
    }


# ---------------------------------------------------------------------------
# Perfis salvos (JSON em perfis-estilo/)
# ---------------------------------------------------------------------------

def _pasta(pasta=None):
    return pasta or PASTA_PERFIS


def salvar_perfil(nome: str, medicao: dict, fonte: str, pasta=None) -> str:
    """Salva uma medição como perfil de estilo reutilizável.

    Grava JSON em perfis-estilo/<slug>.json (ao lado do app) com nome,
    fonte (de onde veio a referência: caminho, URL etc.), data de
    criação e a medição completa. Devolve o caminho do arquivo.
    Sobrescreve um perfil de mesmo nome (a data nova fica registrada).
    """
    if not (nome or "").strip():
        raise RuntimeError("Dê um nome ao perfil de estilo para salvar.")
    destino_pasta = _pasta(pasta)
    os.makedirs(destino_pasta, exist_ok=True)
    registro = {
        "nome": nome.strip(),
        "slug": _slug(nome),
        "fonte": fonte or "",
        "criado_em": datetime.datetime.now().astimezone().isoformat(
            timespec="seconds"),
        "versao_formato": VERSAO_FORMATO_PERFIL,
        "medicao": medicao,
    }
    caminho = os.path.join(destino_pasta, f"{registro['slug']}.json")
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(registro, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return caminho


def carregar_perfil(nome: str, pasta=None):
    """Carrega um perfil pelo nome ou slug. None se não existir."""
    caminho = os.path.join(_pasta(pasta), f"{_slug(nome)}.json")
    if not os.path.isfile(caminho):
        return None
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def carregar_perfis(pasta=None) -> list:
    """Todos os perfis salvos, ordenados pelo nome.

    Arquivo JSON ilegível na pasta é ignorado (não quebra a listagem).
    Pasta inexistente devolve lista vazia.
    """
    destino_pasta = _pasta(pasta)
    if not os.path.isdir(destino_pasta):
        return []
    perfis = []
    for arquivo in sorted(os.listdir(destino_pasta)):
        if not arquivo.endswith(".json"):
            continue
        try:
            with open(os.path.join(destino_pasta, arquivo),
                      encoding="utf-8") as f:
                registro = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(registro, dict) and "medicao" in registro:
            perfis.append(registro)
    perfis.sort(key=lambda r: (r.get("nome") or "").lower())
    return perfis


# ---------------------------------------------------------------------------
# Perfil -> estilo do Gerador (mesmo formato de gerador/estilos.py)
# ---------------------------------------------------------------------------

def _paleta_mais_proxima(paleta_medida):
    """Chave da paleta existente (gerador/imagens.py) mais próxima da
    paleta medida, ou (None, distância) se nenhuma for parecida.

    Distância = para cada cor medida (ponderada pelo percentual), a
    distância euclidiana RGB até a cor mais próxima da paleta
    candidata, somada com peso. As paletas existentes são gradientes
    de cena (céu/chão/montanha), então a correspondência é só de
    "clima de cor" — acima de 90 de distância média, declara None em
    vez de forçar uma paleta errada.
    """
    try:
        try:
            from . import imagens as mod_imagens
        except ImportError:  # importado fora do pacote
            import imagens as mod_imagens  # type: ignore
        paletas = mod_imagens.PALETAS
    except Exception:
        return None, None
    medidas = []
    for item in paleta_medida or []:
        rgb = _rgb_de_hex(item.get("cor", ""))
        if rgb:
            medidas.append((rgb, float(item.get("percentual") or 0)))
    if not medidas:
        return None, None
    peso_total = sum(p for _, p in medidas) or 1.0
    melhor_chave, melhor_dist = None, None
    for chave, cores in paletas.items():
        dist = 0.0
        for rgb, peso in medidas:
            dist += peso * min(
                math.sqrt(sum((a - b) ** 2 for a, b in zip(rgb, cor)))
                for cor in cores)
        dist /= peso_total
        if melhor_dist is None or dist < melhor_dist:
            melhor_chave, melhor_dist = chave, dist
    if melhor_dist is not None and melhor_dist > 90:
        return None, round(melhor_dist, 1)
    return melhor_chave, (round(melhor_dist, 1)
                          if melhor_dist is not None else None)


def perfil_para_estilo(perfil: dict) -> dict:
    """Converte um perfil salvo (ou uma medição solta) para o formato
    de estilo de gerador/estilos.py.

    Devolve dict com nome, descricao, legenda{fonte,tamanho,cor,
    contorno,borda,sombra}, filtro_video (eq=brightness/saturation/
    contrast derivados dos números medidos, com limites seguros),
    cortes_rapidos, paleta (chave existente mais próxima, ou None) e
    ritmo_narracao "+0%" — MAIS o campo "nao_aplica", listando o que
    foi medido mas o Gerador hoje não aplica (posição exata da
    legenda, fonte real, movimento de câmera etc.), para ninguém
    achar que o perfil foi aplicado inteiro.

    Derivações (heurísticas declaradas, base neutra assumida):
    - brightness = (brilho_medio - 128) / 255 * 0,5, limitado a
      [-0,10, +0,10] (faixa que os estilos fixos usam);
    - saturation = saturacao_media_hsv / 0,35 (0,35 ≈ saturação média
      de um vídeo comum sem filtro), limitado a [0,70, 1,60];
    - contrast = contraste_desvio / 50 (50 ≈ desvio de luminância de
      um vídeo comum), limitado a [0,90, 1,25];
    - cortes_rapidos = True se cortes/minuto >= 12;
    - legenda.tamanho a partir da altura do texto medida (letra ≈ 70%
      do corpo da fonte; no caminho SRT da montagem, tamanho 30 ≈
      fonte de 3,4% da altura), limitado a [22, 44]; sem legenda
      detectada, tamanho/cor padrão dos estilos (30 / branco);
    - legenda.cor na ordem BBGGRR que a montagem/ASS usa (ex.: amarelo
      é "00FFFF"), convertida da cor RGB medida.
    """
    if not isinstance(perfil, dict):
        raise RuntimeError("Perfil inválido: esperava um dict de perfil "
                           "ou de medição.")
    medicao = perfil.get("medicao") if isinstance(
        perfil.get("medicao"), dict) else perfil
    nome_perfil = perfil.get("nome") or medicao.get("arquivo") or "referência"
    cor = medicao.get("cor") or {}
    ritmo = medicao.get("ritmo") or {}
    legenda = medicao.get("legenda") or {}

    brilho = cor.get("brilho_medio")
    brightness = (_clamp((brilho - 128.0) / 255.0 * 0.5, -0.10, 0.10)
                  if brilho is not None else 0.0)
    saturacao = cor.get("saturacao_media_hsv")
    saturation = (_clamp(saturacao / 0.35, 0.70, 1.60)
                  if saturacao is not None else 1.0)
    contraste = cor.get("contraste_desvio_luminancia")
    contrast = (_clamp(contraste / 50.0, 0.90, 1.25)
                if contraste is not None else 1.0)
    filtro_video = (f"eq=brightness={brightness:.3f}"
                    f":saturation={saturation:.2f}"
                    f":contrast={contrast:.2f}")

    cortes_min = ritmo.get("cortes_por_minuto")
    cortes_rapidos = bool(cortes_min is not None
                          and cortes_min >= CORTES_RAPIDOS_POR_MIN)

    # Legenda: tamanho/cor medidos quando houver; senão padrão honesto.
    tamanho = 30
    if legenda.get("altura_texto_frac"):
        tamanho = int(round(_clamp(
            30.0 * (legenda["altura_texto_frac"] / 0.7) / 0.034, 22, 44)))
    cor_legenda = "FFFFFF"
    rgb_texto = _rgb_de_hex(legenda.get("cor_texto") or "")
    if rgb_texto:
        r, g, b = rgb_texto
        cor_legenda = f"{b:02X}{g:02X}{r:02X}"  # BBGGRR (ordem do ASS)

    paleta_chave, paleta_dist = _paleta_mais_proxima(medicao.get("paleta"))

    nao_aplica = [
        "fonte real da legenda (não é medida; fica DejaVu Sans) e "
        "formato dos blocos (caixa alta, palavra-chave amarela são "
        "do Gerador; posição/tamanho/cor medidos são aplicados "
        "aproximados, só em estilo de perfil)",
        "caixa/fundo atrás da legenda (medido como faixa, sem "
        "campo no estilo)",
        "movimento de câmera (a medição mistura câmera, personagem "
        "e legenda; a montagem não tem esse controle por estilo)",
        "proporção e fps da referência (formato é escolha da "
        "interface, não do estilo — só aparece no resumo)",
        "ritmo exato de cortes e duração de cada cena (o estilo só "
        "tem o liga/desliga cortes_rapidos)",
        "ritmo da narração (áudio não é medido; o perfil omite o "
        "campo e vale o ritmo do tipo do vídeo)",
    ]
    if paleta_chave is None:
        nao_aplica.append(
            "paleta de cores exata: nenhuma paleta existente ficou "
            f"perto o bastante da medida (distância média "
            f"{paleta_dist}); paleta veio None em vez de forçar uma "
            "errada — as cores medidas ficam no perfil salvo")
    else:
        nao_aplica.append(
            f"paleta de cores exata: aplicada só a paleta existente "
            f"mais próxima ('{paleta_chave}', distância média de cor "
            f"{paleta_dist}); os hex medidos ficam no perfil salvo")

    descricao_partes = []
    if medicao.get("proporcao_rotulo"):
        descricao_partes.append(
            f"{medicao['proporcao_rotulo']} {medicao.get('orientacao', '')}".strip())
    if cortes_min is not None:
        descricao_partes.append(f"{cortes_min} cortes/min")
    if brilho is not None:
        descricao_partes.append(f"brilho {brilho}")
    if legenda.get("detectada"):
        descricao_partes.append(
            f"legenda {legenda.get('posicao')} "
            f"(confiança {legenda.get('confianca')})")
    descricao = ("Estilo medido de referência"
                 + (": " + ", ".join(descricao_partes) if descricao_partes else "")
                 + ". Ver campo nao_aplica.")

    return {
        "chave": f"perfil:{_slug(nome_perfil)}",
        "nome": f"Aprendido: {nome_perfil}",
        "descricao": descricao,
        "legenda": {
            "fonte": "DejaVu Sans",
            "tamanho": tamanho,
            "cor": cor_legenda,
            "contorno": "FF000000",
            "borda": 3 if legenda.get("detectada") else 2,
            "sombra": 1,
            # Medidos, aplicados só no gate de perfil da montagem:
            "centro_y_frac": legenda.get("centro_y_frac"),
            "altura_texto_frac": legenda.get("altura_texto_frac"),
            "detectada": bool(legenda.get("detectada")),
        },
        "filtro_video": filtro_video,
        "cortes_rapidos": cortes_rapidos,
        "paleta": paleta_chave,
        # Sem "ritmo_narracao" de propósito: ritmo de corte medido
        # não é velocidade de fala; omitir preserva o ritmo do tipo.
        "medido": {
            "paleta": medicao.get("paleta"),
            "cor": cor,
            "ritmo": {k: ritmo.get(k) for k in (
                "cortes", "cortes_por_minuto",
                "duracao_media_cena_seg", "duracao_mediana_cena_seg")},
            "proporcao_rotulo": medicao.get("proporcao_rotulo"),
            "orientacao": medicao.get("orientacao"),
            "paleta_aplicada": paleta_chave,
            "paleta_distancia": paleta_dist,
        },
        "nao_aplica": nao_aplica,
    }


# ---------------------------------------------------------------------------
# Baixar referência para análise (yt-dlp, baixa qualidade)
# ---------------------------------------------------------------------------

def _comando_ytdlp_e_proxy():
    """Comando do yt-dlp + argumentos de proxy, reaproveitando o padrão
    já provado em gerador/ideias.py (PATH, venv ao lado do Python ou
    `python -m yt_dlp`; --no-check-certificate só quando o ambiente
    indica CA customizado de proxy MITM via SSL_CERT_FILE)."""
    try:
        try:
            from . import ideias as mod_ideias
        except ImportError:  # importado fora do pacote
            import ideias as mod_ideias  # type: ignore
        return mod_ideias._comando_ytdlp(), mod_ideias._args_proxy()
    except Exception:
        caminho = shutil.which("yt-dlp")
        if caminho:
            comando = [caminho]
        else:
            venv_bin = os.path.join(os.path.dirname(sys.executable), "yt-dlp")
            if os.path.exists(venv_bin):
                comando = [venv_bin]
            else:
                try:
                    import yt_dlp  # noqa: F401
                    comando = [sys.executable, "-m", "yt_dlp"]
                except ImportError:
                    comando = None
        ca_bundle = (os.environ.get("SSL_CERT_FILE")
                     or os.environ.get("CURL_CA_BUNDLE"))
        proxy = (["--no-check-certificate"]
                 if ca_bundle and os.path.exists(ca_bundle) else [])
        return comando, proxy


def baixar_referencia(url: str, destino: str) -> str:
    """Baixa um vídeo de referência SÓ para análise de estilo.

    Usa o yt-dlp em qualidade baixa (<= 480p, de preferência MP4),
    sem playlist. `destino` é o caminho do arquivo desejado (ex.:
    "referencias/video.mp4"); a pasta é criada se não existir.
    Devolve o caminho do arquivo baixado. O arquivo é só para medir
    formato com medir_estilo() — nada daqui é publicado nem copiado
    para dentro de um vídeo gerado.

    Levanta RuntimeError com mensagem clara em português se a URL
    estiver vazia, o yt-dlp não estiver instalado ou o download
    falhar (vídeo privado/removido, sem internet etc.).
    """
    if not (url or "").strip():
        raise RuntimeError("Informe a URL do vídeo de referência.")
    if not (destino or "").strip():
        raise RuntimeError("Informe o caminho de destino do download.")
    comando, args_proxy = _comando_ytdlp_e_proxy()
    if not comando:
        raise RuntimeError(
            "yt-dlp não encontrado. Instale com: pip install yt-dlp")
    pasta = os.path.dirname(os.path.abspath(destino))
    os.makedirs(pasta, exist_ok=True)
    # Saída sem extensão fixa: o yt-dlp escolhe o contêiner; depois a
    # gente localiza o arquivo real pelo nome-base.
    base, _ext = os.path.splitext(os.path.abspath(destino))
    cmd = comando + [
        url.strip(),
        "--no-playlist",
        "--no-warnings",
        "-f", ("bestvideo[height<=480][ext=mp4]/best[height<=480][ext=mp4]"
               "/bestvideo[height<=480]/best[height<=480]/best"),
        "--merge-output-format", "mp4",
        "-o", base + ".%(ext)s",
    ] + args_proxy
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=900)
    except FileNotFoundError as e:
        raise RuntimeError(
            "yt-dlp não encontrado. Instale com: pip install yt-dlp") from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            "O download da referência demorou demais e foi cancelado. "
            "Tente de novo ou use um vídeo mais curto.") from e
    if proc.returncode != 0:
        detalhe = (proc.stderr or "").strip().splitlines()
        motivo = detalhe[-1] if detalhe else "erro desconhecido"
        raise RuntimeError(
            f"Não consegui baixar a referência para análise: {motivo}")
    for extensao in (".mp4", ".mkv", ".webm", ".mov"):
        candidato = base + extensao
        if os.path.isfile(candidato):
            return candidato
    # Qualquer arquivo com o mesmo nome-base serve para medir.
    for arquivo in sorted(os.listdir(pasta)):
        if os.path.splitext(arquivo)[0] == os.path.basename(base):
            return os.path.join(pasta, arquivo)
    raise RuntimeError(
        "O yt-dlp terminou sem erro, mas o arquivo baixado não foi "
        f"encontrado em {pasta}.")


# ---------------------------------------------------------------------------
# Porta de entrada da tela/CLI: aprender, listar, resolver perfil
# ---------------------------------------------------------------------------

def resumo_perfil(perfil: dict) -> str:
    """Resumo legível (pt-BR) do que foi medido e do que será aplicado."""
    medicao = perfil.get("medicao") or {}
    estilo = perfil_para_estilo(perfil)
    cor = medicao.get("cor") or {}
    ritmo = medicao.get("ritmo") or {}
    legenda = medicao.get("legenda") or {}
    paleta = medicao.get("paleta") or []
    cores = ", ".join(f"{p['cor']} ({p['percentual']:.0f}%)"
                      for p in paleta[:3]) or "—"
    linhas = [
        f"Perfil aprendido: {perfil.get('nome')} "
        f"(use --estilo perfil:{perfil.get('slug')})",
        f"Referência: {medicao.get('largura')}x{medicao.get('altura')} "
        f"({medicao.get('proporcao_rotulo')} {medicao.get('orientacao')}), "
        f"{medicao.get('duracao_seg')}s — proporção é só informação, "
        "quem escolhe o formato continua sendo você.",
        f"Paleta dominante: {cores}",
        f"Cor: brilho {cor.get('brilho_medio')}, contraste "
        f"{cor.get('contraste_desvio_luminancia')}, saturação "
        f"{cor.get('saturacao_media_hsv')} → grade aplicada: "
        f"{estilo['filtro_video']}",
        f"Ritmo: {ritmo.get('cortes')} cortes, "
        f"{ritmo.get('cortes_por_minuto')} cortes/min, cena média "
        f"{ritmo.get('duracao_media_cena_seg')}s → cortes rápidos: "
        f"{'sim' if estilo['cortes_rapidos'] else 'não'}",
        f"Paleta aplicada: {estilo['paleta'] or 'nenhuma próxima o bastante'} "
        "(a existente mais próxima; hex exato não entra)",
    ]
    if legenda.get("detectada"):
        linhas.append(
            f"Legenda: {legenda.get('posicao')}, centro em "
            f"{legenda.get('centro_y_frac')} da altura, texto ~"
            f"{legenda.get('altura_texto_px')}px, cor "
            f"{legenda.get('cor_texto')} (confiança "
            f"{legenda.get('confianca')}) → posição/tamanho/cor "
            "aplicados aproximados")
    else:
        linhas.append("Legenda: não detectada na referência — fica a "
                      "legenda padrão do Gerador.")
    linhas.append("Não aplica: " + "; ".join(estilo["nao_aplica"]))
    return "\n".join(linhas)


def aprender_de_arquivo(caminho: str, nome: str):
    """Mede um arquivo local e salva o perfil. (perfil, erro_ou_None)."""
    if not (nome or "").strip():
        return None, "Dê um nome ao perfil (ex.: Canal X)."
    if not caminho or not os.path.isfile(caminho):
        return None, f"Arquivo de referência não encontrado: {caminho}"
    try:
        medicao = medir_estilo(caminho)
        salvar_perfil(nome, medicao, fonte=os.path.basename(caminho))
    except Exception as e:
        return None, f"Não consegui aprender o estilo: {e}"
    return carregar_perfil(nome), None


def aprender_de_url(url: str, nome: str):
    """Baixa a referência (≤480p) só pra medir, apaga e salva o perfil.

    Só o perfil fica no PC — nenhum quadro/texto/áudio da referência
    é guardado. (perfil, erro_ou_None).
    """
    import shutil
    import tempfile
    if not (nome or "").strip():
        return None, "Dê um nome ao perfil (ex.: Canal X)."
    if not (url or "").strip().lower().startswith(("http://", "https://")):
        return None, "Isso não parece uma URL (começa com http:// ou https://)."
    pasta_temp = tempfile.mkdtemp(prefix="gerador-referencia-")
    try:
        arquivo = baixar_referencia(url.strip(),
                                    os.path.join(pasta_temp, "referencia"))
        medicao = medir_estilo(arquivo)
        salvar_perfil(nome, medicao, fonte=url.strip())
    except Exception as e:
        return None, f"Não consegui aprender o estilo da URL: {e}"
    finally:
        shutil.rmtree(pasta_temp, ignore_errors=True)
    return carregar_perfil(nome), None


def listar_perfis() -> list:
    """Perfis salvos (dicts completos), ordenados pelo nome."""
    return carregar_perfis()


def obter_perfil(slug: str):
    """Estilo resolvido de um perfil, ou None se não existe/corrompido.

    Nunca levanta: quem chama (tela/CLI) falha antes de gerar, com
    mensagem clara, em vez de quebrar no meio do render.
    """
    try:
        perfil = carregar_perfil(slug)
        if not perfil or not isinstance(perfil.get("medicao"), dict):
            return None
        estilo = perfil_para_estilo(perfil)
        # Validação defensiva: paleta tem que ser chave ou None e o
        # filtro é montado aqui com números clampados — nunca vem
        # string livre do JSON.
        if estilo.get("paleta") is not None and \
                not isinstance(estilo["paleta"], str):
            estilo["paleta"] = None
        return estilo
    except Exception:
        return None
