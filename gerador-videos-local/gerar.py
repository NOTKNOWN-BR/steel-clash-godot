#!/usr/bin/env python3
"""
gerar.py — Gera um vídeo pela linha de comando (sem abrir a interface web).

Exemplos:
  python gerar.py --prompt "A história de Davi e Golias, contada de forma descontraída"
  python gerar.py --prompt "Motivação para não desistir" --duracao 5 --formato horizontal --voz masculina
  python gerar.py --prompt "como fazer bolo de chocolate" --duracao 2 --tipo tutorial
  python gerar.py --prompt "uma casa abandonada" --tipo terror --duracao 2
  python gerar.py --prompt "propaganda do meu curso de inglês" --tipo propaganda --duracao 1
  python gerar.py --prompt "história longa para dormir" --duracao 60 --tipo historia
  python gerar.py --molde "Histórias Reais em 3D" --prompt "história real que parece mentira: a mulher que caiu de 10.160 metros sem paraquedas e sobreviveu"
    # molde pronto de 10 minutos: tipo, estilo, duração, voz, formato e 3D vêm do molde
    # vídeos longos (até 60 min) levam bastante tempo na CPU; deixe rodando
  python gerar.py --cacada "histórias bíblicas animadas"
    # caça de ideias: outlier medido (views ÷ mediana dos recentes do canal)
  python gerar.py --cacada "GTA 6 cortes" --ordenar views --quantidade 20
  python gerar.py --aprender-estilo "referencia.mp4" --nome-perfil "Canal X"
    # aprende o estilo visual (paleta, cor, ritmo, legenda) da referência
  python gerar.py --aprender-estilo "https://www.youtube.com/watch?v=..." --nome-perfil "Canal X"
  python gerar.py --listar-perfis
  python gerar.py --prompt "A história de Davi" --estilo perfil:canal-x
  python gerar.py --painel
    # painel multi-canal: resumo comparativo (última coleta + variação)
  python gerar.py --painel-cadastrar "LK6 CORTES|YouTube|@LK6Cortes"
  python gerar.py --painel-coletar
    # coleta pública do YouTube (sem login) dos canais cadastrados
  python gerar.py --painel-importar metricas.csv
    # importa CSV em português (modelo: modelo-painel.csv)
"""

import argparse
import json
import os
import sys

# Mesmo fix de proxy do app.py (ver comentário lá).
for _var in ("no_proxy", "NO_PROXY"):
    _val = os.environ.get(_var)
    if _val and "[" in _val:
        os.environ[_var] = _val.replace("[", "").replace("]", "")

from gerador import moldes as mod_moldes
from gerador.estilos import ESTILOS
from gerador.pipeline import gerar_video
from gerador.roteiro import TIPOS

TIPOS_VALIDOS = [chave for chave, _ in TIPOS if chave != "auto"]
ESTILOS_VALIDOS = list(ESTILOS.keys())


def main():
    parser = argparse.ArgumentParser(description="Gerador de vídeos local e gratuito")
    parser.add_argument("--prompt", default=None,
                        help="Tema do vídeo (obrigatório para gerar; "
                             "dispensável com --cacada)")
    parser.add_argument("--cacada", default=None, metavar="NICHO",
                        help="Caça de ideias no YouTube: lista os vídeos "
                             "do nicho com o outlier medido "
                             "(views ÷ mediana dos recentes do canal; "
                             "🔥 = 3× ou mais) e não gera vídeo")
    parser.add_argument("--ordenar", choices=["outlier", "views"],
                        default="outlier",
                        help="Ordenação da caçada: outlier = maior "
                             "multiplicador primeiro (padrão); "
                             "views = mais views primeiro")
    parser.add_argument("--quantidade", type=int, default=15,
                        help="Quantos vídeos buscar na caçada (padrão: 15)")
    parser.add_argument("--tipo", choices=TIPOS_VALIDOS, default=None,
                        help="Tipo do vídeo (padrão: detecta pelo prompt)")
    parser.add_argument("--molde", default=None,
                        help="Nome de um molde salvo em moldes.json")
    parser.add_argument("--aprender-estilo", default=None,
                        metavar="ARQUIVO_OU_URL",
                        help="Aprende o estilo visual de um vídeo de "
                             "referência (arquivo local ou URL; de URL "
                             "baixa só pra medir e apaga) e salva como "
                             "perfil reutilizável. Não gera vídeo")
    parser.add_argument("--nome-perfil", default=None,
                        help="Nome do perfil aprendido (com "
                             "--aprender-estilo), ex.: \"Canal X\"")
    parser.add_argument("--listar-perfis", action="store_true",
                        help="Lista os perfis de estilo aprendidos")
    parser.add_argument("--painel", action="store_true",
                        help="Painel multi-canal: mostra o resumo "
                             "comparativo (última coleta de cada canal "
                             "+ variação) e não gera vídeo")
    parser.add_argument("--painel-coletar", action="store_true",
                        help="Coleta pública do YouTube (sem login) de "
                             "todos os canais do YouTube cadastrados "
                             "no painel e mostra o resumo")
    parser.add_argument("--painel-importar", default=None,
                        metavar="ARQUIVO.csv",
                        help="Importa métricas de um CSV em português "
                             "(modelo: modelo-painel.csv; só totais, "
                             "nunca dado de comprador) e mostra o resumo")
    parser.add_argument("--painel-cadastrar", default=None,
                        metavar='"Nome|Plataforma|link"',
                        help="Cadastra um canal no painel, ex.: "
                             "--painel-cadastrar "
                             "\"LK6 CORTES|YouTube|@LK6Cortes\"")
    parser.add_argument("--painel-remover", default=None,
                        metavar='"Nome|Plataforma"',
                        help="Remove um canal (e o histórico dele) "
                             "do painel")
    parser.add_argument("--painel-ordenar",
                        choices=["seguidores", "views", "variacao",
                                 "nome"],
                        default="seguidores",
                        help="Ordenação do resumo do painel "
                             "(padrão: seguidores)")
    parser.add_argument("--estilo", default=None,
                        help="Estilo de edição: " +
                             ", ".join(ESTILOS_VALIDOS) +
                             " ou perfil:<nome> aprendido")
    parser.add_argument("--duracao", type=float, default=None,
                        help="Duração alvo em minutos (1 a 60; vídeos de 1 h "
                             "levam bastante tempo na CPU)")
    parser.add_argument("--idioma", choices=["pt-BR", "en", "es", "fr", "de",
                                             "it"], default="pt-BR",
                        help="Idioma do vídeo: roteiro, narração e legendas "
                             "(padrão: pt-BR; en/es completos, fr/de/it básicos)")
    parser.add_argument("--modelar-url", default=None,
                        help="URL de um vídeo do YouTube para modelar: extrai "
                             "a estrutura e gera um roteiro novo com texto "
                             "original (nunca copia a transcrição)")
    parser.add_argument("--motor", choices=["auto", "edge-tts", "kokoro",
                                            "elevenlabs", "clonada", "piper"],
                        default="kokoro",
                        help="Motor de voz (padrão: kokoro = voz natural local; "
                             "kokoro = vozes grátis locais sem limite, "
                             "precisa do INSTALAR-VOZES-GRATIS.bat; "
                             "clonada = voz clonada Qwen3-TTS, precisa de "
                             "--amostra ou da amostra padrão)")
    parser.add_argument("--elevenlabs-key", default=None,
                        help="Chave da API ElevenLabs (só com --motor elevenlabs)")
    parser.add_argument("--elevenlabs-voz", default=None,
                        help="ID da voz ElevenLabs (padrão: Rachel/Adam)")
    parser.add_argument("--amostra", default=None,
                        help="Áudio de amostra (6-30 s) para o motor clonada "
                             "(padrão: a amostra aprovada do usuário)")
    parser.add_argument("--kokoro-voz", default=None,
                        help="Voz do Kokoro pelo nome do seletor (ex.: "
                             "'Dora — feminina, português (pf_dora)'); "
                             "padrão: automática pelo idioma e gênero")
    parser.add_argument("--kokoro-velocidade", type=float, default=None,
                        help="Velocidade da voz Kokoro (0.7 a 1.3; "
                             "padrão: 1.0 = normal)")
    parser.add_argument("--formato", choices=["vertical", "horizontal"],
                        default=None)
    parser.add_argument("--voz", choices=["feminina", "masculina"],
                        default=None)
    parser.add_argument("--modo", choices=["3d", "2d"], default=None,
                        help="3d = animação 3D livre de verdade (Godot, "
                             "padrão); 2d = desenho flat chibi")
    parser.add_argument("--sem-animacao", action="store_true",
                        help="Desliga a animação de verdade e volta à cena "
                             "ilustrada com zoom/pan (Ken Burns)")
    parser.add_argument("--sem-musica", action="store_true")
    parser.add_argument("--sem-legendas", action="store_true")
    parser.add_argument("--saida", default="saida",
                        help="Pasta de saída (padrão: saida/)")
    args = parser.parse_args()

    # Caça de ideias: só lista outliers medidos, não gera vídeo.
    if args.cacada:
        from gerador import ideias as mod_ideias
        ideias, erro = mod_ideias.buscar_ideias(
            args.cacada, max_resultados=args.quantidade,
            ordenar=args.ordenar)
        if erro:
            print(erro)
            return 1
        print(f"Caçada: {args.cacada!r} — {len(ideias)} vídeos, "
              f"{sum(1 for i in ideias if i['outlier'])} outliers 🔥 "
              f"(ordenado por {args.ordenar})")
        for pos, ideia in enumerate(ideias, 1):
            marca = "🔥 " if ideia["outlier"] else "   "
            print(f"\n{pos}. {marca}"
                  f"{mod_ideias.formatar_multiplicador(ideia['multiplicador'])}"
                  f"  {ideia['titulo']}")
            print(f"   Canal: {ideia['canal']} "
                  f"({mod_ideias.formatar_views(ideia['inscritos'])} inscritos) | "
                  f"Views: {mod_ideias.formatar_views(ideia['views'])} | "
                  f"Duração: {mod_ideias.formatar_duracao(ideia['duracao_seg'])} | "
                  f"Idade: {mod_ideias.formatar_idade(ideia['idade_dias'])}")
            print(f"   Base: {ideia['base']}")
            print(f"   {ideia['link']}")
        return 0

    # Aprender/listar estilo visual: só mede e salva perfil, não gera.
    if args.aprender_estilo or args.listar_perfis:
        from gerador import estilo_visual as mod_ev
        if args.listar_perfis:
            perfis = mod_ev.listar_perfis()
            if not perfis:
                print("Nenhum perfil aprendido ainda. Aprenda com: "
                      "python gerar.py --aprender-estilo referencia.mp4 "
                      "--nome-perfil \"Canal X\"")
                return 0
            for perfil in perfis:
                print(f"- perfil:{perfil.get('slug')}  "
                      f"({perfil.get('nome')}, fonte: "
                      f"{perfil.get('fonte')})")
            return 0
        if not args.nome_perfil:
            parser.error("--aprender-estilo precisa de --nome-perfil")
        if args.aprender_estilo.lower().startswith(("http://", "https://")):
            perfil, erro = mod_ev.aprender_de_url(
                args.aprender_estilo, args.nome_perfil)
        else:
            perfil, erro = mod_ev.aprender_de_arquivo(
                args.aprender_estilo, args.nome_perfil)
        if erro:
            print(erro)
            return 1
        print(mod_ev.resumo_perfil(perfil))
        return 0

    # Painel multi-canal: resumo/coletar/importar/cadastrar, sem gerar.
    if (args.painel or args.painel_coletar or args.painel_importar
            or args.painel_cadastrar or args.painel_remover):
        from gerador import painel as mod_painel
        try:
            if args.painel_cadastrar:
                partes = [p.strip() for p in
                          args.painel_cadastrar.split("|")]
                if len(partes) < 2 or not partes[0] or not partes[1]:
                    parser.error(
                        "--painel-cadastrar precisa do formato "
                        "\"Nome|Plataforma|link\", ex.: "
                        "\"LK6 CORTES|YouTube|@LK6Cortes\"")
                canal, criado = mod_painel.cadastrar_canal(
                    partes[0], partes[1],
                    partes[2] if len(partes) > 2 else "")
                print(f"Canal '{canal['nome']}' "
                      f"({canal['plataforma']}) "
                      + ("cadastrado." if criado
                         else "já estava cadastrado (não duplicou)."))
            if args.painel_remover:
                partes = [p.strip() for p in
                          args.painel_remover.split("|")]
                if len(partes) < 2 or not partes[0] or not partes[1]:
                    parser.error(
                        "--painel-remover precisa do formato "
                        "\"Nome|Plataforma\"")
                if mod_painel.remover_canal(partes[0], partes[1]):
                    print(f"Canal '{partes[0]}' ({partes[1]}) "
                          "removido, com o histórico dele.")
                else:
                    print(f"Canal '{partes[0]}' ({partes[1]}) não "
                          "estava cadastrado.")
            if args.painel_importar:
                relatorio = mod_painel.importar_csv_arquivo(
                    args.painel_importar)
                print(mod_painel.texto_relatorio_importacao(relatorio))
            if args.painel_coletar:
                coletas, erros = mod_painel.coletar_todos_youtube()
                if coletas:
                    print(f"Coleta do YouTube concluída: "
                          f"{len(coletas)} canal(is) atualizado(s) — "
                          + ", ".join(c["canal"] for c in coletas)
                          + ".")
                elif not erros:
                    print("Nenhum canal do YouTube cadastrado para "
                          "coletar.")
                for erro in erros:
                    print(erro)
                if erros and not coletas:
                    print(mod_painel.texto_resumo(
                        ordenar=args.painel_ordenar))
                    return 1
            print(mod_painel.texto_resumo(ordenar=args.painel_ordenar))
            return 0
        except mod_painel.PainelErro as e:
            print(e)
            return 1

    if not args.prompt:
        parser.error("--prompt é obrigatório para gerar vídeo "
                     "(ou use --cacada NICHO para caçar ideias)")

    molde = None
    if args.molde:
        molde = mod_moldes.obter_molde(args.molde)
        if not molde:
            print(f"Molde '{args.molde}' não encontrado em moldes.json. "
                  f"Moldes: {', '.join(mod_moldes.nomes_moldes())}")
            return 1

    # Molde como padrão do canal, só onde a linha de comando não escolheu:
    # a escolha explícita sempre vence; o molde contribui com nicho/tom/CTA.
    tipo_cli = args.tipo or (molde.get("tipo") if molde else None) or "auto"
    estilo_cli = args.estilo or (molde.get("estilo") if molde else None)
    # Validação manual (sem choices=, pra aceitar perfil:<nome>): typo
    # continua sendo erro claro, nunca cai silencioso no padrão.
    if estilo_cli and estilo_cli not in ESTILOS_VALIDOS:
        if str(estilo_cli).startswith("perfil:"):
            from gerador import estilo_visual as mod_ev
            resolvido = mod_ev.obter_perfil(str(estilo_cli)[len("perfil:"):])
            if resolvido is None:
                nomes = ", ".join(
                    f"perfil:{p.get('slug')}"
                    for p in mod_ev.listar_perfis()) or "(nenhum)"
                parser.error(
                    f"perfil de estilo não encontrado: {estilo_cli}. "
                    f"Perfis aprendidos: {nomes}")
            estilo_cli = resolvido
        else:
            parser.error(
                f"--estilo inválido: {estilo_cli}. Use um de: "
                f"{', '.join(ESTILOS_VALIDOS)} ou perfil:<nome>")
    # Molde pronto (ex.: Histórias Reais em 3D = 10 min): duração, voz,
    # formato, modo e velocidade vêm do molde quando a linha de comando
    # não escolheu. Escolha explícita sempre vence.
    duracao_cli = args.duracao
    if duracao_cli is None:
        duracao_cli = (molde.get("duracao_min") if molde else None) or 3.0
    if not 0.1 <= duracao_cli <= 60:
        parser.error("--duracao precisa estar entre 0.1 e 60 minutos")
    formato_cli = args.formato or (molde.get("formato") if molde else None) or "vertical"
    voz_cli = args.voz or (molde.get("voz") if molde else None) or "feminina"
    modo_cli = args.modo or (molde.get("modo_animacao") if molde else None) or "3d"
    velocidade_cli = args.kokoro_velocidade
    if velocidade_cli is None:
        velocidade_cli = (molde.get("kokoro_velocidade") if molde else None) or 1.0

    # Modelar um vídeo do YouTube: estrutura do original, texto novo.
    roteiro_pronto = None
    if args.modelar_url:
        from gerador import modelar as mod_modelar
        info = mod_modelar.buscar_video(args.modelar_url)
        estrutura = mod_modelar.extrair_estrutura(
            info.get("titulo", ""), info.get("descricao", ""),
            info.get("transcricao", ""), info.get("duracao_seg"))
        roteiro_pronto = mod_modelar.roteiro_modelado(
            estrutura, args.prompt, tipo=tipo_cli,
            duracao_min=duracao_cli)
        print(f"Modelado de: {info.get('titulo', '')} ({info.get('canal', '')})")
        blocos_txt = ", ".join(
            b.get("bloco", "") for b in (estrutura.get("blocos", []) or []))
        print(f"Estrutura: {blocos_txt}")

    resultado = gerar_video(
        prompt=args.prompt,
        duracao_min=duracao_cli,
        formato=formato_cli,
        voz=voz_cli,
        com_musica=(not args.sem_musica) and (molde.get("com_musica", True) if molde else True),
        com_legendas=(not args.sem_legendas) and (molde.get("com_legendas", True) if molde else True),
        pasta_saida=args.saida,
        tipo=tipo_cli,
        estilo=estilo_cli,
        molde=molde,
        motor_narracao=args.motor,
        elevenlabs_api_key=args.elevenlabs_key,
        elevenlabs_voice_id=args.elevenlabs_voz,
        idioma=args.idioma,
        roteiro_pronto=roteiro_pronto,
        amostra_voz=args.amostra,
        kokoro_voz=args.kokoro_voz,
        kokoro_velocidade=velocidade_cli,
        animacao=not args.sem_animacao, modo_animacao=modo_cli,
    )
    print("\n===== VÍDEO PRONTO =====")
    print(json.dumps(resultado, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
