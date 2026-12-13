"""
gerador/estilos.py — Estilos de edição do vídeo.

Cada estilo muda o visual do vídeo: cores das legendas, tipografia,
filtros de cor, ritmo dos cortes e paleta das imagens. O estilo vem do
molde do canal ou do campo "Estilo" da interface.

Estilos disponíveis:
- dinamico: cortes rápidos (cada cena vira 2 cortes), texto grande
- minimalista: texto pequeno e discreto, cores suaves
- cinema: tons quentes, vinheta, barras de cinema (só no horizontal)
- cartoon: cores saturadas, contorno grosso nas legendas
- terror: escuro, vermelho, ritmo lento
- retro: paleta limitada, aspecto granulado/pixelado
- 3d: gradientes fortes, sombras, texto grande com sombra
"""

ESTILOS = {
    "flat": {
        "nome": "Flat Chibi (contorno grosso)",
        "descricao": "Animação 2D flat, cores chapadas e legenda grande em blocos.",
        "legenda": {"fonte": "DejaVu Sans", "tamanho": 40, "cor": "FFFFFF",
                    "contorno": "FF000000", "borda": 6, "sombra": 0},
        "filtro_video": "eq=saturation=1.02:contrast=1.01",
        "cortes_rapidos": False,
        "paleta": "comedia",
        "ritmo_narracao": "+0%",
    },
    "dinamico": {
        "nome": "Dinâmico",
        "descricao": "Cortes rápidos, texto grande — ideal para Shorts/Reels.",
        "legenda": {"fonte": "DejaVu Sans", "tamanho": 36, "cor": "00FFFF",
                    "contorno": "80000000", "borda": 2, "sombra": 1},
        "filtro_video": "eq=saturation=1.25:contrast=1.08",
        "cortes_rapidos": True,
        "paleta": "comedia",
        "ritmo_narracao": "+5%",
    },
    "minimalista": {
        "nome": "Minimalista",
        "descricao": "Texto pequeno e discreto, cores suaves e limpas.",
        "legenda": {"fonte": "DejaVu Sans", "tamanho": 22, "cor": "FFFFFF",
                    "contorno": "80000000", "borda": 1, "sombra": 0},
        "filtro_video": "eq=saturation=0.9:contrast=1.0",
        "cortes_rapidos": False,
        "paleta": "tutorial",
        "ritmo_narracao": "-5%",
    },
    "cinema": {
        "nome": "Cinema",
        "descricao": "Tons quentes, vinheta e barras de cinema (horizontal).",
        "legenda": {"fonte": "DejaVu Serif", "tamanho": 28, "cor": "FFFFFF",
                    "contorno": "80000000", "borda": 2, "sombra": 1},
        "filtro_video": ("eq=saturation=1.1:contrast=1.05,"
                         "colorbalance=rs=0.06:gs=-0.02:bs=-0.06,"
                         "vignette=PI/5"),
        "cortes_rapidos": False,
        "paleta": "por_do_sol",
        "ritmo_narracao": "-5%",
        "barras": True,
    },
    "cartoon": {
        "nome": "Cartoon",
        "descricao": "Cores saturadas e contorno grosso — visual de desenho.",
        "legenda": {"fonte": "DejaVu Sans", "tamanho": 34, "cor": "FFFFFF",
                    "contorno": "FF000000", "borda": 3, "sombra": 1},
        "filtro_video": "eq=saturation=1.7:contrast=1.12:brightness=0.03",
        "cortes_rapidos": False,
        "paleta": "comedia",
        "ritmo_narracao": "+0%",
    },
    "terror": {
        "nome": "Terror",
        "descricao": "Escuro, vermelho e ritmo lento — clima de suspense.",
        "legenda": {"fonte": "DejaVu Serif", "tamanho": 30, "cor": "0000FF",
                    "contorno": "FF000000", "borda": 2, "sombra": 1},
        "filtro_video": "eq=brightness=-0.08:saturation=0.7:contrast=1.12",
        "cortes_rapidos": False,
        "paleta": "terror",
        "ritmo_narracao": "-15%",
    },
    "retro": {
        "nome": "Retrô / Pixel",
        "descricao": "Paleta limitada, granulado e pixelado — clima retrô.",
        "legenda": {"fonte": "DejaVu Sans Mono", "tamanho": 28, "cor": "00FF00",
                    "contorno": "FF000000", "borda": 2, "sombra": 0},
        "filtro_video": "eq=saturation=0.8:contrast=1.05,noise=alls=12:allf=t",
        "cortes_rapidos": False,
        "paleta": "deserto",
        "ritmo_narracao": "-5%",
        "pixelado": True,
    },
    "3d": {
        "nome": "3D",
        "descricao": "Gradientes fortes, sombras e texto grande.",
        "legenda": {"fonte": "DejaVu Sans", "tamanho": 34, "cor": "FFFFFF",
                    "contorno": "FF000000", "borda": 2, "sombra": 2},
        "filtro_video": "eq=saturation=1.3:contrast=1.15:brightness=0.02",
        "cortes_rapidos": False,
        "paleta": "propaganda",
        "ritmo_narracao": "+0%",
    },
}

ESTILO_PADRAO = "flat"


def obter_estilo(chave: str) -> dict:
    """Devolve o estilo pedido ou o padrão, com a chave incluída."""
    estilo = dict(ESTILOS.get(chave, ESTILOS[ESTILO_PADRAO]))
    estilo["chave"] = chave if chave in ESTILOS else ESTILO_PADRAO
    return estilo


def opcoes_estilo():
    """Lista de (chave, nome) para a interface."""
    return [(chave, cfg["nome"]) for chave, cfg in ESTILOS.items()]


def filtro_barras(largura: int, altura: int) -> str:
    """Barras de cinema (2.35:1) mantendo a resolução de saída."""
    if largura >= altura:  # horizontal: barras em cima e embaixo
        interna = int(altura * 0.72)
        return (f"scale={largura}:{interna},"
                f"pad={largura}:{altura}:(ow-iw)/2:(oh-ih)/2:black")
    # vertical: barras nas laterais (mantém o 9:16 com faixa central)
    interna = int(largura * 0.82)
    return (f"scale={interna}:{altura},"
            f"pad={largura}:{altura}:(ow-iw)/2:(oh-ih)/2:black")


def filtro_pixelado(largura: int, altura: int) -> str:
    """Pixelização: reduz e amplia de volta com vizinho mais próximo."""
    pw, ph = max(64, largura // 4), max(64, altura // 4)
    return (f"scale={pw}:{ph}:flags=bilinear,"
            f"scale={largura}:{altura}:flags=neighbor")
