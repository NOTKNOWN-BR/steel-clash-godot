#!/usr/bin/env python3
"""
app.py — Interface web local do Gerador de Vídeos.

Rode:  python app.py
Abra:   http://127.0.0.1:7860

Abas:
- Gerar vídeo: prompt -> vídeo narrado completo (até 10 min), com molde,
  tipo e estilo de edição.
- Moldes: templates por canal (nicho, tom, estilo, thumbnail, CTA).
- Caça de Ideias: busca no YouTube os vídeos do nicho e mede o outlier
  de cada um (views ÷ mediana dos recentes do canal), ordenável.
- Painel de canais: métricas de todos os canais num lugar só — coleta
  pública do YouTube, lançamento manual e CSV das outras plataformas,
  com histórico e variação.
- Meus vídeos: painel com tudo que já foi gerado.

Tudo roda no seu computador, de graça: roteiro por templates (ou Ollama
local, se instalado), narração neural gratuita (edge-tts ou Piper offline),
imagens geradas com PIL e montagem com ffmpeg. Não é geração de vídeo por
difusão (não é Sora): o vídeo é montado com narração + animação 2D de
verdade (personagem articulado se movendo e fundo com parallax,
desenhado quadro a quadro no seu PC) + legendas + música de fundo.
Desligando a animação, volta o modo ilustrado com zoom/pan (Ken Burns).

Narração opcional com ElevenLabs (vozes premium, precisa de chave da API
— plano grátis ~10.000 caracteres/mês). A chave fica só no seu PC, no
arquivo config.json, e sem ela o app continua com as vozes grátis.
Narração opcional com voz clonada (Qwen3-TTS, local e grátis): usa a
amostra aprovada do usuário ou uma amostra enviada por ele, com a
transcrição exata. Só clonar a própria voz ou vozes com permissão.
Narração opcional com vozes grátis locais (Kokoro TTS, local, sem
chave e sem limite de caracteres — a alternativa local ao ElevenLabs;
instala com INSTALAR-VOZES-GRATIS.bat, 1 clique).

Uso:
  python app.py            # só local, em http://127.0.0.1:7860
  python app.py --share    # cria um link público temporário
                           # (https://....gradio.live) para abrir o app
                           # de fora deste PC. O link é público e
                           # temporário: qualquer pessoa com o link abre
                           # o app; feche o app para derrubar o link.
"""

import argparse
import json
import os

# Corrige um bug do httpx/gradio com a variável no_proxy do ambiente:
# entradas como "[::1]" quebram a importação do gradio. Remove os colchetes
# antes de importar qualquer coisa que use httpx. (No PC do usuário,
# sem proxy, isto não faz nada.)
for _var in ("no_proxy", "NO_PROXY"):
    _val = os.environ.get(_var)
    if _val and "[" in _val:
        os.environ[_var] = _val.replace("[", "").replace("]", "")

import gradio as gr

from gerador import biblioteca as mod_biblioteca
from gerador import clonagem as mod_clonagem
from gerador import idiomas as mod_idiomas
from gerador import ideias as mod_ideias
from gerador import kokoro_vozes as mod_kokoro
from gerador import modelar as mod_modelar
from gerador import moldes as mod_moldes
from gerador import narracao as mod_narracao
from gerador import painel as mod_painel
from gerador.estilos import ESTILOS
from gerador.pipeline import gerar_video
from gerador.roteiro import TIPOS

BASE = os.path.dirname(os.path.abspath(__file__))
PASTA_SAIDA_PADRAO = os.path.join(BASE, "saida")
CAMINHO_CONFIG = os.path.join(BASE, "config.json")

# --share: cria um link público temporário (gradio.live) para abrir o app
# de fora deste PC (depuração remota). Sem ele, o app fica só local.
_parser_cli = argparse.ArgumentParser(add_help=False)
_parser_cli.add_argument(
    "--share", action="store_true",
    help="Cria um link público temporário (gradio.live) para abrir o app "
         "de fora deste PC. O link é público: qualquer pessoa com o link "
         "abre o app.")
_CLI_ARGS, _ = _parser_cli.parse_known_args()
MODO_SHARE = _CLI_ARGS.share


def _carregar_config():
    """Lê config.json (chave ElevenLabs etc.). Vazio se não existir."""
    try:
        with open(CAMINHO_CONFIG, "r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def _salvar_config(dados):
    """Salva config.json no PC do usuário. Nunca envia nada para fora."""
    try:
        with open(CAMINHO_CONFIG, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"[config] não consegui salvar config.json: {e}")
        return False


CONFIG = _carregar_config()

ROTULOS_TIPO = {chave: rotulo for chave, rotulo in TIPOS}
TIPOS_POR_ROTULO = {rotulo: chave for chave, rotulo in TIPOS}
NOMES_ESTILO = {chave: cfg["nome"] for chave, cfg in ESTILOS.items()}
ESTILOS_POR_NOME = {cfg["nome"]: chave for chave, cfg in ESTILOS.items()}


def _rotulos_estilo():
    """Estilos fixos + perfis aprendidos (lidos na hora, sem reiniciar)."""
    rotulos = [cfg["nome"] for cfg in ESTILOS.values()]
    try:
        from gerador import estilo_visual as mod_ev
        rotulos += [f"Aprendido: {p.get('nome')}"
                    for p in mod_ev.listar_perfis()]
    except Exception:
        pass
    return rotulos


def _resolver_estilo(rotulo):
    """Rótulo da tela -> chave fixa ou dict de perfil resolvido."""
    if rotulo and str(rotulo).startswith("Aprendido: "):
        try:
            from gerador import estilo_visual as mod_ev
            nome = str(rotulo)[len("Aprendido: "):]
            for perfil in mod_ev.listar_perfis():
                if perfil.get("nome") == nome:
                    resolvido = mod_ev.obter_perfil(perfil.get("slug"))
                    if resolvido is not None:
                        return resolvido
        except Exception:
            pass
        return "cinema"
    return ESTILOS_POR_NOME.get(rotulo, "cinema")

# Motores de narração (rótulo na interface -> chave interna).
MOTORES_NARRACAO = [
    ("Voz natural local (Kokoro) — recomendado", "kokoro"),
    ("Automático (grátis)", "auto"),
    ("Edge-TTS (grátis)", "edge-tts"),
    ("ElevenLabs (voz premium)", "elevenlabs"),
    ("Voz clonada (Qwen3-TTS)", "clonada"),
    ("Piper (offline)", "piper"),
]
ROTULOS_MOTOR = {rotulo: chave for rotulo, chave in MOTORES_NARRACAO}
NOMES_VOZ_ELEVENLABS = list(mod_narracao.VOZES_ELEVENLABS.keys())
ROTULO_VOZ_CUSTOM = "(usar ID personalizado)"

# Idiomas (rótulo na interface -> código).
IDIOMAS_POR_ROTULO = {rotulo: codigo for codigo, rotulo in mod_idiomas.IDIOMAS}
ROTULOS_IDIOMA = {codigo: rotulo for codigo, rotulo in mod_idiomas.IDIOMAS}


def _rotulo_voz_elevenlabs_salva():
    """Rótulo da voz ElevenLabs salva em config.json (ou a primeira)."""
    vid = CONFIG.get("elevenlabs_voice_id", "")
    for rotulo, vid2 in mod_narracao.VOZES_ELEVENLABS.items():
        if vid2 == vid:
            return rotulo
    return NOMES_VOZ_ELEVENLABS[0] if NOMES_VOZ_ELEVENLABS else None


def _molde_ou_nada(nome):
    if not nome or nome == "(nenhum)":
        return None
    return mod_moldes.obter_molde(nome)


def _gerar(prompt, molde_nome, tipo_rotulo, estilo_nome, duracao, formato,
           voz, motor_rotulo, elevenlabs_key, elevenlabs_voz_rotulo,
           elevenlabs_voz_id, amostra_clonada_path, idioma_rotulo,
           roteiro_modelado_json, kokoro_voz_rotulo, kokoro_velocidade,
           com_musica, com_legendas, com_animacao, modo_animacao, pasta_saida,
           progresso=gr.Progress(track_tqdm=True)):
    if not prompt or not prompt.strip():
        return "Digite um tema ou prompt para o vídeo.", None, None
    molde = _molde_ou_nada(molde_nome)
    pasta = pasta_saida.strip() or PASTA_SAIDA_PADRAO
    motor = ROTULOS_MOTOR.get(motor_rotulo, "auto")
    idioma = IDIOMAS_POR_ROTULO.get(idioma_rotulo, "pt-BR")
    aviso = ""

    # Roteiro modelado de um vídeo do YouTube (aba Caça de Ideias).
    roteiro_pronto = None
    if roteiro_modelado_json:
        try:
            roteiro_pronto = json.loads(roteiro_modelado_json)
            if not roteiro_pronto.get("cenas"):
                roteiro_pronto = None
            else:
                aviso += ("📋 Usando o roteiro modelado do vídeo "
                          f"({roteiro_pronto.get('modelado_de', '')}).\n\n")
        except Exception:
            roteiro_pronto = None

    # ElevenLabs: resolve chave e voz; sem chave, avisa e usa o Edge-TTS.
    api_key = (elevenlabs_key or "").strip()
    voice_id = None
    if motor == "elevenlabs":
        if (elevenlabs_voz_id or "").strip():
            voice_id = elevenlabs_voz_id.strip()
        elif (elevenlabs_voz_rotulo
                and elevenlabs_voz_rotulo != ROTULO_VOZ_CUSTOM):
            voice_id = mod_narracao.VOZES_ELEVENLABS.get(elevenlabs_voz_rotulo)
        if not api_key:
            aviso = ("⚠️ ElevenLabs escolhido, mas sem chave da API — usando "
                     "o Edge-TTS grátis como fallback. Cole a chave no campo "
                     "'Chave da API ElevenLabs' para usar as vozes premium.\n\n")
            motor = "edge-tts"
        else:
            # Salva a chave (e a voz) só no PC do usuário (config.json).
            cfg = _carregar_config()
            if (cfg.get("elevenlabs_api_key") != api_key
                    or (voice_id and cfg.get("elevenlabs_voice_id") != voice_id)):
                cfg["elevenlabs_api_key"] = api_key
                if voice_id:
                    cfg["elevenlabs_voice_id"] = voice_id
                _salvar_config(cfg)

    # Vozes grátis locais (Kokoro): sem o motor instalado (ou sem voz
    # no idioma), avisa e usa o Edge-TTS. Instalação: 1 clique no
    # INSTALAR-VOZES-GRATIS.bat, sem terminal.
    if motor == "kokoro":
        ok_kokoro, motivo_kokoro = mod_kokoro.disponivel(idioma)
        if not ok_kokoro:
            aviso += (f"⚠️ {motivo_kokoro} "
                      "Usando o Edge-TTS grátis como fallback.\n\n")
            motor = "edge-tts"

    # Voz clonada: resolve a amostra; sem amostra ou sem motor, avisa e
    # usa o Edge-TTS. A amostra padrão é a voz aprovada do usuário.
    amostra_voz = None
    if motor == "clonada":
        ok_disp, motivo_disp = mod_clonagem.disponivel()
        amostra_voz = ((amostra_clonada_path or "").strip()
                       or mod_clonagem.amostra_padrao())
        if not ok_disp:
            aviso += (f"⚠️ Voz clonada indisponível — {motivo_disp} "
                      "Usando o Edge-TTS grátis como fallback.\n\n")
            motor = "edge-tts"
        elif not amostra_voz:
            aviso += ("⚠️ Voz clonada escolhida, mas sem amostra de voz — "
                      "envie um áudio de amostra (6 a 30 s) ou use a amostra "
                      "aprovada. Usando o Edge-TTS grátis como fallback.\n\n")
            motor = "edge-tts"
        else:
            aviso += ("🐢 Voz clonada: a síntese na CPU é lenta (vários "
                      "minutos por cena) — deixe rodando e acompanhe o "
                      "progresso por cena.\n\n")

    def avisar(fracao, mensagem):
        progresso(fracao, desc=mensagem)

    # A tela sempre vence: o molde só entra com nicho/tom/CTA/SEO e o
    # estilo da thumbnail (ver pipeline.py) — nunca sobrescreve tipo,
    # estilo, voz, formato, música ou legendas escolhidos aqui.
    resultado = gerar_video(
        prompt=prompt.strip(),
        duracao_min=float(duracao),
        formato=formato,
        voz=voz,
        com_musica=com_musica,
        com_legendas=com_legendas,
        pasta_saida=pasta,
        progresso=avisar,
        tipo=TIPOS_POR_ROTULO.get(tipo_rotulo, "auto"),
        estilo=_resolver_estilo(estilo_nome),
        molde=molde,
        motor_narracao=motor,
        elevenlabs_api_key=api_key or None,
        elevenlabs_voice_id=voice_id,
        idioma=idioma,
        roteiro_pronto=roteiro_pronto,
        amostra_voz=amostra_voz,
        kokoro_voz=(kokoro_voz_rotulo
                    if kokoro_voz_rotulo
                    and kokoro_voz_rotulo != mod_kokoro.ROTULO_VOZ_AUTOMATICA
                    else None),
        kokoro_velocidade=float(kokoro_velocidade or 1.0),
        animacao=bool(com_animacao),
        modo_animacao=("3d" if str(modo_animacao).startswith("3D") else "2d"),
    )
    erro_el = getattr(mod_narracao, "ULTIMO_ERRO_ELEVENLABS", "")
    erro_cl = getattr(mod_narracao, "ULTIMO_ERRO_CLONAGEM", "")
    erro_kk = getattr(mod_narracao, "ULTIMO_ERRO_KOKORO", "")
    resumo = (
        f"{aviso}"
        f"✅ Vídeo pronto!\n\n"
        f"Título: {resultado['titulo']}\n"
        f"Tipo: {ROTULOS_TIPO.get(resultado['tipo'], resultado['tipo'])} | "
        f"Idioma: {ROTULOS_IDIOMA.get(resultado.get('idioma', idioma), idioma)} | "
        f"Estilo: {ESTILOS.get(resultado['estilo'], {}).get('nome', estilo_nome)} | "
        f"Molde: {resultado['molde'] or '(nenhum)'}\n"
        f"Duração: {resultado['duracao_seg']:.0f}s "
        f"({resultado['duracao_seg'] / 60:.1f} min)\n"
        f"Resolução: {resultado['resolucao']}\n"
        f"Cenas: {resultado['n_cenas']} | Roteiro: {resultado['fonte_roteiro']}\n"
        f"Animação: {str(resultado.get('modo_animacao', '2d')).upper()} "
        f"({resultado.get('cenas_3d', 0)} cenas em 3D livre)"
        f" ({resultado.get('cenas_animadas', 0)} cenas animadas"
        + (f", {resultado['cenas_fallback_animacao']} no modo ilustrado"
           if resultado.get('cenas_fallback_animacao') else "")
        + ")\n"
        f"Narração: {', '.join(resultado['motores_narracao'])}\n"
        f"Arquivo: {resultado['saida']}\n"
        f"Thumbnail: {resultado['thumbnail'] or '(não gerada)'}\n"
        f"SEO (títulos/descrição/tags): {resultado['seo']}\n\n"
        f"Sugestão de título: {resultado['titulos_seo'][0]}"
    )
    if erro_el:
        resumo += (f"\n\n⚠️ ElevenLabs falhou: {erro_el}\nO vídeo usou "
                   f"{', '.join(resultado['motores_narracao'])} como fallback.")
    if erro_cl:
        resumo += (f"\n\n⚠️ Voz clonada falhou: {erro_cl}\nO vídeo usou "
                   f"{', '.join(resultado['motores_narracao'])} como fallback.")
    if erro_kk:
        resumo += (f"\n\n⚠️ Vozes grátis locais falharam: {erro_kk}\n"
                   f"O vídeo usou {', '.join(resultado['motores_narracao'])} "
                   "como fallback.")
    return resumo, resultado["saida"], resultado["thumbnail"]


def _mostrar_link_share():
    """Mostra o link público quando o app roda com --share."""
    url = getattr(demo, "share_url", None)
    if MODO_SHARE:
        return url or "Criando o link público... aguarde e recarregue a página."
    return ""


def _modelar_video(url, tipo_rotulo, duracao, prompt_atual):
    """Modela um vídeo do YouTube: lê título/descrição/legendas, extrai a
    ESTRUTURA (gancho, blocos, CTA) e gera um roteiro NOVO com texto
    original. Modelar é copiar só o formato — nunca reupar nem copiar o
    texto do vídeo. Devolve (prompt_preenchido, mensagem, roteiro_json)."""
    if not url or not url.strip():
        return prompt_atual or "", "Cole a URL de um vídeo do YouTube.", ""
    url = url.strip()
    if "youtu" not in url and "youtube" not in url:
        return prompt_atual or "", "Isso não parece uma URL do YouTube.", ""
    try:
        info = mod_modelar.buscar_video(url)
    except Exception as e:
        return prompt_atual or "", f"Não consegui ler o vídeo: {e}", ""
    estrutura = mod_modelar.extrair_estrutura(
        info.get("titulo", ""), info.get("descricao", ""),
        info.get("transcricao", ""), info.get("duracao_seg"))
    tema_novo = (prompt_atual or "").strip() or info.get("titulo", "")
    tipo = TIPOS_POR_ROTULO.get(tipo_rotulo, "historia")
    try:
        roteiro = mod_modelar.roteiro_modelado(
            estrutura, tema_novo, tipo=tipo,
            duracao_min=float(duracao))
    except Exception as e:
        return (prompt_atual or "",
                f"Li o vídeo, mas não consegui modelar o roteiro: {e}", "")
    blocos = " → ".join(
        b.get("bloco", "") for b in
        (estrutura.get("blocos", []) or [{"bloco": "gancho"}]))
    aviso_legenda = ""
    if not info.get("tem_legenda"):
        aviso_legenda = (" (sem legenda no vídeo — a estrutura foi extraída "
                         "só do título e da descrição)")
    mensagem = (
        f"✅ Vídeo modelado: {info.get('titulo', '')} "
        f"({info.get('canal', '')})\n"
        f"Estrutura: {blocos} | Tom: {estrutura.get('tom', '')}"
        f"{aviso_legenda}\n"
        f"Roteiro novo com {len(roteiro['cenas'])} cenas e texto original — "
        f"nada copiado da transcrição. Escolha um estilo de edição DIFERENTE "
        f"do original na aba Gerar e clique em Gerar vídeo."
    )
    return (roteiro.get("titulo", tema_novo), mensagem,
            json.dumps(roteiro, ensure_ascii=False))


def _limpar_modelo():
    return ("Roteiro modelado descartado — o próximo vídeo usa um roteiro "
            "novo do prompt.", "")


def _aprender_estilo(nome, url, arquivo):
    """Aprende o estilo visual de uma referência e já seleciona o perfil
    na aba Gerar. Nunca levanta: erro vira mensagem."""
    try:
        from gerador import estilo_visual as mod_ev
        nome = (nome or "").strip()
        if not nome:
            return ("Dê um nome ao perfil (ex.: Canal X).",
                    gr.update(choices=_rotulos_estilo()))
        if arquivo:
            perfil, erro = mod_ev.aprender_de_arquivo(arquivo, nome)
        elif (url or "").strip():
            perfil, erro = mod_ev.aprender_de_url(url.strip(), nome)
        else:
            return ("Cole a URL da referência ou envie o arquivo de vídeo.",
                    gr.update(choices=_rotulos_estilo()))
        if erro:
            return erro, gr.update(choices=_rotulos_estilo())
        rotulo = f"Aprendido: {perfil.get('nome')}"
        return (mod_ev.resumo_perfil(perfil) +
                "\n\nPerfil já selecionado no campo Estilo de edição "
                "da aba Gerar vídeo.",
                gr.update(choices=_rotulos_estilo(), value=rotulo))
    except Exception as e:
        return (f"Não consegui aprender o estilo: {e}",
                gr.update(choices=_rotulos_estilo()))


# ---------------------------------------------------------------------------
# Voz clonada
# ---------------------------------------------------------------------------

def _status_clonagem():
    """Status da voz clonada na abertura do app."""
    ok, motivo = mod_clonagem.disponivel()
    amostra = mod_clonagem.amostra_padrao()
    texto = ("✅ " if ok else "⚠️ ") + motivo
    if amostra:
        texto += f"\nAmostra: {os.path.basename(amostra)}"
    else:
        texto += "\nSem amostra de voz — envie uma abaixo."
    return texto


def _salvar_amostra(audio_path, transcricao):
    """Salva a amostra enviada pelo usuário + sua transcrição.
    Devolve (mensagem, caminho_da_amostra)."""
    if not audio_path:
        return ("Envie um áudio de amostra (6 a 30 s, só a sua voz ou com "
                "permissão).", "")
    if not transcricao or not transcricao.strip():
        return ("Escreva a transcrição exata do que é falado na amostra — "
                "o Qwen3-TTS precisa dela para clonar a voz."), ""
    pasta = os.path.join(BASE, "assets", "vozes")
    os.makedirs(pasta, exist_ok=True)
    ext = os.path.splitext(audio_path)[1].lower() or ".wav"
    destino = os.path.join(pasta, "amostra-usuario" + ext)
    try:
        import shutil
        shutil.copyfile(audio_path, destino)
        with open(os.path.join(pasta, "amostra-usuario.txt"),
                  "w", encoding="utf-8") as f:
            f.write(transcricao.strip())
    except Exception as e:
        return f"Não consegui salvar a amostra: {e}", ""
    valido, info = mod_clonagem.validar_amostra(destino)
    if not valido:
        return f"Amostra inválida: {info['mensagem']}", ""
    return (f"✅ Amostra salva: {info['mensagem']} "
            "Ela será usada na narração com voz clonada."), destino


def _testar_voz_kokoro(kokoro_voz_rotulo, kokoro_velocidade, voz,
                       idioma_rotulo):
    """Botão "Ouvir a voz": gera uma frase curta com a voz escolhida."""
    idioma = IDIOMAS_POR_ROTULO.get(idioma_rotulo, "pt-BR")
    caminho, mensagem = mod_kokoro.testar_voz(
        voz_nomeada=(kokoro_voz_rotulo
                     if kokoro_voz_rotulo
                     and kokoro_voz_rotulo != mod_kokoro.ROTULO_VOZ_AUTOMATICA
                     else None),
        voz=voz, idioma=idioma,
        velocidade=float(kokoro_velocidade or 1.0))
    return caminho, mensagem


def _mostrar_grupos_motor(motor_rotulo):
    """Mostra o grupo do motor escolhido (Kokoro, ElevenLabs ou clonada).

    Também atualiza o texto de status do Kokoro na hora, para o usuário
    ver se já está instalado ou como instalar (1 clique, sem terminal).
    """
    chave = ROTULOS_MOTOR.get(motor_rotulo, "auto")
    _ok_kokoro, motivo_kokoro = mod_kokoro.disponivel()
    return (gr.update(visible=(chave == "kokoro")),
            gr.update(value=motivo_kokoro),
            gr.update(visible=(chave == "elevenlabs")),
            gr.update(visible=(chave == "clonada")))


def _mostrar_campos_amostra(fonte):
    """Mostra os campos de envio quando a fonte é outra amostra.
    Voltando para 'Minha voz', limpa a amostra enviada."""
    outra = (fonte == "Enviar outra amostra")
    return (gr.update(visible=outra), gr.update(visible=outra),
            gr.update(visible=outra), gr.update(visible=outra),
            "" if not outra else gr.update())



def _modo_historias_reais(prompt_atual):
    """Modo pronto do canal Histórias Reais em 3D: preenche molde, tipo,
    estilo, duração de 10 minutos, formato, voz e animação 3D de uma
    vez. O prompt do usuário nunca é apagado; se estiver vazio, entra
    um exemplo pronto para gerar."""
    prompt = (prompt_atual or "").strip() or (
        "história real que parece mentira: a mulher que caiu de "
        "10.160 metros sem paraquedas e sobreviveu")
    return (prompt, "Histórias Reais em 3D",
            "História real que parece mentira (3D, 10 min)", "3D", 10,
            "horizontal", "masculina", True, True, True,
            "3D livre de verdade (recomendado)", 0.95)

# ---------------------------------------------------------------------------
# Moldes
# ---------------------------------------------------------------------------

def _salvar_molde(nome, nicho, tom, tipo_rotulo, estilo_nome, estilo_thumb_nome,
                  produto_cta, voz, formato, com_musica, com_legendas):
    if not nome or not nome.strip():
        return "Dê um nome ao molde.", gr.update()
    molde = {
        "nome": nome.strip(), "nicho": nicho.strip(), "tom": tom.strip(),
        "tipo": TIPOS_POR_ROTULO.get(tipo_rotulo, "auto"),
        "estilo": ESTILOS_POR_NOME.get(estilo_nome, "cinema"),
        "estilo_thumbnail": ESTILOS_POR_NOME.get(estilo_thumb_nome, "cinema"),
        "produto_cta": produto_cta.strip(), "voz": voz, "formato": formato,
        "com_musica": com_musica, "com_legendas": com_legendas,
    }
    existente = mod_moldes.obter_molde(molde["nome"]) or {}
    for campo in ("duracao_min", "modo_animacao", "kokoro_velocidade"):
        if existente.get(campo) is not None:
            molde[campo] = existente[campo]
    mod_moldes.salvar_molde(molde)
    nomes = ["(nenhum)"] + mod_moldes.nomes_moldes()
    return (f"Molde '{molde['nome']}' salvo.", gr.update(choices=nomes))


def _carregar_molde(nome):
    molde = mod_moldes.obter_molde(nome)
    if not molde:
        return ("", "", "", "Automático (pelo prompt)", "Cinema", "Cinema",
                "", "feminina", "vertical", True, True, "Molde não encontrado.")
    return (molde.get("nome", ""), molde.get("nicho", ""), molde.get("tom", ""),
            ROTULOS_TIPO.get(molde.get("tipo", "auto"), "Automático (pelo prompt)"),
            NOMES_ESTILO.get(molde.get("estilo", "cinema"), "Cinema"),
            NOMES_ESTILO.get(molde.get("estilo_thumbnail", "cinema"), "Cinema"),
            molde.get("produto_cta", ""), molde.get("voz", "feminina"),
            molde.get("formato", "vertical"), molde.get("com_musica", True),
            molde.get("com_legendas", True), f"Molde '{nome}' carregado.")


def _excluir_molde(nome):
    if not nome or nome == "(nenhum)":
        return "Escolha um molde para excluir.", gr.update()
    mod_moldes.excluir_molde(nome)
    nomes = ["(nenhum)"] + mod_moldes.nomes_moldes()
    return f"Molde '{nome}' excluído.", gr.update(choices=nomes)


# ---------------------------------------------------------------------------
# Caça de ideias
# ---------------------------------------------------------------------------

def _buscar(nicho, qtd, ordenar_rotulo="Maior outlier"):
    ordenar = "views" if ordenar_rotulo == "Mais views" else "outlier"
    ideias, erro = mod_ideias.buscar_ideias(nicho, int(qtd),
                                            ordenar=ordenar)
    if erro:
        return [], erro, []
    linhas = []
    for ideia in ideias:
        linhas.append([
            "🔥 OUTLIER" if ideia["outlier"] else "",
            mod_ideias.formatar_multiplicador(ideia["multiplicador"]),
            ideia["titulo"], ideia["canal"],
            mod_ideias.formatar_views(ideia["views"]),
            mod_ideias.formatar_views(ideia["inscritos"]),
            mod_ideias.formatar_duracao(ideia["duracao_seg"]),
            mod_ideias.formatar_idade(ideia["idade_dias"]),
            ideia["base"],
            ideia["link"],
        ])
    titulos = [i["titulo"] for i in ideias]
    return (linhas,
            f"{len(ideias)} vídeos encontrados. "
            f"{sum(1 for i in ideias if i['outlier'])} outliers 🔥 "
            f"(multiplicador ≥ 3× a mediana da base; a coluna Base diz "
            f"se a mediana é do canal ou da amostra da busca)",
            gr.update(choices=titulos))


# ---------------------------------------------------------------------------
# Painel de canais
# ---------------------------------------------------------------------------

_ORDENAR_PAINEL = {"Seguidores": "seguidores", "Views": "views",
                   "Variação": "variacao", "Nome": "nome"}


def _rotulo_canal_painel(canal):
    return f"{canal.get('nome', '')} | {canal.get('plataforma', '')}"


def _dados_painel(ordenar_rotulo="Seguidores"):
    """(tabela comparativa, histórico, escolhas de canal) do painel."""
    ordenar = _ORDENAR_PAINEL.get(ordenar_rotulo, "seguidores")
    tabela = []
    for linha in mod_painel.resumo(ordenar=ordenar):
        views = linha["visualizacoes"]
        if views is None and linha["visualizacoes_recentes"] is not None:
            views_txt = (mod_painel.formatar_numero(
                linha["visualizacoes_recentes"]) + " (recentes)")
        else:
            views_txt = mod_painel.formatar_numero(views)
        tabela.append([
            linha["nome"], linha["plataforma"],
            mod_painel.formatar_numero(linha["seguidores"]),
            mod_painel.formatar_variacao(
                linha["variacao_seguidores"],
                linha["variacao_seguidores_pct"]),
            views_txt,
            mod_painel.formatar_variacao(
                linha["variacao_views"], linha["variacao_views_pct"]),
            mod_painel.formatar_numero(linha["publicacoes"]),
            mod_painel.formatar_numero(linha["vendas"]),
            mod_painel.formatar_moeda(linha["receita"]),
            mod_painel.formatar_data(linha["data"]),
            linha["fonte"] or "—",
        ])
    historico = []
    for coleta in mod_painel.historico(limite=50):
        historico.append([
            mod_painel.formatar_data(coleta.get("data")),
            coleta.get("canal", ""), coleta.get("plataforma", ""),
            mod_painel.formatar_numero(coleta.get("seguidores")),
            mod_painel.formatar_numero(coleta.get("visualizacoes")),
            mod_painel.formatar_numero(
                coleta.get("visualizacoes_recentes")),
            mod_painel.formatar_numero(coleta.get("publicacoes")),
            mod_painel.formatar_numero(coleta.get("vendas")),
            mod_painel.formatar_moeda(coleta.get("receita")),
            coleta.get("fonte", ""), coleta.get("observacao", ""),
        ])
    escolhas = [_rotulo_canal_painel(c)
                for c in mod_painel.listar_canais()]
    return tabela, historico, escolhas


def _atualizar_painel(ordenar_rotulo="Seguidores"):
    try:
        tabela, historico, escolhas = _dados_painel(ordenar_rotulo)
        msg = (f"Painel atualizado: {len(escolhas)} canal(is) "
               "cadastrado(s).")
    except mod_painel.PainelErro as e:
        tabela, historico, escolhas, msg = [], [], [], str(e)
    return tabela, historico, gr.update(choices=escolhas), msg


def _cadastrar_canal_painel(nome, plataforma, link, ordenar_rotulo):
    try:
        canal, criado = mod_painel.cadastrar_canal(nome, plataforma, link)
        msg = (f"Canal '{canal['nome']}' ({canal['plataforma']}) "
               + ("cadastrado." if criado
                  else "já estava cadastrado (não duplicou)."))
    except mod_painel.PainelErro as e:
        msg = str(e)
    tabela, historico, escolhas, _ = _atualizar_painel(ordenar_rotulo)
    return tabela, historico, escolhas, msg


def _remover_canal_painel(nome, plataforma, ordenar_rotulo):
    try:
        if mod_painel.remover_canal(nome, plataforma):
            msg = (f"Canal '{nome}' ({plataforma}) removido, com o "
                   "histórico dele.")
        else:
            msg = f"Canal '{nome}' ({plataforma}) não estava cadastrado."
    except mod_painel.PainelErro as e:
        msg = str(e)
    tabela, historico, escolhas, _ = _atualizar_painel(ordenar_rotulo)
    return tabela, historico, escolhas, msg


def _coletar_youtube_painel(ordenar_rotulo):
    try:
        coletas, erros = mod_painel.coletar_todos_youtube()
    except mod_painel.PainelErro as e:
        coletas, erros = [], [str(e)]
    partes = []
    if coletas:
        partes.append(
            f"Coleta do YouTube concluída: {len(coletas)} canal(is) "
            "atualizado(s) — " +
            ", ".join(c["canal"] for c in coletas) + ".")
    elif not erros:
        partes.append("Nenhum canal do YouTube cadastrado para coletar.")
    partes.extend(erros)
    tabela, historico, escolhas, _ = _atualizar_painel(ordenar_rotulo)
    return tabela, historico, escolhas, "\n".join(partes)


def _lancar_manual_painel(canal_rotulo, data, seguidores, views,
                          views_recentes, publicacoes, vendas,
                          receita, observacao, ordenar_rotulo):
    try:
        if not canal_rotulo or " | " not in canal_rotulo:
            raise mod_painel.PainelErro(
                "Cadastre e escolha um canal para lançar a métrica.")
        nome, plataforma = canal_rotulo.rsplit(" | ", 1)
        coleta, substituiu = mod_painel.registrar_coleta(
            nome, plataforma, fonte=mod_painel.FONTE_MANUAL,
            data=data or None, observacao=observacao,
            seguidores=seguidores or None,
            visualizacoes=views or None,
            visualizacoes_recentes=views_recentes or None,
            publicacoes=publicacoes or None,
            vendas=vendas or None, receita=receita or None)
        msg = (f"Métrica de '{coleta['canal']}' "
               f"({coleta['plataforma']}) lançada para "
               f"{mod_painel.formatar_data(coleta['data'])}"
               + (" (substituiu o lançamento manual do mesmo dia)."
                  if substituiu else "."))
    except (mod_painel.PainelErro, ValueError) as e:
        msg = str(e)
    tabela, historico, escolhas, _ = _atualizar_painel(ordenar_rotulo)
    return tabela, historico, escolhas, msg


def _importar_csv_painel(arquivo, ordenar_rotulo):
    try:
        if not arquivo:
            raise mod_painel.PainelErro(
                "Escolha o arquivo CSV para importar.")
        relatorio = mod_painel.importar_csv_arquivo(arquivo)
        msg = mod_painel.texto_relatorio_importacao(relatorio)
    except mod_painel.PainelErro as e:
        msg = str(e)
    tabela, historico, escolhas, _ = _atualizar_painel(ordenar_rotulo)
    return tabela, historico, escolhas, msg


# ---------------------------------------------------------------------------
# Meus vídeos
# ---------------------------------------------------------------------------

def _listar_videos():
    videos = mod_biblioteca.listar_videos()
    linhas = []
    for v in videos:
        dur = v.get("duracao_seg", 0)
        linhas.append([
            v.get("titulo", ""), v.get("data", ""), f"{dur:.0f}s",
            v.get("tipo", ""), v.get("molde", ""), v.get("estilo", ""),
            v.get("arquivo", ""),
        ])
    return linhas


# ---------------------------------------------------------------------------
# Interface
# ---------------------------------------------------------------------------

with gr.Blocks(title="Gerador de Vídeos Local") as demo:
    gr.Markdown(
        "# 🎬 Gerador de Vídeos Local e Grátis\n"
        "Digite um tema e receba um vídeo narrado completo (de 1 min até "
        "1 hora), com molde de canal, estilo de edição, thumbnail e SEO. "
        "Tudo no seu PC, sem pagar nada e sem chave de API.\n\n"
        "_Não é geração por difusão (não é Sora): é animação 2D de "
        "verdade desenhada no seu PC — personagem se movendo e fundo "
        "animado em cada cena (dá para desligar e voltar ao modo "
        "ilustrado com zoom/pan). Vídeos longos levam bastante tempo "
        "na CPU — acompanhe o progresso por cena._"
        + (" \n\n⚠️ **Modo --share ativo:** este app está aberto num link "
           "público temporário — qualquer pessoa com o link abre o app. "
           "Feche o app para derrubar o link." if MODO_SHARE else "")
    )

    with gr.Tabs():
        # ---- Aba Gerar ----------------------------------------------------
        with gr.Tab("🎬 Gerar vídeo"):
            with gr.Row():
                with gr.Column(scale=2):
                    prompt = gr.Textbox(
                        label="Prompt / tema do vídeo",
                        placeholder="Ex.: A história de Davi e Golias, contada de forma descontraída",
                        lines=3,
                    )
                    molde_sel = gr.Dropdown(
                        choices=["(nenhum)"] + mod_moldes.nomes_moldes(),
                        value="(nenhum)",
                        label="Molde do canal (opcional — usa nicho, tom, estilo e CTA salvos)",
                    )
                    btn_historias_reais = gr.Button(
                        "🎬 Histórias Reais em 3D — modo pronto de 10 minutos")
                    tipo = gr.Dropdown(
                        choices=[rotulo for _, rotulo in TIPOS],
                        value="Automático (pelo prompt)",
                        label="Tipo de vídeo (opcional — orienta tom, roteiro e imagens)",
                    )
                    estilo_sel = gr.Dropdown(
                        choices=_rotulos_estilo(),
                        value="Flat Chibi (contorno grosso)",
                        label="Estilo de edição",
                    )
                    duracao = gr.Slider(1, 60, value=3, step=1,
                                        label="Duração alvo (minutos — até 60)")
                    formato = gr.Radio(["vertical", "horizontal"], value="vertical",
                                       label="Formato (vertical 720x1280 / horizontal 1280x720)")
                    voz = gr.Radio(["feminina", "masculina"], value="feminina",
                                   label="Voz da narração (pt-BR)")
                    idioma_sel = gr.Dropdown(
                        choices=[rotulo for _, rotulo in mod_idiomas.IDIOMAS],
                        value="Português (BR)",
                        label="Idioma do vídeo (roteiro, narração e legendas)")
                    motor_narracao = gr.Radio(
                        [rotulo for rotulo, _ in MOTORES_NARRACAO],
                        value="Voz natural local (Kokoro) — recomendado",
                        label="Motor de voz")
                    with gr.Group(visible=True) as grupo_kokoro:
                        kokoro_status = gr.Textbox(
                            label="Status das vozes grátis locais (Kokoro)",
                            value=mod_kokoro.disponivel()[1], interactive=False, lines=3)
                        gr.Markdown(
                            "Estúdio de voz **grátis, local e sem limite** "
                            "(Kokoro, código aberto, roda no seu PC — "
                            "nada do ElevenLabs): escolha uma voz pelo "
                            "nome, ouça o teste e gere. Se ainda não "
                            "estiver instalado, clique duas vezes em "
                            "**INSTALAR-VOZES-GRATIS.bat** na pasta do app "
                            "— instala sozinho, sem terminal.")
                        kokoro_voz_sel = gr.Dropdown(
                            choices=[mod_kokoro.ROTULO_VOZ_AUTOMATICA]
                            + [rotulo for rotulo, _n, _l, _i
                               in mod_kokoro.VOZES_NOMEADAS],
                            value=mod_kokoro.ROTULO_VOZ_AUTOMATICA,
                            label="Voz (escolha pelo nome)")
                        kokoro_velocidade = gr.Slider(
                            0.7, 1.3, value=1.0, step=0.05,
                            label="Velocidade da voz (1.0 = normal)")
                        btn_ouvir_voz = gr.Button("🔊 Ouvir a voz")
                        kokoro_teste_audio = gr.Audio(
                            label="Teste da voz", interactive=False)
                        kokoro_teste_msg = gr.Textbox(
                            label="Resultado do teste", interactive=False)
                        btn_ouvir_voz.click(
                            _testar_voz_kokoro,
                            inputs=[kokoro_voz_sel, kokoro_velocidade,
                                    voz, idioma_sel],
                            outputs=[kokoro_teste_audio, kokoro_teste_msg])
                    with gr.Group(visible=False) as grupo_elevenlabs:
                        gr.Markdown(
                            "ElevenLabs usa a **API oficial** com a sua "
                            "chave (plano grátis: ~10.000 caracteres/mês). "
                            "**Não precisa de MCP**: o MCP do ElevenLabs "
                            "também exige a mesma chave e consome a mesma "
                            "cota — não libera nada grátis. Para voz boa, "
                            "grátis e sem limite, use o motor **Vozes "
                            "grátis locais (Kokoro)**.")
                        elevenlabs_key = gr.Textbox(
                            label="Chave da API ElevenLabs (opcional, fica só no seu PC)",
                            placeholder="Cole aqui a chave sk_... da sua conta ElevenLabs",
                            type="password",
                            value=CONFIG.get("elevenlabs_api_key", ""))
                        elevenlabs_voz = gr.Dropdown(
                            choices=NOMES_VOZ_ELEVENLABS + [ROTULO_VOZ_CUSTOM],
                            value=_rotulo_voz_elevenlabs_salva(),
                            label="Voz ElevenLabs")
                        elevenlabs_voz_id = gr.Textbox(
                            label="ID da voz ElevenLabs (sua voz ou clonada)",
                            placeholder="Só preencha se tiver um ID próprio, ex.: 21m00Tcm4TlvDq8ikWAM",
                            value=CONFIG.get("elevenlabs_voice_id", ""))
                    with gr.Group(visible=False) as grupo_clonagem:
                        gr.Markdown(
                            "**Clonar a minha voz (local, grátis, sem "
                            "cota)** — o equivalente local ao Voice Clone: "
                            "envie uma amostra da sua voz, salve e narre "
                            "com ela, tudo no seu PC (Qwen3-TTS, código "
                            "aberto). Só clone a sua própria voz ou "
                            "vozes com permissão.")
                        clonagem_status = gr.Textbox(
                            label="Status da voz clonada",
                            value="", interactive=False, lines=3)
                        amostra_fonte = gr.Radio(
                            ["Minha voz (amostra aprovada)",
                             "Enviar outra amostra"],
                            value="Minha voz (amostra aprovada)",
                            label="Amostra de voz")
                        amostra_upload = gr.Audio(
                            type="filepath",
                            label="Áudio de amostra (6 a 30 s, só a sua voz ou com permissão)",
                            visible=False)
                        amostra_texto = gr.Textbox(
                            label="O que você fala no áudio de amostra (transcrição exata)",
                            placeholder="Ex.: Olá, eu sou o Ashura e vou contar uma história...",
                            lines=2, visible=False)
                        btn_salvar_amostra = gr.Button(
                            "💾 Salvar amostra e usar voz clonada", visible=False)
                        amostra_msg = gr.Textbox(
                            label="Amostra", interactive=False, visible=False)
                    motor_narracao.change(
                        _mostrar_grupos_motor,
                        inputs=[motor_narracao],
                        outputs=[grupo_kokoro, kokoro_status,
                                 grupo_elevenlabs, grupo_clonagem])
                    share_link = gr.Textbox(
                        label="Link público (modo --share)",
                        value="", interactive=False, visible=MODO_SHARE)
                    with gr.Row():
                        com_musica = gr.Checkbox(True, label="Música de fundo")
                        com_legendas = gr.Checkbox(True, label="Legendas queimadas")
                        com_animacao = gr.Checkbox(
                            True,
                            label="Animação de verdade (personagem se movendo)")
                    modo_animacao = gr.Radio(
                        ["3D livre de verdade (recomendado)",
                         "2D desenho flat chibi"],
                        value="3D livre de verdade (recomendado)",
                        label="Modo de animação")
                    gr.Markdown(
                        "_3D livre: personagem 3D de verdade andando, "
                        "virando e gesticulando dentro do ambiente, câmera "
                        "livre mudando de ângulo (precisa do "
                        "INSTALAR-3D.bat, 1 clique grátis). 2D: desenho "
                        "flat chibi. Desligada: imagem ilustrada com "
                        "zoom/pan (mais rápido em vídeos muito longos)._")
                    pasta_saida = gr.Textbox(
                        value=PASTA_SAIDA_PADRAO, label="Pasta de saída")
                    botao = gr.Button("🎬 Gerar vídeo", variant="primary")
                with gr.Column(scale=2):
                    status = gr.Textbox(label="Progresso", lines=12, interactive=False)
                    video = gr.Video(label="Vídeo final", interactive=False)
                    thumb = gr.Image(label="Thumbnail gerada", interactive=False)

            roteiro_modelado_estado = gr.State("")
            amostra_clonada_estado = gr.State("")

            botao.click(
                _gerar,
                inputs=[prompt, molde_sel, tipo, estilo_sel, duracao, formato,
                        voz, motor_narracao, elevenlabs_key, elevenlabs_voz,
                        elevenlabs_voz_id, amostra_clonada_estado, idioma_sel,
                        roteiro_modelado_estado, kokoro_voz_sel,
                        kokoro_velocidade,
                        com_musica, com_legendas, com_animacao, modo_animacao, pasta_saida],
                outputs=[status, video, thumb],
            )
            btn_historias_reais.click(
                _modo_historias_reais,
                inputs=[prompt],
                outputs=[prompt, molde_sel, tipo, estilo_sel, duracao,
                         formato, voz, com_musica, com_legendas,
                         com_animacao, modo_animacao, kokoro_velocidade])
            amostra_fonte.change(
                _mostrar_campos_amostra,
                inputs=[amostra_fonte],
                outputs=[amostra_upload, amostra_texto, btn_salvar_amostra,
                         amostra_msg, amostra_clonada_estado])
            btn_salvar_amostra.click(
                _salvar_amostra,
                inputs=[amostra_upload, amostra_texto],
                outputs=[amostra_msg, amostra_clonada_estado])
            demo.load(_status_clonagem, outputs=[clonagem_status])
            gr.Markdown(
                "### Dicas\n"
                "- **Histórias Reais em 3D (10 min)**: clique no botão "
                "do modo pronto, escreva o caso real no prompt e gere — "
                "gancho forte, capítulos com virada, animação 3D, "
                "legenda sincronizada, thumbnail e título no estilo do "
                "canal. Confira os fatos do caso antes de postar.\n"
                "- **Qualquer tipo de vídeo**: escreva o tipo no prompt "
                "(\"faça um vídeo de terror sobre...\", \"tutorial de...\", "
                "\"propaganda do meu produto\") ou escolha no campo **Tipo de vídeo**.\n"
                "- Junto com o vídeo saem a **thumbnail** e um arquivo `_seo.txt` "
                "com 3 títulos, descrição e tags — é só copiar e colar no upload.\n"
                "- **Vídeos longos (até 1 hora)**: levam bastante tempo na CPU "
                "(na VM de teste, 1 min de vídeo levava ~5-6 min de processamento; "
                "1 hora pode levar horas). Deixe rodando e acompanhe o progresso "
                "por cena — não feche a aba.\n"
                "- **ElevenLabs (opcional)**: vozes premium, mas o plano grátis "
                "só dá ~10.000 caracteres por mês — não cobre 1 hora de narração. "
                "Para vídeos longos, use o Edge-TTS grátis e ilimitado; o "
                "ElevenLabs fica para vídeos curtos. Sem chave, o app continua "
                "com as vozes grátis.\n"
                "- **Voz clonada (opcional)**: escolha o motor **Voz clonada "
                "(Qwen3-TTS)** para narrar com a sua voz — a amostra aprovada "
                "já vem no app. Para outra voz, envie um áudio de 6 a 30 s e "
                "escreva a transcrição exata do que é falado. Só clone a sua "
                "própria voz ou vozes com permissão. Na CPU é lento (vários "
                "minutos por cena): use para vídeos curtos ou deixe rodando. "
                "Se o motor não estiver instalado no PC, o campo de status "
                "mostra como instalar.\n"
                "- **Outros idiomas**: escolha o idioma no campo **Idioma do vídeo** "
                "— roteiro, narração e legendas mudam juntos (inglês e espanhol "
                "completos; francês, alemão e italiano básicos).\n"
                "- **Modelar um vídeo**: cole a URL na aba Caça de Ideias e clique "
                "em Modelar — o app copia só a estrutura e escreve um roteiro "
                "novo, nunca copia o texto do vídeo."
            )

        # ---- Aba Moldes ---------------------------------------------------
        with gr.Tab("📋 Moldes"):
            gr.Markdown(
                "Um molde guarda a identidade do canal: nicho, tom, tipo, estilo "
                "de edição e de thumbnail, produto/CTA e preferências. O vídeo "
                "gerado com o molde segue tudo isso.")
            molde_lista = gr.Dropdown(
                choices=mod_moldes.nomes_moldes(),
                label="Moldes salvos (escolha para carregar ou excluir)")
            with gr.Row():
                btn_carregar = gr.Button("Carregar molde")
                btn_excluir = gr.Button("Excluir molde", variant="stop")
            with gr.Row():
                m_nome = gr.Textbox(label="Nome do molde (ex.: Histórias Animadas)")
                m_nicho = gr.Textbox(label="Nicho (ex.: histórias bíblicas)")
            m_tom = gr.Textbox(label="Tom (ex.: descontraído e respeitoso, narração calma)",
                               lines=2)
            with gr.Row():
                m_tipo = gr.Dropdown(
                    choices=[rotulo for _, rotulo in TIPOS],
                    value="Automático (pelo prompt)", label="Tipo de vídeo")
                m_estilo = gr.Dropdown(
                    choices=[cfg["nome"] for cfg in ESTILOS.values()],
                    value="Cinema", label="Estilo de edição")
                m_estilo_thumb = gr.Dropdown(
                    choices=[cfg["nome"] for cfg in ESTILOS.values()],
                    value="Cinema", label="Estilo da thumbnail")
            m_cta = gr.Textbox(
                label="Produto / CTA (vai para a descrição do vídeo)",
                placeholder="Ex.: Conheça meus ebooks no link da descrição.",
                lines=2)
            with gr.Row():
                m_voz = gr.Radio(["feminina", "masculina"], value="feminina",
                                 label="Voz")
                m_formato = gr.Radio(["vertical", "horizontal"], value="vertical",
                                     label="Formato")
                m_musica = gr.Checkbox(True, label="Música de fundo")
                m_legendas = gr.Checkbox(True, label="Legendas")
            btn_salvar = gr.Button("💾 Salvar molde", variant="primary")
            molde_msg = gr.Textbox(label="Resultado", interactive=False)

            btn_salvar.click(
                _salvar_molde,
                inputs=[m_nome, m_nicho, m_tom, m_tipo, m_estilo, m_estilo_thumb,
                        m_cta, m_voz, m_formato, m_musica, m_legendas],
                outputs=[molde_msg, molde_sel],
            )
            btn_carregar.click(
                _carregar_molde,
                inputs=[molde_lista],
                outputs=[m_nome, m_nicho, m_tom, m_tipo, m_estilo,
                         m_estilo_thumb, m_cta, m_voz, m_formato,
                         m_musica, m_legendas, molde_msg],
            )
            btn_excluir.click(
                _excluir_molde,
                inputs=[molde_lista],
                outputs=[molde_msg, molde_sel],
            )

        # ---- Aba Caça de ideias -------------------------------------------
        with gr.Tab("🔍 Caça de Ideias"):
            gr.Markdown(
                "Busca no YouTube os vídeos de um nicho e mede o **outlier** "
                "de cada um: multiplicador = views ÷ mediana de views dos "
                "vídeos recentes do canal dono (ex.: **12,4×** = fez 12,4 "
                "vezes a mediana do próprio canal). 🔥 quando é ≥ 3×. Se o "
                "canal não responder, a base cai para a mediana da busca — "
                "a coluna **Base** marca qual foi usada. Use os maiores "
                "outliers como ideia para o seu próximo vídeo.")
            with gr.Row():
                nicho = gr.Textbox(
                    label="Nicho",
                    placeholder="Ex.: finanças, histórias bíblicas, receitas")
                qtd = gr.Slider(5, 30, value=15, step=5,
                                label="Quantos vídeos buscar")
                ordenar_ideias = gr.Radio(
                    ["Maior outlier", "Mais views"], value="Maior outlier",
                    label="Ordenar por")
                btn_buscar = gr.Button("🔍 Buscar ideias", variant="primary")
            ideias_msg = gr.Textbox(label="Resultado", interactive=False)
            tabela_ideias = gr.Dataframe(
                headers=["", "Outlier", "Título", "Canal", "Views",
                         "Inscritos", "Duração", "Idade", "Base", "Link"],
                label="Vídeos do nicho com outlier medido",
                interactive=False, wrap=True)
            ideia_sel = gr.Dropdown(choices=[], label="Usar esta ideia como tema")
            btn_usar = gr.Button("➡️ Enviar para o gerador")
            usar_msg = gr.Textbox(label="", interactive=False)

            btn_buscar.click(
                _buscar, inputs=[nicho, qtd, ordenar_ideias],
                outputs=[tabela_ideias, ideias_msg, ideia_sel])
            btn_usar.click(
                lambda titulo: (titulo or "", "Tema enviado para a aba Gerar vídeo."),
                inputs=[ideia_sel], outputs=[prompt, usar_msg])

            gr.Markdown(
                "### 🎬 Modelar um vídeo\n"
                "Cole a URL de um vídeo do YouTube e o app lê o título, a "
                "descrição e as legendas, extrai a **estrutura** (gancho, ordem "
                "dos blocos, CTA) e gera um roteiro **novo, com texto original** "
                "— mesmo formato e ritmo, mas sem copiar a transcrição. "
                "Modelar é copiar só o formato: nunca reupe o vídeo nem copie "
                "o texto dele. Use um estilo de edição diferente do original.\n\n"
                "O tema do roteiro modelado é o que estiver no campo de prompt "
                "da aba Gerar — escreva lá o seu tema antes de modelar; se "
                "estiver vazio, usa o tema do vídeo original.")
            model_url = gr.Textbox(
                label="URL do vídeo para modelar",
                placeholder="Ex.: https://www.youtube.com/watch?v=...")
            with gr.Row():
                model_tipo = gr.Dropdown(
                    choices=[rotulo for _, rotulo in TIPOS],
                    value="História", label="Tipo do roteiro modelado")
                btn_modelar = gr.Button("🎬 Modelar este vídeo", variant="primary")
                btn_limpar_modelo = gr.Button("🗑️ Descartar roteiro modelado")
            model_msg = gr.Textbox(label="Resultado da modelagem",
                                   interactive=False, lines=4)

            btn_modelar.click(
                _modelar_video,
                inputs=[model_url, model_tipo, duracao, prompt],
                outputs=[prompt, model_msg, roteiro_modelado_estado])
            btn_limpar_modelo.click(
                _limpar_modelo,
                outputs=[model_msg, roteiro_modelado_estado])

            gr.Markdown(
                "### 🎨 Aprender estilo de um vídeo de referência\n"
                "Dê um nome ao perfil e cole a URL de um vídeo que bombou "
                "(ou envie o arquivo). O app **mede o formato visual** — "
                "paleta de cores, brilho, contraste, saturação, ritmo de "
                "corte e posição/tamanho/cor da legenda — e salva um "
                "perfil reutilizável, que aparece no campo **Estilo de "
                "edição** da aba Gerar. Aprende só o formato: nenhuma "
                "imagem, texto ou áudio da referência entra no seu vídeo. "
                "De URL, o vídeo é baixado só pra medir e apagado em "
                "seguida; arquivo local é mais rápido.")
            with gr.Row():
                perfil_nome = gr.Textbox(
                    label="Nome do perfil",
                    placeholder="Ex.: Canal X")
                perfil_url = gr.Textbox(
                    label="URL do vídeo de referência",
                    placeholder="Ex.: https://www.youtube.com/watch?v=...")
            perfil_arquivo = gr.File(
                type="filepath", file_types=["video"],
                label="...ou envie o arquivo de vídeo")
            btn_aprender = gr.Button("🎨 Aprender estilo", variant="primary")
            aprender_msg = gr.Textbox(label="Resultado", interactive=False,
                                      lines=8)
            btn_aprender.click(
                _aprender_estilo,
                inputs=[perfil_nome, perfil_url, perfil_arquivo],
                outputs=[aprender_msg, estilo_sel])

        # ---- Aba Painel de canais -----------------------------------------
        with gr.Tab("📊 Painel de canais"):
            gr.Markdown(
                "Métricas de **todos os seus canais num lugar só**, com "
                "histórico por dia e variação contra a coleta anterior. "
                "O **YouTube coleta sozinho** (público, sem login); "
                "Facebook, Instagram, TikTok e Kiwify entram por "
                "**lançamento manual ou CSV** neste MVP (coleta "
                "automática deles é V2, com login oficial). Campo que a "
                "fonte não der fica **—**, nunca inventado. "
                "⚠️ No CSV importe **só totais** — nunca CPF, nome ou "
                "e-mail de comprador, nem dado bancário.")
            with gr.Row():
                painel_ordenar = gr.Radio(
                    ["Seguidores", "Views", "Variação", "Nome"],
                    value="Seguidores", label="Ordenar por")
                btn_coletar_yt = gr.Button(
                    "▶️ Coletar YouTube agora", variant="primary")
                btn_atualizar_painel = gr.Button("🔄 Atualizar painel")
            painel_msg = gr.Textbox(label="Resultado", interactive=False,
                                    lines=3)
            tabela_painel = gr.Dataframe(
                headers=["Canal", "Plataforma", "Seguidores",
                         "Variação seguidores", "Views",
                         "Variação views", "Publicações", "Vendas",
                         "Receita", "Última coleta", "Fonte"],
                label="Comparativo dos canais (última coleta de cada um)",
                interactive=False, wrap=True)

            gr.Markdown("### ➕ Cadastrar canal")
            with gr.Row():
                painel_nome = gr.Textbox(
                    label="Nome do canal",
                    placeholder="Ex.: LK6 CORTES")
                painel_plataforma = gr.Dropdown(
                    choices=mod_painel.PLATAFORMAS, value="YouTube",
                    label="Plataforma")
                painel_link = gr.Textbox(
                    label="Link ou @",
                    placeholder="Ex.: @LK6Cortes")
            with gr.Row():
                btn_cadastrar_canal = gr.Button(
                    "➕ Cadastrar canal", variant="primary")
                btn_remover_canal = gr.Button(
                    "🗑️ Remover canal (nome + plataforma acima)")

            gr.Markdown(
                "### ✍️ Lançar métrica manualmente\n"
                "Para Facebook, Instagram, TikTok, Kiwify ou qualquer "
                "número que você viu no app. Número pode ser pt-BR "
                "(ex.: 1.234 ou R$ 27,00); campo vazio fica —.")
            painel_canal_sel = gr.Dropdown(
                choices=[], label="Canal")
            with gr.Row():
                painel_data = gr.Textbox(
                    label="Data (vazio = hoje)",
                    placeholder="Ex.: 13/12/2026")
                painel_seguidores = gr.Textbox(label="Seguidores/inscritos")
                painel_views = gr.Textbox(label="Views (total)")
                painel_views_recentes = gr.Textbox(
                    label="Views recentes")
            with gr.Row():
                painel_publicacoes = gr.Textbox(label="Publicações")
                painel_vendas = gr.Textbox(label="Vendas")
                painel_receita = gr.Textbox(label="Receita (R$)")
                painel_obs = gr.Textbox(label="Observação")
            btn_lancar_manual = gr.Button(
                "✍️ Lançar métrica", variant="primary")

            gr.Markdown(
                "### 📥 Importar CSV\n"
                "Planilha em português (colunas: data, canal, "
                "plataforma, seguidores, visualizacoes, "
                "visualizacoes_recentes, publicacoes, vendas, receita, "
                "fonte, observacao). Baixe o modelo, preencha com os "
                "**totais** (apague as linhas EXEMPLO) e importe aqui. "
                "Linha torta é pulada e avisada, sem apagar o resto.")
            painel_csv = gr.File(
                type="filepath", file_types=[".csv"],
                label="Arquivo CSV para importar")
            btn_importar_csv = gr.Button(
                "📥 Importar CSV", variant="primary")
            _modelo_csv = os.path.join(BASE, "modelo-painel.csv")
            gr.File(
                value=_modelo_csv if os.path.exists(_modelo_csv) else None,
                label="Modelo de CSV (baixar: modelo-painel.csv)",
                interactive=False)
            gr.Textbox(
                value=mod_painel.modelo_csv_texto(),
                label="Conteúdo do modelo (EXEMPLO fictício — apague "
                      "essas linhas ao preencher)",
                interactive=False, lines=4)

            gr.Markdown("### 🕘 Histórico (últimas coletas)")
            tabela_historico = gr.Dataframe(
                headers=["Data", "Canal", "Plataforma", "Seguidores",
                         "Views", "Views recentes", "Publicações",
                         "Vendas", "Receita", "Fonte", "Observação"],
                label="Histórico de coletas",
                interactive=False, wrap=True)

            _saidas_painel = [tabela_painel, tabela_historico,
                              painel_canal_sel, painel_msg]
            btn_atualizar_painel.click(
                _atualizar_painel, inputs=[painel_ordenar],
                outputs=_saidas_painel)
            painel_ordenar.change(
                _atualizar_painel, inputs=[painel_ordenar],
                outputs=_saidas_painel)
            btn_coletar_yt.click(
                _coletar_youtube_painel, inputs=[painel_ordenar],
                outputs=_saidas_painel)
            btn_cadastrar_canal.click(
                _cadastrar_canal_painel,
                inputs=[painel_nome, painel_plataforma, painel_link,
                        painel_ordenar],
                outputs=_saidas_painel)
            btn_remover_canal.click(
                _remover_canal_painel,
                inputs=[painel_nome, painel_plataforma, painel_ordenar],
                outputs=_saidas_painel)
            btn_lancar_manual.click(
                _lancar_manual_painel,
                inputs=[painel_canal_sel, painel_data, painel_seguidores,
                        painel_views, painel_views_recentes,
                        painel_publicacoes, painel_vendas, painel_receita,
                        painel_obs, painel_ordenar],
                outputs=_saidas_painel)
            btn_importar_csv.click(
                _importar_csv_painel,
                inputs=[painel_csv, painel_ordenar],
                outputs=_saidas_painel)
            demo.load(_atualizar_painel, inputs=[painel_ordenar],
                      outputs=_saidas_painel)

        # ---- Aba Meus vídeos ----------------------------------------------
        with gr.Tab("📁 Meus vídeos"):
            gr.Markdown(
                "Todos os vídeos gerados por este app, com título, data, duração, "
                "molde e estilo. O arquivo de vídeo, a thumbnail e o SEO ficam "
                "na pasta de saída.")
            btn_atualizar = gr.Button("🔄 Atualizar lista")
            tabela_videos = gr.Dataframe(
                headers=["Título", "Data", "Duração", "Tipo", "Molde", "Estilo",
                         "Arquivo"],
                label="Vídeos gerados", interactive=False, wrap=True)
            btn_atualizar.click(_listar_videos, outputs=[tabela_videos])
            demo.load(_listar_videos, outputs=[tabela_videos])
            demo.load(_mostrar_link_share, outputs=[share_link])

if __name__ == "__main__":
    demo.queue(max_size=3)
    if MODO_SHARE:
        print("Modo --share: criando um link público temporário (gradio.live)...")
        print("ATENÇÃO: o link é público — qualquer pessoa com o link abre "
              "o app. Feche o app para derrubar o link.")
    demo.launch(server_name="127.0.0.1", server_port=7860, share=MODO_SHARE)
    if MODO_SHARE:
        print(f"Link público: {getattr(demo, 'share_url', None)}")
