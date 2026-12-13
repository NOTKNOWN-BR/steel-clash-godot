"""
gerador/ideias.py — Caça de ideias no YouTube (grátis, sem chave de API).

Usa o yt-dlp para buscar os vídeos mais vistos de um nicho e medir o
OUTLIER de cada um: multiplicador = views do vídeo ÷ mediana de views
dos vídeos recentes do canal dono (últimos ~30 uploads). Um vídeo com
12,4× fez 12,4 vezes a mediana do próprio canal — é formato para
estudar. 🔥 quando o multiplicador é ≥ 3×.

Se o canal não responder ou tiver poucos vídeos recentes com views
(menos de 5), a base cai para a mediana da amostra da busca — e cada
resultado MARCA a base usada no campo "base", para ninguém confundir
os dois números. Vídeo sem contagem de views fica com multiplicador
None (exibido "—"), nunca 0 inventado.

Os recentes de cada canal ficam em cache em disco por 24 h
(pasta cache-cacada/ ao lado do app; variável de ambiente
GERADOR_CACHE_CACADA muda o lugar), e cada caçada consulta no máximo
12 canais, um de cada vez, para não martelar o YouTube.

Limites honestos do yt-dlp em modo flat (conferidos em 2026-12-13):
- as views dos vídeos recentes do canal vêm arredondadas pelo
  YouTube (ex.: 15.000, 91.000); as views da busca vêm precisas;
- a busca flat não traz data de upload nem inscritos: inscritos vêm
  da consulta ao canal; idade só aparece se o yt-dlp fornecer a data
  (senão "—", nunca inventada).

Se não houver internet ou o yt-dlp falhar, devolve o erro e NÃO
inventa resultados.
"""

import datetime
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time

FATOR_OUTLIER = 3.0  # multiplicador >= 3x a mediana da base = outlier 🔥
VIDEOS_RECENTES_CANAL = 30   # últimos uploads consultados por canal
MIN_VIDEOS_CANAL = 5         # mínimo p/ a mediana do canal valer como base
MAX_CANAIS_POR_CACADA = 12   # teto de canais consultados por caçada
CACHE_VALIDADE_SEG = 24 * 3600  # cache dos recentes do canal: 24 h
TIMEOUT_BUSCA_SEG = 180
TIMEOUT_CANAL_SEG = 60


def _comando_ytdlp():
    """Resolve o executável do yt-dlp: PATH, venv ao lado do Python atual,
    ou `python -m yt_dlp`. Retorna a lista de comando ou None."""
    caminho = shutil.which("yt-dlp")
    if caminho:
        return [caminho]
    venv_bin = os.path.join(os.path.dirname(sys.executable), "yt-dlp")
    if os.path.exists(venv_bin):
        return [venv_bin]
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except ImportError:
        return None


def _args_proxy():
    """Redes com proxy MITM (como esta VM) usam um CA próprio que o yt-dlp
    (via certifi) não reconhece. Quando o ambiente indica um CA
    customizado (SSL_CERT_FILE), desliga a verificação só para estas
    buscas públicas no YouTube. No PC do usuário, sem proxy, a
    verificação continua ligada."""
    ca_bundle = os.environ.get("SSL_CERT_FILE") or os.environ.get("CURL_CA_BUNDLE")
    if ca_bundle and os.path.exists(ca_bundle):
        return ["--no-check-certificate"]
    return []


# ---------------------------------------------------------------------------
# Cache dos vídeos recentes de cada canal (disco, validade de 24 h)
# ---------------------------------------------------------------------------

def _pasta_cache(cache_dir=None):
    if cache_dir:
        return cache_dir
    ambiente = os.environ.get("GERADOR_CACHE_CACADA")
    if ambiente:
        return ambiente
    # Ao lado do app (pasta acima do pacote gerador/), funciona no
    # Windows e no Linux sem depender de pasta do sistema.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(raiz, "cache-cacada")


def _arquivo_cache(canal_id, cache_dir=None):
    nome = re.sub(r"[^A-Za-z0-9_-]", "_", canal_id or "sem-id")
    return os.path.join(_pasta_cache(cache_dir), f"canal-{nome}.json")


def _ler_cache(canal_id, cache_dir=None, agora=None):
    """Devolve os dados do canal se o cache existir e estiver válido
    (menos de 24 h), senão None. Cache estragado = None, sem erro."""
    try:
        with open(_arquivo_cache(canal_id, cache_dir), encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return None
    buscado_em = dados.get("buscado_em") or 0
    agora = time.time() if agora is None else agora
    if agora - buscado_em > CACHE_VALIDADE_SEG:
        return None
    dados["fonte"] = "cache"
    return dados


def _gravar_cache(canal_id, dados, cache_dir=None, agora=None):
    """Grava os dados do canal no cache. Falha de escrita não quebra a
    caçada (só perde o cache)."""
    try:
        os.makedirs(_pasta_cache(cache_dir), exist_ok=True)
        registro = dict(dados)
        registro["buscado_em"] = time.time() if agora is None else agora
        registro.pop("fonte", None)
        with open(_arquivo_cache(canal_id, cache_dir), "w",
                  encoding="utf-8") as f:
            json.dump(registro, f, ensure_ascii=False)
    except OSError:
        pass


def _url_videos_canal(canal_url):
    """URL da aba Vídeos do canal. Sem o /videos, alguns canais
    devolvem só as abas (2 itens sem views) em vez dos uploads —
    conferido em 2026-12-13; com /videos vêm os recentes + inscritos."""
    url = (canal_url or "").rstrip("/")
    if url and not url.endswith("/videos"):
        url += "/videos"
    return url


def _buscar_canal_na_rede(cmd_base, canal_url):
    """Um pedido ao YouTube via yt-dlp: recentes do canal (flat) +
    inscritos. Retorna dict com inscritos e recentes [(id, views), ...]
    ou None se o canal não responder."""
    cmd = cmd_base + [
        _url_videos_canal(canal_url),
        "--dump-single-json", "--flat-playlist",
        "--playlist-end", str(VIDEOS_RECENTES_CANAL),
        "--no-warnings", "--quiet",
    ] + _args_proxy()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=TIMEOUT_CANAL_SEG)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        return None
    try:
        dado = json.loads(proc.stdout)
    except ValueError:
        return None
    recentes = []
    for entrada in dado.get("entries") or []:
        if not isinstance(entrada, dict):
            continue
        views = entrada.get("view_count")
        recentes.append({
            "id": entrada.get("id") or "",
            "views": int(views) if views else None,
        })
    inscritos = dado.get("channel_follower_count")
    return {
        "canal_id": dado.get("channel_id") or "",
        "inscritos": int(inscritos) if inscritos else None,
        "recentes": recentes,
        "fonte": "rede",
    }


def buscar_recentes_canal(cmd_base, canal_id, canal_url, cache_dir=None,
                          agora=None, buscar_na_rede=None):
    """Recentes do canal com cache de 24 h. Retorna o dict de dados ou
    None (canal não respondeu / sem canal_id). `buscar_na_rede` é
    injetável para teste sem rede."""
    if not canal_id and not canal_url:
        return None
    chave = canal_id or canal_url
    em_cache = _ler_cache(chave, cache_dir=cache_dir, agora=agora)
    if em_cache is not None:
        return em_cache
    if buscar_na_rede is None:
        if not cmd_base:
            return None
        url = canal_url or f"https://www.youtube.com/channel/{canal_id}"
        buscar_na_rede = lambda: _buscar_canal_na_rede(cmd_base, url)  # noqa: E731
    dados = buscar_na_rede()
    if dados is None:
        return None
    _gravar_cache(chave, dados, cache_dir=cache_dir, agora=agora)
    return dados


# ---------------------------------------------------------------------------
# Cálculo do outlier (funções puras, testáveis sem rede)
# ---------------------------------------------------------------------------

def _mediana(valores):
    """Mediana dos valores positivos; None se não houver nenhum."""
    positivos = [v for v in valores if v]
    if not positivos:
        return None
    return float(statistics.median(positivos))


def aplicar_outliers(ideias, dados_canais, ordenar="outlier"):
    """Preenche multiplicador/base/outlier/inscritos de cada ideia e
    ordena a lista.

    `dados_canais`: dict canal_id -> dados do canal (de
    buscar_recentes_canal) ou None (canal consultado, sem dados).
    Canal ausente do dict = não consultado (limite por caçada).
    O próprio vídeo sai da mediana do canal dele, para não inflar a
    base contra a qual ele é medido.
    """
    mediana_amostra = _mediana([i.get("views") for i in ideias])
    for ideia in ideias:
        canal_id = ideia.get("canal_id") or ""
        dados = dados_canais.get(canal_id, "nao-consultado")
        mediana = None
        base = None
        if isinstance(dados, dict):
            ideia["inscritos"] = dados.get("inscritos")
            views_recentes = [
                r["views"] for r in dados.get("recentes") or []
                if r.get("views") and r.get("id") != ideia.get("id")
            ]
            if len(views_recentes) >= MIN_VIDEOS_CANAL:
                mediana = _mediana(views_recentes)
                if mediana:
                    base = (f"canal (mediana de {len(views_recentes)} "
                            f"vídeos recentes)")
        if mediana is None:
            mediana = mediana_amostra
            if dados == "nao-consultado":
                base = "amostra da busca (limite de canais por caçada)"
            elif isinstance(dados, dict):
                base = "amostra da busca (canal com poucos vídeos recentes)"
            else:
                base = "amostra da busca (canal sem dados)"
        ideia["mediana_base"] = mediana
        ideia["base"] = base
        views = ideia.get("views")
        if views and mediana:
            ideia["multiplicador"] = views / mediana
        else:
            ideia["multiplicador"] = None
        ideia["outlier"] = bool(
            ideia["multiplicador"] is not None
            and ideia["multiplicador"] >= FATOR_OUTLIER)
    if ordenar == "views":
        ideias.sort(key=lambda i: (i.get("views") is not None,
                                   i.get("views") or 0), reverse=True)
    else:  # "outlier": maior multiplicador primeiro; sem número, por último
        ideias.sort(key=lambda i: (i.get("multiplicador") is not None,
                                   i.get("multiplicador") or 0,
                                   i.get("views") or 0), reverse=True)
    return ideias


def _idade_dias(dado, hoje=None):
    """Idade do vídeo em dias a partir da data que o yt-dlp fornecer
    (timestamp, release_timestamp ou upload_date AAAAMMDD). Sem data,
    None — nunca inventada."""
    carimbo = dado.get("timestamp") or dado.get("release_timestamp")
    data = None
    if carimbo:
        try:
            data = datetime.datetime.fromtimestamp(
                carimbo, tz=datetime.timezone.utc).date()
        except (OverflowError, OSError, ValueError):
            data = None
    if data is None and dado.get("upload_date"):
        try:
            data = datetime.datetime.strptime(
                str(dado["upload_date"]), "%Y%m%d").date()
        except ValueError:
            data = None
    if data is None:
        return None, None
    hoje = hoje or datetime.datetime.now(datetime.timezone.utc).date()
    return max((hoje - data).days, 0), data.isoformat()


def buscar_ideias(nicho: str, max_resultados: int = 20,
                  ordenar: str = "outlier",
                  max_canais: int = MAX_CANAIS_POR_CACADA,
                  cache_dir=None):
    """
    Busca vídeos do nicho no YouTube e mede o outlier de cada um.
    `ordenar`: "outlier" (maior multiplicador primeiro, padrão) ou
    "views" (mais views primeiro).
    Retorna (ideias, erro): ideias é uma lista de dicts com titulo,
    canal, canal_id, views (int ou None), multiplicador (float ou
    None), base, mediana_base, inscritos (int ou None), duracao_seg,
    idade_dias (int ou None), data_upload, link e outlier (bool).
    Se falhar, ideias é [] e erro explica o motivo.
    """
    nicho = (nicho or "").strip()
    if not nicho:
        return [], "Digite um nicho para buscar (ex.: finanças, histórias bíblicas)."
    if ordenar not in ("outlier", "views"):
        return [], "Ordenação inválida: use 'outlier' ou 'views'."

    cmd_base = _comando_ytdlp()
    if not cmd_base:
        return [], ("yt-dlp não encontrado. Instale com: "
                    "pip install yt-dlp  (ou sudo apt install yt-dlp)")
    cmd = cmd_base + [
        f"ytsearch{max_resultados}:{nicho}",
        "--dump-json", "--flat-playlist",
        "--no-warnings", "--quiet",
        "--no-playlist",
    ] + _args_proxy()

    # O YouTube às vezes devolve uma variante da busca sem views nem
    # canal (conferido em 2026-12-13). Se nenhum resultado tiver
    # views, repete a busca uma única vez antes de aceitar.
    ideias = []
    for tentativa in range(2):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=TIMEOUT_BUSCA_SEG)
        except FileNotFoundError:
            return [], ("yt-dlp não encontrado. Instale com: "
                        "pip install yt-dlp  (ou sudo apt install yt-dlp)")
        except subprocess.TimeoutExpired:
            return [], ("A busca no YouTube demorou demais e foi "
                        "cancelada. Tente de novo.")
        if proc.returncode != 0:
            detalhe = (proc.stderr or "").strip().splitlines()
            motivo = detalhe[-1] if detalhe else "erro desconhecido"
            return [], f"Não foi possível buscar no YouTube: {motivo}"
        ideias = _ler_resultados_busca(proc.stdout)
        if any(i["views"] for i in ideias) or tentativa == 1:
            break

    if not ideias:
        return [], ("Nenhum vídeo encontrado para esse nicho. "
                    "Tente outro termo de busca.")

    # Consulta os recentes dos canais, um de cada vez, começando pelos
    # canais dos vídeos com mais views, até o teto por caçada. Os
    # demais caem para a base da amostra, marcados como tal.
    dados_canais = {}
    for ideia in sorted(ideias, key=lambda i: i["views"] or 0, reverse=True):
        canal_id = ideia["canal_id"]
        if not canal_id or canal_id in dados_canais:
            continue
        if len(dados_canais) >= max_canais:
            break
        dados_canais[canal_id] = buscar_recentes_canal(
            cmd_base, canal_id, ideia["canal_url"], cache_dir=cache_dir)

    aplicar_outliers(ideias, dados_canais, ordenar=ordenar)
    return ideias, None


def _ler_resultados_busca(saida):
    """Converte a saída JSONL da busca em lista de ideias (sem outlier
    calculado ainda)."""
    ideias = []
    for linha in saida.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            dado = json.loads(linha)
        except json.JSONDecodeError:
            continue
        views = dado.get("view_count")
        idade, data_upload = _idade_dias(dado)
        ideias.append({
            "id": dado.get("id") or "",
            "titulo": dado.get("title") or "(sem título)",
            "canal": dado.get("channel") or dado.get("uploader") or "(sem canal)",
            "canal_id": dado.get("channel_id") or "",
            "canal_url": dado.get("channel_url") or "",
            # Sem contagem (ausente ou 0) = None: exibido "—",
            # multiplicador None, nunca 0 inventado.
            "views": int(views) if views else None,
            "multiplicador": None,
            "base": "",
            "mediana_base": None,
            "inscritos": None,
            "duracao_seg": int(dado.get("duration") or 0),
            "idade_dias": idade,
            "data_upload": data_upload,
            "link": dado.get("webpage_url") or dado.get("url") or "",
            "outlier": False,
        })
    return ideias


# ---------------------------------------------------------------------------
# Formatação pt-BR para tela e CLI
# ---------------------------------------------------------------------------

def formatar_views(views) -> str:
    """Views/inscritos resumidos em pt-BR; sem número = '—'."""
    if not views:
        return "—"
    if views >= 1_000_000:
        return f"{views / 1_000_000:.1f} mi".replace(".", ",")
    if views >= 1_000:
        return f"{views / 1_000:.0f} mil"
    return str(views)


def formatar_multiplicador(multiplicador) -> str:
    """Ex.: 12,4× — sem número = '—'."""
    if multiplicador is None:
        return "—"
    if multiplicador >= 100:
        texto = f"{multiplicador:,.0f}".replace(",", ".")
    else:
        texto = f"{multiplicador:.1f}".replace(".", ",")
    return f"{texto}×"


def formatar_duracao(segundos) -> str:
    if not segundos:
        return "—"
    segundos = int(segundos)
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}:{minutos:02d}:{seg:02d}"
    return f"{minutos}:{seg:02d}"


def formatar_idade(idade_dias) -> str:
    """Ex.: 'há 3 dias', 'há 2 meses' — sem data = '—'."""
    if idade_dias is None:
        return "—"
    if idade_dias == 0:
        return "hoje"
    if idade_dias == 1:
        return "há 1 dia"
    if idade_dias < 30:
        return f"há {idade_dias} dias"
    if idade_dias < 365:
        meses = idade_dias // 30
        return "há 1 mês" if meses == 1 else f"há {meses} meses"
    anos = idade_dias // 365
    return "há 1 ano" if anos == 1 else f"há {anos} anos"
