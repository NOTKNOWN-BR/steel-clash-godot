"""
gerador/pipeline.py — Orquestra a geração completa do vídeo.

Fluxo:
  prompt -> roteiro (templates ou Ollama local)
         -> imagem de cada cena (PIL, sem internet/GPU)
         -> narração de cada cena (edge-tts, com fallback offline)
         -> música de fundo (pad gerado ou mp3 CC0 em assets/musica)
         -> legendas ASS em blocos + efeitos sonoros procedurais
         -> montagem com ffmpeg (animação 2D de verdade ou Ken Burns,
            + áudio + música + legendas)

`gerar_video()` devolve um dict com o caminho do mp4, título, duração
real, resolução e um resumo do que aconteceu em cada etapa.
"""

import os
import re
import shutil
import time

from . import biblioteca as mod_biblioteca
from . import estilos as mod_estilos
from . import imagens as mod_imagens
from . import moldes as mod_moldes
from . import montagem as mod_montagem
from . import efeitos as mod_efeitos
from . import musica as mod_musica
from . import narracao as mod_narracao
from . import roteiro as mod_roteiro
from . import seo as mod_seo
from . import thumbnail as mod_thumbnail

FORMATOS = {
    "vertical": (720, 1280),
    "horizontal": (1280, 720),
}

GAP_ENTRE_CENAS = 0.5  # pausa em segundos entre as cenas


def _slug(texto: str) -> str:
    texto = re.sub(r"[^\w\s-]", "", texto.lower())
    texto = re.sub(r"[\s_-]+", "-", texto).strip("-")
    return texto[:40] or "video"


def gerar_video(prompt: str, duracao_min: float = 3.0, formato: str = "vertical",
                voz: str = "feminina", com_musica: bool = True,
                com_legendas: bool = True, pasta_saida: str = "saida",
                progresso=None, tipo: str = "auto", estilo: str = None,
                molde: dict | None = None, motor_narracao: str = "kokoro",
                elevenlabs_api_key: str = None, elevenlabs_voice_id: str = None,
                idioma: str = "pt-BR", roteiro_pronto: dict | None = None,
                amostra_voz: str = None, kokoro_voz: str = None,
                kokoro_velocidade: float = 1.0, animacao: bool = True,
                modo_animacao: str = "3d"):
    """
    Gera um vídeo completo a partir do prompt.
    `tipo`: "auto" (detecta pelo prompt) ou um tipo de roteiro.TIPOS
    (ex.: "terror", "tutorial", "propaganda"). Orienta roteiro, imagens
    e ritmo da narração.
    `estilo`: chave de gerador.estilos (ex.: "cinema", "dinamico", "terror").
    Se None, usa o estilo do molde ou o padrão.
    `molde`: dict de gerador.moldes — contribui com nicho/tom/CTA (SEO),
    estilo da thumbnail e o nome no registro; nunca sobrescreve tipo,
    estilo, voz, formato, música ou legendas escolhidos.
    `motor_narracao`: "kokoro" (padrão natural local; sem instalar, cai
    para Edge-TTS), "auto" (Kokoro se instalado → Edge-TTS → Piper),
    "edge-tts",
    "piper", "kokoro" (vozes grátis locais, sem chave e sem limite;
    se não estiver instalado, cai para o Edge-TTS e o motivo fica em
    gerador.narracao.ULTIMO_ERRO_KOKORO), "elevenlabs" (opcional,
    precisa de `elevenlabs_api_key`
    e `elevenlabs_voice_id`; sem chave ou se falhar, cai para o Edge-TTS
    e o motivo fica em gerador.narracao.ULTIMO_ERRO_ELEVENLABS) ou
    "clonada" (voz clonada, Qwen3-TTS local; precisa de `amostra_voz` ou
    da amostra padrão do usuário; se falhar, cai para o Edge-TTS e o
    motivo fica em gerador.narracao.ULTIMO_ERRO_CLONAGEM).
    `amostra_voz`: caminho do áudio de referência (6-30 s) para o motor
    "clonada". Se None, usa a amostra padrão (a voz aprovada do usuário,
    quando existir).
    `idioma`: pt-BR, en, es, fr, de ou it — muda o idioma do roteiro, a
    voz da narração (Edge-TTS) e o idioma das legendas.
    `roteiro_pronto`: dict de roteiro já pronto (ex.: modelado de um vídeo
    do YouTube) com titulo/cenas/tipo — quando informado, o passo do
    roteiro é pulado e ele é usado direto.
    `animacao`: True (padrão) = personagem articulado e fundo animados
    de verdade em cada cena; False = cena ilustrada com zoom/pan
    (Ken Burns), como nas versões anteriores. Se uma cena animada
    falhar, ela cai para a ilustrada sem quebrar o vídeo.
    progresso(fracao 0..1, mensagem) é chamado ao longo das etapas.
    Devolve também thumbnail e arquivo de SEO, e registra o vídeo na
    biblioteca (videos.json).
    """
    # O molde NÃO sobrescreve as escolhas de quem chamou: ele contribui só
    # com nicho/tom/CTA (SEO), estilo da thumbnail e o nome no registro.
    # Tipo, estilo, voz, formato, música e legendas são sempre os valores
    # passados por quem chamou (tela ou CLI). Antes, o molde sobrescrevia
    # tudo em silêncio — ex.: pedir Bíblica/Cartoon/horizontal/feminina
    # com o molde "Canal Dark" saía explicação/Dinâmico/vertical/masculina.
    molde = molde or {}
    if isinstance(estilo, dict):
        # Perfil aprendido já resolvido na borda (tela/CLI) via
        # gerador.estilo_visual.obter_perfil — mesmo formato dos fixos.
        estilo_cfg = dict(estilo)
        estilo_cfg.setdefault("chave", "perfil:sem-nome")
        estilo_cfg.setdefault("nome", estilo_cfg["chave"])
    else:
        estilo_cfg = mod_estilos.obter_estilo(
            estilo or mod_estilos.ESTILO_PADRAO)
    def avisar(fracao, mensagem):
        print(f"[{fracao * 100:5.1f}%] {mensagem}")
        if progresso:
            progresso(fracao, mensagem)

    largura, altura = FORMATOS.get(formato, FORMATOS["vertical"])
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pasta_saida = os.path.abspath(pasta_saida) if os.path.isabs(pasta_saida) \
        else os.path.join(base, pasta_saida)
    os.makedirs(pasta_saida, exist_ok=True)

    carimbo = time.strftime("%Y%m%d-%H%M%S")
    trabalho = os.path.join(pasta_saida, f"_trabalho_{carimbo}")
    os.makedirs(os.path.join(trabalho, "imagens"), exist_ok=True)
    os.makedirs(os.path.join(trabalho, "audios"), exist_ok=True)

    # 1) Roteiro ------------------------------------------------------------
    avisar(0.03, "Escrevendo o roteiro...")
    if roteiro_pronto and roteiro_pronto.get("cenas"):
        roteiro = roteiro_pronto
        roteiro.setdefault("fonte", "modelado")
        print(f"  Roteiro pronto recebido (modelado): {len(roteiro['cenas'])} cenas")
    else:
        roteiro = mod_roteiro.gerar_roteiro(prompt, duracao_min, tipo=tipo,
                                            idioma=idioma)
    cenas = roteiro["cenas"]
    titulo = roteiro["titulo"]
    tipo_video = roteiro["tipo"]
    # O ritmo da narração vem do estilo de edição (ex.: terror lento);
    # sem estilo específico, usa o ritmo do tipo do vídeo.
    ritmo = estilo_cfg.get("ritmo_narracao") or mod_narracao.RITMO_POR_TIPO.get(
        tipo_video, mod_narracao.RITMO_PADRAO)
    print(f"  Título: {titulo} | tipo: {tipo_video} | estilo: {estilo_cfg['chave']} | "
          f"fonte: {roteiro['fonte']} | {len(cenas)} cenas | ritmo: {ritmo}")

    # 2) Imagens ------------------------------------------------------------
    # A imagem de cada cena continua sendo gerada: ela é a thumbnail, o
    # fallback se a animação falhar e o visual do modo sem animação.
    # Cache: cenas repetidas reaproveitam a imagem já gerada.
    avisar(0.08, f"Gerando {len(cenas)} imagens de cena...")
    cache_img = {}
    caminhos_img = []
    for i, cena in enumerate(cenas):
        chave = (cena["visual"], tipo_video,
                 tuple(estilo_cfg.get("paleta") or ()))
        if chave in cache_img:
            caminhos_img.append(cache_img[chave])
            avisar(0.08 + 0.17 * (i + 1) / len(cenas),
                   f"Imagem {i + 1}/{len(cenas)} reaproveitada")
            continue
        caminho = os.path.join(trabalho, "imagens", f"cena_{i:03d}.png")
        mod_imagens.gerar_imagem(cena["visual"], largura, altura, caminho,
                                 seed=i, tipo=tipo_video,
                                 paleta=estilo_cfg.get("paleta"))
        cache_img[chave] = caminho
        caminhos_img.append(caminho)
        avisar(0.08 + 0.17 * (i + 1) / len(cenas), f"Imagem {i + 1}/{len(cenas)} pronta")

    # 3) Narração -----------------------------------------------------------
    avisar(0.25, f"Narrando {len(cenas)} cenas (voz {voz}, ritmo {ritmo})...")
    caminhos_audio = []
    duracoes = []
    motores = set()
    # Cache de narração: em vídeos longos os templates repetem cenas; o
    # mesmo texto com a mesma voz/motor reaproveita o áudio já gerado em
    # vez de sintetizar de novo (economiza muito tempo e cota).
    cache_audio = {}
    for i, cena in enumerate(cenas):
        caminho = os.path.join(trabalho, "audios", f"cena_{i:03d}")
        chave_audio = (cena["texto"], voz, ritmo, motor_narracao, idioma,
                       elevenlabs_voice_id, amostra_voz, kokoro_voz,
                       kokoro_velocidade)
        if chave_audio in cache_audio:
            caminho_cache, dur, motor = cache_audio[chave_audio]
            ext = os.path.splitext(caminho_cache)[1]
            caminho = caminho + ext
            shutil.copyfile(caminho_cache, caminho)
            motores.add(motor)
            caminhos_audio.append(caminho)
            duracoes.append(dur + GAP_ENTRE_CENAS)
            avisar(0.25 + 0.35 * (i + 1) / len(cenas),
                   f"Narração {i + 1}/{len(cenas)} reaproveitada ({motor}, {dur:.1f}s)")
            continue
        caminho, dur, motor = mod_narracao.sintetizar(
            cena["texto"], caminho, voz, ritmo=ritmo,
            motor=motor_narracao,
            elevenlabs_api_key=elevenlabs_api_key,
            elevenlabs_voice_id=elevenlabs_voice_id,
            idioma=idioma, amostra_voz=amostra_voz,
            kokoro_voz=kokoro_voz, kokoro_velocidade=kokoro_velocidade)
        cache_audio[chave_audio] = (caminho, dur, motor)
        motores.add(motor)
        caminhos_audio.append(caminho)
        duracoes.append(dur + GAP_ENTRE_CENAS)
        avisar(0.25 + 0.35 * (i + 1) / len(cenas),
               f"Narração {i + 1}/{len(cenas)} pronta ({motor}, {dur:.1f}s)")

    duracao_total = sum(duracoes)
    print(f"  Duração estimada do vídeo: {duracao_total:.1f}s "
          f"({duracao_total / 60:.1f} min)")

    # 4) Música -------------------------------------------------------------
    musica_path = None
    if com_musica:
        avisar(0.62, "Preparando a música de fundo...")
        musica_path = mod_musica.preparar_musica(
            duracao_total, os.path.join(trabalho, "musica_fundo.wav"))
        avisar(0.66, "Música pronta" if musica_path else "Sem música de fundo")

    # 4b) Efeitos sonoros procedurais sincronizados com as cenas ----------
    efeitos_path = None
    try:
        efeitos_path = mod_efeitos.gerar_efeitos(
            cenas, duracoes, os.path.join(trabalho, "efeitos.wav"))
        if efeitos_path:
            avisar(0.665, "Efeitos sonoros prontos (moedas, mar, tempestade...)")
    except Exception as e:
        print(f"  [efeitos] falhou ({e}); seguindo sem efeitos")

    # 5) Legendas -----------------------------------------------------------
    srt_path = None
    if com_legendas:
        avisar(0.67, "Gerando legendas...")
        srt_path = mod_montagem.gerar_ass(
            cenas, duracoes, os.path.join(trabalho, "legendas.ass"),
            largura=largura, altura=altura, gap=GAP_ENTRE_CENAS,
            estilo=estilo_cfg)

    # 6) Montagem -----------------------------------------------------------
    avisar(0.70, "Animando e montando o vídeo (ffmpeg)..." if animacao
           else "Montando o vídeo (ffmpeg)...")
    nome_arquivo = f"{carimbo}-{_slug(titulo)}.mp4"
    saida = os.path.join(pasta_saida, nome_arquivo)
    mod_montagem.montar_video(
        cenas, caminhos_img, caminhos_audio, duracoes,
        musica_path, srt_path, saida, largura, altura,
        com_legendas=com_legendas, estilo=estilo_cfg,
        animacao=animacao, tipo_video=tipo_video, progresso=avisar,
        efeitos_path=efeitos_path, modo_animacao=modo_animacao,
    )
    stats_animacao = dict(mod_montagem.ULTIMAS_ESTATISTICAS)

    # 7) Thumbnail + SEO + registro na biblioteca ---------------------------
    avisar(0.93, "Gerando thumbnail e SEO...")
    base_nome = os.path.splitext(saida)[0]
    caminho_thumb = base_nome + "_thumb.jpg"
    imagem_meio = (caminhos_img[0] if tipo_video == "historia_real"
                   else caminhos_img[len(caminhos_img) // 2])
    try:
        mod_thumbnail.gerar_thumbnail(
            titulo, imagem_meio,
            molde.get("estilo_thumbnail") or estilo_cfg["chave"], caminho_thumb)
    except Exception as e:
        print(f"  [thumbnail] falhou: {e}")
        caminho_thumb = None
    dados_seo = mod_seo.gerar_seo(roteiro, prompt, molde if molde else None)
    caminho_seo = base_nome + "_seo.txt"
    with open(caminho_seo, "w", encoding="utf-8") as f:
        f.write(mod_seo.texto_seo(dados_seo))
    try:
        mod_biblioteca.registrar_video({
            "titulo": titulo,
            "data": time.strftime("%Y-%m-%d %H:%M"),
            "duracao_seg": round(duracao_total, 1),
            "formato": f"{largura}x{altura}",
            "tipo": tipo_video,
            "idioma": idioma,
            "molde": molde.get("nome", "") if molde else "",
            "estilo": estilo_cfg["chave"],
            "animacao": stats_animacao.get("animacao", False),
            "arquivo": saida,
            "thumbnail": caminho_thumb or "",
            "seo": caminho_seo,
        })
    except Exception as e:
        print(f"  [biblioteca] não registrou o vídeo: {e}")
    avisar(1.0, "Vídeo pronto!")

    return {
        "saida": saida,
        "titulo": titulo,
        "tipo": tipo_video,
        "idioma": idioma,
        "estilo": estilo_cfg["chave"],
        "molde": molde.get("nome", "") if molde else "",
        "fonte_roteiro": roteiro["fonte"],
        "n_cenas": len(cenas),
        "duracao_seg": round(duracao_total, 1),
        "resolucao": f"{largura}x{altura}",
        "motores_narracao": sorted(motores),
        "animacao": stats_animacao.get("animacao", False),
        "cenas_animadas": stats_animacao.get("cenas_animadas", 0),
        "cenas_fallback_animacao": stats_animacao.get("cenas_fallback", 0),
        "cenas_3d": stats_animacao.get("cenas_3d", 0),
        "modo_animacao": stats_animacao.get("modo", "2d"),
        "thumbnail": caminho_thumb,
        "seo": caminho_seo,
        "srt": srt_path,
        "duracoes_cenas": [round(d, 3) for d in duracoes],
        "titulos_seo": dados_seo["titulos"],
        "trabalho": trabalho,
    }
