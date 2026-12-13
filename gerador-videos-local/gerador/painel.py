"""
gerador/painel.py — Painel multi-canal: métricas dos canais num lugar só.

Cadastro de canais (nome, plataforma, link/@), coleta pública do
YouTube sem login (yt-dlp), lançamento manual e importação de CSV
para as outras plataformas (Facebook, Instagram, TikTok, Kiwify),
histórico por dia com variação contra a coleta anterior e resumo
comparativo ordenável. Tudo em português, só biblioteca padrão +
yt-dlp via subprocesso (mesmo padrão de gerador/ideias.py).

Dados locais: painel-canais.json na raiz do app (a variável de
ambiente GERADOR_PAINEL muda o caminho — testes usam arquivo
temporário, nunca o real). Estrutura:
  {"versao": 1,
   "canais":  [{"nome", "plataforma", "link", "criado_em"}, ...],
   "coletas": [{"canal", "plataforma", "data" (AAAA-MM-DD),
                "coletado_em" (ISO), "fonte", "seguidores",
                "visualizacoes", "visualizacoes_recentes",
                "publicacoes", "vendas", "receita", "observacao"},
               ...]}
Campo que a fonte não der fica None e é exibido "—", NUNCA
inventado. Cada coleta guarda fonte e data/hora. Mesma
data+canal+fonte substitui a coleta anterior (não duplica o dia).

Coleta YouTube (conferido em 2026-12-13): tenta a aba /videos,
cai para /shorts (canal só de Shorts não tem aba /videos) e por
fim a raiz do canal. Primeiro em modo flat (rápido: inscritos
quando a fonte der + contagem de publicações quando vier); se as
entries vierem sem views (acontece na aba /shorts), faz uma
segunda passada não-flat limitada aos últimos ~30 vídeos para
somar as views recentes, rotulada como soma dos recentes — nunca
fingida como total do canal. Inscritos podem vir null da fonte:
ficam "—" com a fonte declarada. Erro de rede/canal devolve
mensagem em português com a causa e NÃO grava coleta falsa.

Outras plataformas não têm coleta automática neste MVP (o yt-dlp
não alcança TikTok/Facebook/Instagram aqui e a Kiwify exige
login): entrada manual ou CSV. Coleta automática delas é V2
(OAuth oficial).

PRIVACIDADE: só métrica pública e o que o usuário importar.
Nenhum campo de dado pessoal ou bancário. NÃO importe CSV com
CPF, nome/e-mail de comprador ou dado bancário — importe só os
TOTAIS (seguidores, views, publicações, vendas, receita).
"""

import csv
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata

PLATAFORMAS = ["YouTube", "Facebook", "Instagram", "TikTok",
               "Kiwify", "Outro"]
VIDEOS_RECENTES = 30          # teto de vídeos recentes por coleta
TIMEOUT_FLAT_SEG = 60
TIMEOUT_NAO_FLAT_SEG = 180    # segunda passada (Shorts sem views)
FONTE_YOUTUBE = "YouTube público (yt-dlp, sem login)"
FONTE_MANUAL = "manual"
FONTE_CSV = "CSV importado"

_CAMPOS_METRICA = ("seguidores", "visualizacoes",
                   "visualizacoes_recentes", "publicacoes",
                   "vendas", "receita")


class PainelErro(Exception):
    """Erro do painel com mensagem pronta em português."""


# ---------------------------------------------------------------------------
# Arquivo de dados
# ---------------------------------------------------------------------------

def caminho_painel(caminho=None):
    """painel-canais.json na raiz do app; GERADOR_PAINEL muda o lugar."""
    if caminho:
        return caminho
    ambiente = os.environ.get("GERADOR_PAINEL")
    if ambiente:
        return ambiente
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(raiz, "painel-canais.json")


def carregar(caminho=None):
    """Lê os dados do painel. Arquivo ausente = painel vazio.
    Arquivo estragado = PainelErro (nunca apaga nem finge vazio)."""
    caminho = caminho_painel(caminho)
    if not os.path.exists(caminho):
        return {"versao": 1, "canais": [], "coletas": []}
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError) as e:
        raise PainelErro(
            f"Não consegui ler {os.path.basename(caminho)}: {e}. "
            "O arquivo foi mantido como está; corrija ou apague "
            "para começar do zero.")
    if not isinstance(dados, dict):
        raise PainelErro(
            f"{os.path.basename(caminho)} não tem o formato do "
            "painel. O arquivo foi mantido como está.")
    dados.setdefault("versao", 1)
    dados.setdefault("canais", [])
    dados.setdefault("coletas", [])
    return dados


def salvar(dados, caminho=None):
    """Grava de forma atômica (temporário + troca): queda no meio
    não deixa o painel pela metade."""
    caminho = caminho_painel(caminho)
    pasta = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(pasta, exist_ok=True)
    temporario = caminho + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(temporario, caminho)
    return caminho


# ---------------------------------------------------------------------------
# Normalização (plataforma, chave do canal, números pt-BR, datas)
# ---------------------------------------------------------------------------

_PLATAFORMA_POR_CHAVE = {
    "youtube": "YouTube", "yt": "YouTube",
    "facebook": "Facebook", "fb": "Facebook",
    "instagram": "Instagram", "ig": "Instagram", "insta": "Instagram",
    "tiktok": "TikTok", "tik tok": "TikTok",
    "kiwify": "Kiwify",
    "outro": "Outro", "outra": "Outro",
}


def normalizar_plataforma(plataforma):
    texto = " ".join(str(plataforma or "").strip().split())
    if not texto:
        return "Outro"
    return _PLATAFORMA_POR_CHAVE.get(texto.casefold(), texto)


def _chave(nome, plataforma):
    return (str(nome or "").strip().casefold(),
            normalizar_plataforma(plataforma).casefold())


def analisar_numero(texto):
    """Número pt-BR ou simples -> float; vazio/'—' -> None.
    Aceita '1.234,56', 'R$ 27,00', '1.234' (milhar), '1234.56',
    '27,00', '510'. Inválido levanta ValueError com o texto."""
    if texto is None:
        return None
    if isinstance(texto, (int, float)):
        return float(texto)
    limpo = str(texto).strip().replace("R$", "").replace("%", "")
    limpo = limpo.replace(" ", "").replace("\xa0", "")
    if limpo in ("", "-", "—", "–"):
        return None
    sinal = ""
    if limpo.startswith(("+", "-")):
        sinal, limpo = limpo[0], limpo[1:]
    if "," in limpo and "." in limpo:
        # 1.234.567,89 -> ponto é milhar, vírgula é decimal
        limpo = limpo.replace(".", "").replace(",", ".")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", limpo):
        limpo = limpo.replace(".", "")  # 1.234 = mil duzentos...
    try:
        return float(sinal + limpo)
    except ValueError:
        raise ValueError(f"número inválido: {texto!r}")


def _inteiro_ou_none(valor, campo):
    numero = analisar_numero(valor)
    if numero is None:
        return None
    if numero < 0:
        raise ValueError(f"{campo} não pode ser negativo: {valor!r}")
    return int(round(numero))


def _moeda_ou_none(valor):
    numero = analisar_numero(valor)
    if numero is None:
        return None
    if numero < 0:
        raise ValueError(f"receita não pode ser negativa: {valor!r}")
    return round(numero, 2)


def analisar_data(texto, hoje=None):
    """AAAA-MM-DD ou DD/MM/AAAA (e DD-MM-AAAA). Vazio = hoje.
    Inválida levanta ValueError."""
    texto = str(texto or "").strip()
    if not texto:
        return (hoje or datetime.date.today()).isoformat()
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.datetime.strptime(
                texto, formato).date().isoformat()
        except ValueError:
            continue
    raise ValueError(
        f"data inválida: {texto!r} (use AAAA-MM-DD ou DD/MM/AAAA)")


# ---------------------------------------------------------------------------
# Cadastro de canais
# ---------------------------------------------------------------------------

def cadastrar_canal(nome, plataforma, link="", caminho=None):
    """Cadastra (idempotente: mesmo nome+plataforma não duplica;
    link novo atualiza o cadastro). Retorna (canal, criado)."""
    nome = " ".join(str(nome or "").strip().split())
    plataforma = normalizar_plataforma(plataforma)
    link = str(link or "").strip()
    if not nome:
        raise PainelErro("Informe o nome do canal para cadastrar.")
    dados = carregar(caminho)
    for canal in dados["canais"]:
        if _chave(canal.get("nome"), canal.get("plataforma")) == \
                _chave(nome, plataforma):
            if link and link != canal.get("link"):
                canal["link"] = link
                salvar(dados, caminho)
            return canal, False
    canal = {
        "nome": nome,
        "plataforma": plataforma,
        "link": link,
        "criado_em": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    dados["canais"].append(canal)
    salvar(dados, caminho)
    return canal, True


def remover_canal(nome, plataforma, caminho=None):
    """Remove o canal e o histórico de coletas dele.
    Retorna True se removeu, False se não existia."""
    dados = carregar(caminho)
    chave = _chave(nome, plataforma)
    antes = len(dados["canais"])
    dados["canais"] = [
        c for c in dados["canais"]
        if _chave(c.get("nome"), c.get("plataforma")) != chave]
    if len(dados["canais"]) == antes:
        return False
    dados["coletas"] = [
        c for c in dados["coletas"]
        if _chave(c.get("canal"), c.get("plataforma")) != chave]
    salvar(dados, caminho)
    return True


def listar_canais(caminho=None):
    return list(carregar(caminho)["canais"])


def _garantir_canal(dados, nome, plataforma, link=""):
    """Acha o canal nos dados ou cria (sem salvar)."""
    for canal in dados["canais"]:
        if _chave(canal.get("nome"), canal.get("plataforma")) == \
                _chave(nome, plataforma):
            return canal, False
    canal = {
        "nome": " ".join(str(nome).strip().split()),
        "plataforma": normalizar_plataforma(plataforma),
        "link": str(link or "").strip(),
        "criado_em": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    dados["canais"].append(canal)
    return canal, True


# ---------------------------------------------------------------------------
# Coletas: registro, histórico e variação
# ---------------------------------------------------------------------------

def _montar_coleta(canal_nome, plataforma, fonte, data=None,
                   coletado_em=None, observacao="", **metricas):
    coleta = {
        "canal": " ".join(str(canal_nome).strip().split()),
        "plataforma": normalizar_plataforma(plataforma),
        "data": analisar_data(data) if data else
                datetime.date.today().isoformat(),
        "coletado_em": coletado_em or
                       datetime.datetime.now().isoformat(timespec="seconds"),
        "fonte": str(fonte or FONTE_MANUAL).strip() or FONTE_MANUAL,
        "observacao": str(observacao or "").strip(),
    }
    for campo in _CAMPOS_METRICA:
        valor = metricas.get(campo)
        if campo == "receita":
            coleta[campo] = _moeda_ou_none(valor)
        else:
            coleta[campo] = _inteiro_ou_none(valor, campo)
    return coleta


def _registrar_nos_dados(dados, coleta):
    """Mesma data+canal+fonte substitui (não duplica o dia).
    Retorna True se substituiu uma coleta existente."""
    chave = (_chave(coleta["canal"], coleta["plataforma"]),
             coleta["data"], coleta["fonte"].casefold())
    for i, existente in enumerate(dados["coletas"]):
        chave_existente = (
            _chave(existente.get("canal"), existente.get("plataforma")),
            existente.get("data"),
            str(existente.get("fonte") or "").casefold())
        if chave_existente == chave:
            dados["coletas"][i] = coleta
            return True
    dados["coletas"].append(coleta)
    return False


def registrar_coleta(nome, plataforma, fonte=FONTE_MANUAL, data=None,
                     observacao="", caminho=None, **metricas):
    """Lançamento manual (ou de qualquer fonte): cria o canal se
    não existir e grava a coleta. Retorna (coleta, substituiu)."""
    if not str(nome or "").strip():
        raise PainelErro("Informe o canal da coleta.")
    if all(metricas.get(c) in (None, "") for c in _CAMPOS_METRICA):
        raise PainelErro(
            "Informe pelo menos uma métrica (seguidores, views, "
            "publicações, vendas ou receita).")
    dados = carregar(caminho)
    canal, _ = _garantir_canal(dados, nome, plataforma)
    coleta = _montar_coleta(canal["nome"], canal["plataforma"],
                            fonte, data=data, observacao=observacao,
                            **metricas)
    substituiu = _registrar_nos_dados(dados, coleta)
    salvar(dados, caminho)
    return coleta, substituiu


def _ordenar_coletas(coletas):
    return sorted(coletas,
                  key=lambda c: (c.get("data") or "",
                                 c.get("coletado_em") or ""))


def historico(limite=50, caminho=None):
    """Últimas coletas (mais recentes primeiro)."""
    coletas = _ordenar_coletas(carregar(caminho)["coletas"])
    coletas.reverse()
    return coletas[:limite] if limite else coletas


def _variacao(atual, anterior):
    """(diferença absoluta, % ou None). Sem um dos lados = (None, None)."""
    if atual is None or anterior is None:
        return None, None
    diferenca = atual - anterior
    pct = (diferenca / anterior * 100) if anterior else None
    return diferenca, pct


def resumo(ordenar="seguidores", caminho=None):
    """Última coleta de cada canal + variação vs. coleta anterior
    do mesmo canal. ordenar: seguidores | views | variacao | nome.
    Canal sem coleta aparece com métricas None ('—')."""
    dados = carregar(caminho)
    por_canal = {}
    for coleta in _ordenar_coletas(dados["coletas"]):
        por_canal.setdefault(
            _chave(coleta.get("canal"), coleta.get("plataforma")),
            []).append(coleta)
    linhas = []
    for canal in dados["canais"]:
        coletas = por_canal.get(
            _chave(canal.get("nome"), canal.get("plataforma")), [])
        ultima = coletas[-1] if coletas else None
        anterior = coletas[-2] if len(coletas) > 1 else None
        linha = {
            "nome": canal.get("nome", ""),
            "plataforma": canal.get("plataforma", ""),
            "link": canal.get("link", ""),
            "data": ultima.get("data") if ultima else None,
            "coletado_em": ultima.get("coletado_em") if ultima else None,
            "fonte": ultima.get("fonte") if ultima else None,
            "observacao": ultima.get("observacao", "") if ultima else "",
            "coletas": len(coletas),
        }
        for campo in _CAMPOS_METRICA:
            linha[campo] = ultima.get(campo) if ultima else None
        var_seg, var_seg_pct = _variacao(
            linha["seguidores"],
            anterior.get("seguidores") if anterior else None)
        # Variação de views só compara o mesmo tipo: total com
        # total, recentes com recentes (misturar enganaria).
        if linha["visualizacoes"] is not None:
            views_atual = linha["visualizacoes"]
            views_anterior = anterior.get("visualizacoes") \
                if anterior else None
        else:
            views_atual = linha["visualizacoes_recentes"]
            views_anterior = anterior.get("visualizacoes_recentes") \
                if anterior else None
        var_views, var_views_pct = _variacao(views_atual, views_anterior)
        linha["variacao_seguidores"] = var_seg
        linha["variacao_seguidores_pct"] = var_seg_pct
        linha["variacao_views"] = var_views
        linha["variacao_views_pct"] = var_views_pct
        linhas.append(linha)

    def _desc(valor):
        return (valor is not None, valor or 0)

    if ordenar == "nome":
        linhas.sort(key=lambda l: (l["nome"].casefold(),
                                   l["plataforma"].casefold()))
    elif ordenar == "views":
        linhas.sort(key=lambda l: _desc(
            l["visualizacoes"] if l["visualizacoes"] is not None
            else l["visualizacoes_recentes"]), reverse=True)
    elif ordenar == "variacao":
        linhas.sort(key=lambda l: _desc(l["variacao_seguidores_pct"]
                                        if l["variacao_seguidores_pct"]
                                        is not None
                                        else l["variacao_seguidores"]),
                    reverse=True)
    else:  # seguidores (padrão)
        linhas.sort(key=lambda l: _desc(l["seguidores"]), reverse=True)
    return linhas


# ---------------------------------------------------------------------------
# Formatação pt-BR
# ---------------------------------------------------------------------------

def formatar_numero(valor):
    """1234567 -> '1.234.567'; None -> '—'."""
    if valor is None:
        return "—"
    return f"{int(round(valor)):,}".replace(",", ".")


def formatar_moeda(valor):
    """1234.5 -> 'R$ 1.234,50'; None -> '—'."""
    if valor is None:
        return "—"
    texto = f"{valor:,.2f}"  # 1,234.50
    texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def formatar_variacao(diferenca, pct=None):
    """'+1.234 (+5,6%)' / '-50 (-2,0%)' / '—' sem base."""
    if diferenca is None:
        return "—"
    sinal = "+" if diferenca > 0 else ""
    texto = f"{sinal}{formatar_numero(diferenca)}"
    if pct is not None:
        texto += f" ({sinal if pct > 0 else ''}" \
                 f"{pct:.1f}%)".replace(".", ",")
    return texto


def formatar_data(data_iso):
    """2026-12-13 -> 13/12/2026; None -> '—'."""
    if not data_iso:
        return "—"
    try:
        return datetime.date.fromisoformat(str(data_iso)[:10]) \
            .strftime("%d/%m/%Y")
    except ValueError:
        return str(data_iso)


def texto_resumo(ordenar="seguidores", caminho=None):
    """Resumo comparativo em texto (CLI)."""
    linhas = resumo(ordenar=ordenar, caminho=caminho)
    if not linhas:
        return ("Painel vazio: nenhum canal cadastrado. Cadastre com "
                "--painel-cadastrar \"Nome|Plataforma|link\" ou na "
                "aba 📊 Painel de canais.")
    partes = [f"Painel de canais — {len(linhas)} canal(is), "
              f"ordenado por {ordenar}:"]
    for linha in linhas:
        views = linha["visualizacoes"]
        rotulo_views = "views"
        if views is None and linha["visualizacoes_recentes"] is not None:
            views = linha["visualizacoes_recentes"]
            rotulo_views = "views recentes"
        partes.append(
            f"\n- {linha['nome']} ({linha['plataforma']})"
            f"{' — ' + linha['link'] if linha['link'] else ''}")
        partes.append(
            f"  Seguidores: {formatar_numero(linha['seguidores'])} "
            f"({formatar_variacao(linha['variacao_seguidores'], linha['variacao_seguidores_pct'])}) | "
            f"{rotulo_views.capitalize()}: {formatar_numero(views)} "
            f"({formatar_variacao(linha['variacao_views'], linha['variacao_views_pct'])}) | "
            f"Publicações: {formatar_numero(linha['publicacoes'])} | "
            f"Vendas: {formatar_numero(linha['vendas'])} | "
            f"Receita: {formatar_moeda(linha['receita'])}")
        if linha["data"]:
            partes.append(
                f"  Última coleta: {formatar_data(linha['data'])} "
                f"({linha['fonte']}); {linha['coletas']} coleta(s) "
                "no histórico")
            if linha["observacao"]:
                partes.append(f"  Obs.: {linha['observacao']}")
        else:
            partes.append("  Sem coleta ainda — colete (YouTube) ou "
                          "lance manualmente/importe CSV.")
    return "\n".join(partes)


# ---------------------------------------------------------------------------
# Coleta pública do YouTube (yt-dlp, sem login)
# ---------------------------------------------------------------------------

def _comando_ytdlp():
    """Mesmo padrão de ideias.py: PATH, venv ao lado do Python ou
    `python -m yt_dlp`. None se não achar."""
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
    """Mesmo padrão de ideias.py: CA customizado (proxy MITM) ->
    --no-check-certificate só nestas consultas públicas."""
    ca_bundle = os.environ.get("SSL_CERT_FILE") or \
        os.environ.get("CURL_CA_BUNDLE")
    if ca_bundle and os.path.exists(ca_bundle):
        return ["--no-check-certificate"]
    return []


def _url_canal_youtube(link):
    """'@LK6Cortes' ou URL -> URL base do canal (sem aba).
    Vazio/inválido -> None."""
    texto = str(link or "").strip()
    if not texto:
        return None
    if texto.startswith("@"):
        return f"https://www.youtube.com/{texto}"
    if "youtube.com" not in texto and "youtu.be" not in texto:
        # Nome solto sem @: trata como handle.
        if re.fullmatch(r"[\w.\-]+", texto):
            return f"https://www.youtube.com/@{texto}"
        return None
    if not texto.startswith(("http://", "https://")):
        texto = "https://" + texto
    texto = texto.split("?")[0].rstrip("/")
    for aba in ("/videos", "/shorts", "/streams", "/featured",
                "/playlists", "/community", "/about"):
        if texto.endswith(aba):
            texto = texto[: -len(aba)]
            break
    return texto


def _executar_ytdlp(cmd, timeout):
    """Roda o yt-dlp; retorna (retorno, stdout, stderr) ou levanta
    PainelErro com a causa em português (timeout/ausência)."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
    except FileNotFoundError:
        raise PainelErro(
            "yt-dlp não encontrado. Instale com: pip install yt-dlp")
    except subprocess.TimeoutExpired:
        raise PainelErro(
            f"A consulta ao YouTube demorou mais de {timeout}s e "
            "foi cancelada. Tente de novo.")
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _causa_erro(stderr):
    linhas = [l.strip() for l in (stderr or "").splitlines() if l.strip()]
    if not linhas:
        return "sem resposta do YouTube"
    causa = linhas[-1]
    causa = re.sub(r"^ERROR:\s*", "", causa)
    return causa[:300]


def _consultar_aba(cmd_base, url, executar):
    """Uma aba do canal em modo flat. Retorna dict do yt-dlp ou
    (None, causa)."""
    cmd = cmd_base + [url, "--dump-single-json", "--flat-playlist",
                      "--playlist-end", str(VIDEOS_RECENTES),
                      "--no-warnings", "--quiet"] + _args_proxy()
    retorno, stdout, stderr = executar(cmd, TIMEOUT_FLAT_SEG)
    if retorno != 0 or not stdout.strip():
        return None, _causa_erro(stderr)
    try:
        dado = json.loads(stdout)
    except ValueError:
        return None, "resposta do YouTube não veio em JSON"
    if not isinstance(dado, dict):
        return None, "resposta inesperada do YouTube"
    return dado, None


def _views_recentes_nao_flat(cmd_base, url, executar):
    """Segunda passada (aba sem views no flat, ex.: /shorts):
    busca os últimos vídeos um a um e soma as views reais.
    Retorna (soma, quantos_com_views, quantos_total) ou
    (None, 0, 0) se falhar."""
    cmd = cmd_base + [url, "--dump-json",
                      "--playlist-end", str(VIDEOS_RECENTES),
                      "--no-warnings", "--quiet",
                      "--ignore-errors"] + _args_proxy()
    try:
        retorno, stdout, _stderr = executar(cmd, TIMEOUT_NAO_FLAT_SEG)
    except PainelErro:
        return None, 0, 0
    soma, com_views, total = 0, 0, 0
    for linha in stdout.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            dado = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(dado, dict) or not dado.get("id"):
            continue
        total += 1
        views = dado.get("view_count")
        if views:
            soma += int(views)
            com_views += 1
    if not com_views:
        return None, 0, total
    return soma, com_views, total


def coletar_youtube(canal, caminho=None, executar=None, salvar_coleta=True):
    """Coleta pública de um canal do YouTube e grava no painel.
    `canal`: dict cadastrado (nome/plataforma/link).
    `executar`: injetável p/ teste sem rede —
    executar(cmd, timeout) -> (retorno, stdout, stderr).
    Retorna a coleta gravada. Falha = PainelErro em português com
    a causa, sem gravar coleta falsa."""
    nome = canal.get("nome") or ""
    url_base = _url_canal_youtube(canal.get("link"))
    if not url_base:
        raise PainelErro(
            f"Canal '{nome}' sem link/@ do YouTube válido para "
            "coletar. Edite o cadastro com o @ ou a URL do canal.")
    cmd_base = _comando_ytdlp()
    if not cmd_base and executar is None:
        raise PainelErro(
            "yt-dlp não encontrado. Instale com: pip install yt-dlp")
    if executar is None:
        executar = _executar_ytdlp
    if not cmd_base:
        cmd_base = ["yt-dlp"]  # teste injeta o executor

    # /videos -> /shorts -> raiz. Canal só de Shorts não tem aba
    # /videos; a raiz serve para inscritos quando as abas não dão.
    abas = [("/videos", "vídeos"), ("/shorts", "Shorts"), ("", "raiz")]
    inscritos = None
    visualizacoes_total = None
    publicacoes = None
    recentes = None          # (soma, com_views, total, rotulo)
    aba_que_respondeu = None
    causas = []
    for sufixo, rotulo in abas:
        dado, causa = _consultar_aba(
            cmd_base, url_base + sufixo, executar)
        if dado is None:
            causas.append(f"aba {rotulo}: {causa}")
            continue
        if aba_que_respondeu is None:
            aba_que_respondeu = rotulo
        if inscritos is None and dado.get("channel_follower_count"):
            inscritos = int(dado["channel_follower_count"])
        if visualizacoes_total is None and dado.get("view_count"):
            visualizacoes_total = int(dado["view_count"])
        entradas = [e for e in (dado.get("entries") or [])
                    if isinstance(e, dict)]
        if sufixo == "":
            continue  # raiz: entries são as abas, não vídeos
        contagem = dado.get("playlist_count")
        if publicacoes is None and isinstance(contagem, int) \
                and contagem >= len(entradas) and contagem > 0:
            publicacoes = contagem
        if recentes is None and entradas:
            com_views = [int(e["view_count"]) for e in entradas
                         if e.get("view_count")]
            if com_views:
                recentes = (sum(com_views), len(com_views),
                            len(entradas),
                            f"soma dos últimos {len(com_views)} "
                            f"vídeos da aba {rotulo}")
            else:
                # Flat sem views (aba /shorts): segunda passada
                # não-flat limitada, com as views reais de cada um.
                soma, n_views, n_total = _views_recentes_nao_flat(
                    cmd_base, url_base + sufixo, executar)
                if soma is not None:
                    recentes = (soma, n_views, n_total,
                                f"soma dos últimos {n_views} "
                                f"vídeos da aba {rotulo} "
                                "(consulta vídeo a vídeo)")
        # Já tem o essencial? Para de consultar abas.
        if inscritos is not None and recentes is not None:
            break

    if aba_que_respondeu is None:
        raise PainelErro(
            f"Não consegui coletar '{nome}' no YouTube "
            f"({url_base}). Causas: " + "; ".join(causas) +
            ". Confira o link/@ e a internet; nada foi gravado.")

    observacoes = [f"aba que respondeu: {aba_que_respondeu}"]
    if recentes is not None:
        observacoes.append(
            f"views recentes = {recentes[3]}"
            + (f" ({recentes[2] - recentes[1]} sem contagem)"
               if recentes[2] > recentes[1] else ""))
    else:
        observacoes.append("views recentes: a fonte não deu")
    if inscritos is None:
        observacoes.append("inscritos: a fonte não deu (—)")
    if publicacoes is not None:
        observacoes.append("publicações: contagem da aba do canal")
    if causas:
        observacoes.append("abas sem resposta: " + "; ".join(causas))

    coleta = _montar_coleta(
        nome, "YouTube", FONTE_YOUTUBE,
        observacao="; ".join(observacoes),
        seguidores=inscritos,
        visualizacoes=visualizacoes_total,
        visualizacoes_recentes=recentes[0] if recentes else None,
        publicacoes=publicacoes)
    if salvar_coleta:
        dados = carregar(caminho)
        _garantir_canal(dados, nome, "YouTube", canal.get("link", ""))
        _registrar_nos_dados(dados, coleta)
        salvar(dados, caminho)
    return coleta


def coletar_todos_youtube(caminho=None, executar=None):
    """Coleta todos os canais do YouTube cadastrados, um de cada
    vez. Retorna (coletas, erros) — erro num canal não para os
    outros e não grava coleta falsa."""
    canais = [c for c in listar_canais(caminho)
              if normalizar_plataforma(c.get("plataforma")) == "YouTube"]
    coletas, erros = [], []
    for canal in canais:
        try:
            coletas.append(coletar_youtube(
                canal, caminho=caminho, executar=executar))
        except PainelErro as e:
            erros.append(str(e))
    return coletas, erros


# ---------------------------------------------------------------------------
# Importação CSV (português, pt-BR)
# ---------------------------------------------------------------------------

_SINONIMOS_COLUNA = {
    "data": "data", "dia": "data",
    "canal": "canal", "nome": "canal", "nome_do_canal": "canal",
    "plataforma": "plataforma", "rede": "plataforma",
    "seguidores": "seguidores", "inscritos": "seguidores",
    "seguidor": "seguidores", "inscrito": "seguidores",
    "followers": "seguidores", "subscribers": "seguidores",
    "visualizacoes": "visualizacoes", "views": "visualizacoes",
    "visualizacao": "visualizacoes",
    "visualizacoes_totais": "visualizacoes",
    "views_totais": "visualizacoes",
    "visualizacoes_recentes": "visualizacoes_recentes",
    "views_recentes": "visualizacoes_recentes",
    "publicacoes": "publicacoes", "publicacao": "publicacoes",
    "videos": "publicacoes", "posts": "publicacoes",
    "quantidade_de_videos": "publicacoes",
    "vendas": "vendas", "venda": "vendas",
    "quantidade_de_vendas": "vendas",
    "receita": "receita", "faturamento": "receita",
    "valor": "receita", "ganhos": "receita",
    "fonte": "fonte", "origem": "fonte",
    "observacao": "observacao", "observacoes": "observacao",
    "obs": "observacao", "nota": "observacao",
}


def _normalizar_cabecalho(texto):
    sem_acento = unicodedata.normalize("NFKD", str(texto or ""))
    sem_acento = "".join(c for c in sem_acento
                         if not unicodedata.combining(c))
    limpo = re.sub(r"[^a-z0-9]+", "_", sem_acento.strip().lower())
    return limpo.strip("_")


def modelo_csv_texto():
    """Modelo de CSV em português (delimitador ';', número pt-BR).
    As linhas de EXEMPLO são fictícias e rotuladas — apague antes
    de importar; nunca são venda real."""
    return (
        "data;canal;plataforma;seguidores;visualizacoes;"
        "visualizacoes_recentes;publicacoes;vendas;receita;fonte;"
        "observacao\n"
        "2026-01-01;EXEMPLO — apague esta linha;Instagram;1.234;"
        "56.789;;42;;;manual;EXEMPLO fictício, não é dado real\n"
        "2026-01-01;EXEMPLO — apague esta linha;Kiwify;;;;;3;"
        "R$ 81,00;manual;EXEMPLO fictício de vendas, não é venda real\n"
    )


def importar_csv_texto(texto, caminho=None):
    """Importa CSV (texto) para o painel. Delimitador ';' ou ','
    detectado; cabeçalho com/sem acento e sinônimos óbvios;
    número pt-BR. Linha torta é pulada e reportada; CSV inteiro
    torto levanta PainelErro sem apagar dados. Canal novo é
    criado. Retorna relatório {importadas, puladas, canais_criados}."""
    texto = str(texto or "").lstrip("\ufeff")
    if not texto.strip():
        raise PainelErro("O CSV está vazio: nada para importar.")
    primeira_linha = next(
        (l for l in texto.splitlines() if l.strip()), "")
    delimitador = ";" if primeira_linha.count(";") >= \
        primeira_linha.count(",") and ";" in primeira_linha else ","
    leitor = csv.reader(io.StringIO(texto), delimiter=delimitador)
    linhas = list(leitor)
    if not linhas:
        raise PainelErro("O CSV está vazio: nada para importar.")
    cabecalho = []
    for coluna in linhas[0]:
        normalizada = _normalizar_cabecalho(coluna)
        cabecalho.append(_SINONIMOS_COLUNA.get(normalizada))
    if "canal" not in cabecalho:
        raise PainelErro(
            "CSV sem a coluna 'canal' no cabeçalho — nada foi "
            "importado e os dados atuais foram mantidos. Use o "
            "modelo modelo-painel.csv.")
    if not any(c in _CAMPOS_METRICA for c in cabecalho):
        raise PainelErro(
            "CSV sem nenhuma coluna de métrica (seguidores, "
            "visualizacoes, publicacoes, vendas, receita) — nada "
            "foi importado. Use o modelo modelo-painel.csv.")

    dados = carregar(caminho)
    relatorio = {"importadas": 0, "puladas": [], "canais_criados": []}
    for numero_linha, linha in enumerate(linhas[1:], start=2):
        if not any(str(c).strip() for c in linha):
            continue  # linha em branco não é erro
        registro = {}
        for indice, campo in enumerate(cabecalho):
            if campo and indice < len(linha):
                registro[campo] = linha[indice]
        try:
            nome = str(registro.get("canal") or "").strip()
            if not nome:
                raise ValueError("canal vazio")
            plataforma = normalizar_plataforma(
                registro.get("plataforma") or "Outro")
            metricas = {c: registro.get(c) for c in _CAMPOS_METRICA}
            if all(str(v or "").strip() in ("", "-", "—")
                   for v in metricas.values()):
                raise ValueError("sem nenhuma métrica na linha")
            coleta = _montar_coleta(
                nome, plataforma,
                str(registro.get("fonte") or "").strip() or FONTE_CSV,
                data=analisar_data(registro.get("data")),
                observacao=registro.get("observacao") or "",
                **metricas)
        except ValueError as e:
            relatorio["puladas"].append(
                {"linha": numero_linha, "motivo": str(e)})
            continue
        canal, criado = _garantir_canal(dados, nome, plataforma)
        if criado:
            relatorio["canais_criados"].append(
                f"{canal['nome']} ({canal['plataforma']})")
        coleta["canal"] = canal["nome"]
        coleta["plataforma"] = canal["plataforma"]
        _registrar_nos_dados(dados, coleta)
        relatorio["importadas"] += 1
    if relatorio["importadas"]:
        salvar(dados, caminho)
    return relatorio


def importar_csv_arquivo(arquivo, caminho=None):
    """Importa um arquivo CSV (UTF-8 com/sem BOM; cai para
    Latin-1, comum em planilha brasileira)."""
    try:
        with open(arquivo, "rb") as f:
            bruto = f.read()
    except OSError as e:
        raise PainelErro(f"Não consegui abrir o CSV '{arquivo}': {e}")
    for codificacao in ("utf-8-sig", "latin-1"):
        try:
            texto = bruto.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    return importar_csv_texto(texto, caminho=caminho)


def texto_relatorio_importacao(relatorio):
    partes = [f"Importação concluída: {relatorio['importadas']} "
              "coleta(s) importada(s)."]
    if relatorio["canais_criados"]:
        partes.append("Canais criados: " +
                      ", ".join(relatorio["canais_criados"]) + ".")
    for pulada in relatorio["puladas"]:
        partes.append(f"Linha {pulada['linha']} pulada: "
                      f"{pulada['motivo']}.")
    return "\n".join(partes)
