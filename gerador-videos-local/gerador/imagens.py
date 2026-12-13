"""
gerador/imagens.py — Gera a imagem de cada cena com PIL (sem internet, sem GPU).

A imagem é uma ilustração estilizada montada por camadas:
céu em gradiente + sol/lua + nuvens + montanhas/colinas + mar/deserto/campo
+ silhuetas simples (pessoa, árvore, ovelha, pedra, pássaros).

As palavras-chave da descrição visual escolhem a paleta e os elementos.
Nada aqui precisa de rede nem de placa de vídeo.

PONTO DE PLUGUE (imagens próprias ou difusão local):
- Se existir um arquivo em `assets/` com o nome de alguma palavra-chave da
  descrição (ex.: assets/mar.png, assets/deserto.jpg), ele é usado no lugar
  da imagem gerada (recortado/redimensionado para o formato do vídeo).
- No futuro, dá para plugar um gerador local por difusão aqui: basta trocar
  a função `gerar_imagem` para chamar o modelo e devolver o caminho da
  imagem gerada — o resto do pipeline não muda.
"""

import os
import random
import re
import unicodedata
from PIL import Image, ImageDraw, ImageFilter

ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")

# Paletas: (topo do céu, base do céu, cor do sol, cor do chão, cor das montanhas)
PALETAS = {
    "dia": ((70, 130, 200), (170, 215, 240), (255, 215, 90), (90, 140, 80), (60, 90, 120)),
    "por_do_sol": ((60, 40, 90), (240, 130, 60), (255, 190, 80), (70, 60, 60), (50, 35, 70)),
    "noite": ((8, 12, 35), (35, 50, 95), (230, 230, 210), (20, 30, 45), (15, 22, 45)),
    "amanhecer": ((90, 90, 160), (255, 190, 130), (255, 220, 140), (80, 100, 80), (70, 70, 110)),
    "deserto": ((120, 170, 215), (245, 210, 150), (255, 225, 130), (205, 160, 95), (170, 125, 80)),
    "mar": ((70, 130, 200), (175, 220, 245), (255, 215, 90), (25, 90, 140), (50, 80, 110)),
    "floresta": ((60, 110, 80), (170, 210, 160), (255, 230, 150), (35, 85, 50), (25, 60, 40)),
    "tempestade": ((40, 45, 65), (90, 95, 115), (200, 200, 190), (45, 55, 60), (35, 40, 55)),
    "neve": ((140, 170, 200), (225, 235, 245), (255, 245, 220), (210, 220, 235), (150, 170, 195)),
    # Paletas por tipo de vídeo (genérico, não só bíblico)
    "terror": ((8, 6, 16), (70, 14, 24), (230, 220, 200), (15, 12, 20), (12, 10, 22)),
    "tutorial": ((185, 220, 245), (245, 250, 255), (255, 215, 90), (225, 232, 238), (140, 170, 200)),
    "comedia": ((90, 160, 230), (255, 220, 120), (255, 230, 90), (90, 160, 90), (70, 110, 160)),
    "propaganda": ((55, 18, 90), (255, 140, 60), (255, 210, 90), (45, 30, 70), (40, 20, 70)),
    "explicacao": ((40, 90, 160), (180, 215, 240), (255, 220, 120), (90, 130, 170), (60, 90, 140)),
    "receita": ((120, 60, 30), (255, 190, 120), (255, 220, 130), (150, 95, 55), (120, 75, 45)),
    "noticia": ((10, 25, 60), (40, 80, 140), (230, 230, 210), (25, 40, 70), (18, 30, 60)),
    "gameplay": ((25, 5, 50), (120, 40, 180), (120, 255, 220), (30, 15, 55), (20, 10, 45)),
}

# Tipo de vídeo -> (paleta, elementos). Usado quando o roteiro informa o
# tipo; as palavras-chave da descrição ainda podem somar elementos.
_PALETAS_TIPO = {
    "terror": ("terror", ("lua", "nevoeiro", "casa", "montanhas")),
    "tutorial": ("tutorial", ("sol", "colinas", "livro")),
    "comedia": ("comedia", ("sol", "colinas", "passaros")),
    "propaganda": ("propaganda", ("sol", "megafone", "cidade")),
    "explicacao": ("explicacao", ("sol", "lampada", "livro")),
    "receita": ("receita", ("sol", "panela", "colinas")),
    "noticia": ("noticia", ("lua", "cidade")),
    "gameplay": ("gameplay", ("controle", "colinas")),
    "motivacional": ("amanhecer", ("sol", "montanhas", "passaros")),
    "biblica": ("dia", ("sol", "colinas", "passaros")),
    "historia": ("dia", ("sol", "colinas", "passaros")),
}

# palavra-chave -> (paleta, elementos)
_REGRAS = [
    (("noite", "lua", "estrelas", "trevas"), "noite", ("lua", "estrelas", "montanhas")),
    (("por do sol", "pôr do sol", "entardecer", "crepúsculo"), "por_do_sol", ("sol", "montanhas", "passaros")),
    (("amanhecer", "alvorada", "nascer do sol"), "amanhecer", ("sol", "montanhas", "passaros")),
    (("deserto", "areia", "duna", "camelo", "caravana"), "deserto", ("sol", "dunas", "camelo")),
    (("mar", "oceano", "praia", "onda", "navio", "peixe", "baleia"), "mar", ("sol", "mar", "barco")),
    (("floresta", "mata", "árvore", "arvore", "rio"), "floresta", ("sol", "arvores", "rio")),
    (("tempestade", "chuva", "relâmpago", "relampago", "trovão", "trovao"), "tempestade", ("nuvens", "chuva", "montanhas")),
    (("neve", "gelo", "inverno"), "neve", ("sol", "montanhas", "arvores")),
    (("montanha", "montanhas", "vale", "serra"), "dia", ("sol", "montanhas", "passaros")),
    (("campo", "pastor", "ovelha", "ovelhas", "rebanho", "fazenda"), "dia", ("sol", "colinas", "ovelhas")),
    (("cidade", "palácio", "palacio", "templo", "rua", "prédio", "predio"), "dia", ("sol", "cidade")),
    (("egito", "pirâmide", "piramide", "faraó", "farao"), "deserto", ("sol", "piramides", "camelo")),
    (("arca", "dilúvio", "diluvio"), "tempestade", ("nuvens", "chuva", "arca")),
    (("gigante", "guerreiro", "batalha", "exército", "exercito", "soldado"), "por_do_sol", ("sol", "montanhas", "guerreiro")),
    (("arco-íris", "arco-iris", "esperança", "esperanca", "paz"), "amanhecer", ("sol", "arcoiris", "colinas")),
    (("céu", "ceu", "luz", "anjo", "glória", "gloria"), "amanhecer", ("sol", "nuvens", "passaros")),
    (("fogo", "sarça", "sarca", "chama"), "noite", ("fogo", "montanhas")),
    (("pedra", "pedras", "riacho", "funda"), "dia", ("sol", "colinas", "pedras")),
    (("cova", "leões", "leoes", "leão", "leao"), "noite", ("lua", "montanhas", "leao")),
    (("sonho", "estrela"), "noite", ("lua", "estrelas", "colinas")),
]


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _tem(texto: str, *palavras: str) -> bool:
    """Palavra/frase inteira: "marca" não vira "mar"."""
    for palavra in palavras:
        padrao = r"(?<![a-z0-9])" + re.escape(_normalizar(palavra)) + r"(?![a-z0-9])"
        if re.search(padrao, texto):
            return True
    return False


def _escolher_cena(descricao: str):
    """Retorna (paleta, elementos) conforme as palavras da descrição."""
    texto = _normalizar(descricao)
    # Arca vence "gigante" ("arca gigante" é a arca, não um guerreiro) e
    # navio na tempestade continua sendo navio, sem sol.
    if _tem(texto, "arca", "diluvio"):
        if _tem(texto, "diluvio", "tempestade", "chuva", "aguas"):
            return "tempestade", ("nuvens", "chuva", "arca")
        return "dia", ("sol", "colinas", "arca")
    if _tem(texto, "tempestade", "chuva", "relampago", "trovao"):
        elementos = ["nuvens", "chuva"]
        if _tem(texto, "navio", "barco", "mar", "oceano"):
            elementos += ["mar", "barco"]
        else:
            elementos.append("montanhas")
        return "tempestade", tuple(elementos)
    for palavras, paleta, elementos in _REGRAS:
        if _tem(texto, *palavras):
            return paleta, elementos
    return "dia", ("sol", "colinas", "passaros")


def _gradiente(w: int, h: int, topo, base) -> Image.Image:
    # Coluna de 1px esticada: gradiente liso, sem listras pretas.
    coluna = Image.new("RGB", (1, h))
    px = coluna.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(topo[i] + (base[i] - topo[i]) * t) for i in range(3))
    return coluna.resize((w, h))


def _sol(desenho, w, h, cor, lua=False):
    cx, cy, r = int(w * 0.78), int(h * 0.22), int(w * 0.09)
    if lua:
        desenho.ellipse([cx - r, cy - r, cx + r, cy + r], fill=cor)
        desenho.ellipse([cx - r * 0.4, cy - r * 0.6, cx + r * 0.9, cy + r * 0.7], fill=(8, 12, 35))
    else:
        desenho.ellipse([cx - r * 1.6, cy - r * 1.6, cx + r * 1.6, cy + r * 1.6],
                        fill=tuple(min(255, c + 60) for c in cor) + (90,))
        desenho.ellipse([cx - r, cy - r, cx + r, cy + r], fill=cor)


def _nuvens(desenho, w, h, cor=(255, 255, 255), qtd=4, seed=0):
    rnd = random.Random(seed)
    for _ in range(qtd):
        x = rnd.randint(0, int(w * 0.8))
        y = rnd.randint(int(h * 0.05), int(h * 0.3))
        rx = rnd.randint(int(w * 0.08), int(w * 0.16))
        ry = int(rx * 0.35)
        for dx, dy, s in ((-rx // 2, 0, 0.8), (0, -ry // 2, 1.0), (rx // 2, 0, 0.8)):
            desenho.ellipse([x + dx - rx * s // 2, y + dy - ry * s // 2,
                             x + dx + rx * s // 2, y + dy + ry * s // 2], fill=cor)


def _estrelas(desenho, w, h, qtd=60, seed=1):
    rnd = random.Random(seed)
    for _ in range(qtd):
        x = rnd.randint(0, w)
        y = rnd.randint(0, int(h * 0.5))
        r = rnd.choice([1, 1, 2])
        desenho.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 230))


def _montanhas(desenho, w, h, cor, base_y, seed=2):
    rnd = random.Random(seed)
    pontos = [(0, h)]
    x = 0
    while x < w:
        x += rnd.randint(int(w * 0.15), int(w * 0.3))
        pontos.append((x, rnd.randint(int(h * 0.35), int(h * 0.55))))
    pontos += [(w, h)]
    desenho.polygon(pontos, fill=cor)
    # neve no topo de uma montanha
    desenho.polygon([(pontos[1][0] - 30, pontos[1][1] + 25),
                     (pontos[1][0], pontos[1][1]),
                     (pontos[1][0] + 30, pontos[1][1] + 25)], fill=(240, 240, 245))


def _chao(desenho, w, h, cor, y0):
    desenho.rectangle([0, y0, w, h], fill=cor)


def _mar(desenho, w, h, cor, y0):
    desenho.rectangle([0, y0, w, h], fill=cor)
    for i in range(6):
        y = y0 + 20 + i * int((h - y0) / 7)
        for x in range(0, w, 90):
            desenho.arc([x, y, x + 60, y + 14], start=200, end=340,
                        fill=(255, 255, 255), width=3)


def _dunas(desenho, w, h, cor):
    y0 = int(h * 0.68)
    desenho.pieslice([-w // 4, y0, w // 2, y0 + int(h * 0.35)], 180, 360, fill=cor)
    desenho.pieslice([w // 3, y0 + 20, w, y0 + int(h * 0.4)], 180, 360,
                     fill=tuple(max(0, c - 20) for c in cor))


def _arvores(desenho, w, h, seed=3):
    rnd = random.Random(seed)
    y0 = int(h * 0.72)
    for _ in range(7):
        x = rnd.randint(0, w)
        alt = rnd.randint(int(h * 0.08), int(h * 0.16))
        desenho.rectangle([x - 4, y0, x + 4, y0 + alt // 3], fill=(60, 40, 25))
        desenho.polygon([(x, y0 - alt), (x - alt // 3, y0), (x + alt // 3, y0)],
                        fill=(25, 70, 40))


def _ovelhas(desenho, w, h, seed=4):
    rnd = random.Random(seed)
    y0 = int(h * 0.78)
    for _ in range(4):
        x = rnd.randint(int(w * 0.1), int(w * 0.85))
        y = y0 + rnd.randint(0, int(h * 0.08))
        desenho.ellipse([x, y, x + 46, y + 30], fill=(245, 245, 240))
        desenho.ellipse([x + 38, y - 6, x + 58, y + 12], fill=(40, 35, 30))
        desenho.rectangle([x + 8, y + 26, x + 12, y + 38], fill=(40, 35, 30))
        desenho.rectangle([x + 30, y + 26, x + 34, y + 38], fill=(40, 35, 30))


def _pessoa(desenho, w, h, x=None, escala=1.0, cor=(30, 25, 40), y0=None):
    x = x if x is not None else int(w * 0.5)
    y0 = y0 if y0 is not None else int(h * 0.78)
    alt = int(h * 0.16 * escala)
    r = int(alt * 0.14)
    desenho.ellipse([x - r, y0 - alt, x + r, y0 - alt + 2 * r], fill=cor)  # cabeça
    desenho.line([x, y0 - alt + 2 * r, x, y0 - alt * 0.45], fill=cor, width=max(3, int(6 * escala)))  # corpo
    desenho.line([x, y0 - alt * 0.75, x - alt * 0.28, y0 - alt * 0.55], fill=cor, width=max(3, int(5 * escala)))  # braço
    desenho.line([x, y0 - alt * 0.75, x + alt * 0.28, y0 - alt * 0.55], fill=cor, width=max(3, int(5 * escala)))
    desenho.line([x, y0 - alt * 0.45, x - alt * 0.18, y0], fill=cor, width=max(3, int(5 * escala)))  # pernas
    desenho.line([x, y0 - alt * 0.45, x + alt * 0.18, y0], fill=cor, width=max(3, int(5 * escala)))
    return y0


def _passaros(desenho, w, h, seed=5):
    rnd = random.Random(seed)
    for _ in range(5):
        x = rnd.randint(int(w * 0.1), int(w * 0.8))
        y = rnd.randint(int(h * 0.1), int(h * 0.3))
        s = rnd.randint(8, 16)
        desenho.arc([x - s, y - s // 2, x, y + s // 2], 200, 340, fill=(40, 40, 50), width=2)
        desenho.arc([x, y - s // 2, x + s, y + s // 2], 200, 340, fill=(40, 40, 50), width=2)


def _chuva(desenho, w, h, seed=6):
    rnd = random.Random(seed)
    for _ in range(80):
        x = rnd.randint(0, w)
        y = rnd.randint(0, h)
        desenho.line([x, y, x - 6, y + 18], fill=(180, 200, 220), width=2)


def _arcoiris(desenho, w, h):
    cx, cy = w // 2, int(h * 0.75)
    cores = [(255, 0, 0), (255, 165, 0), (255, 255, 0), (0, 200, 0), (0, 120, 255), (120, 0, 200)]
    for i, cor in enumerate(cores):
        r = int(w * 0.42) - i * 12
        desenho.arc([cx - r, cy - r, cx + r, cy + r], 180, 360, fill=cor, width=12)


def _nevoeiro(desenho, w, h, seed=8):
    """Névoa baixa e translúcida (terror / suspense)."""
    rnd = random.Random(seed)
    for _ in range(8):
        x = rnd.randint(-40, w)
        y = rnd.randint(int(h * 0.55), int(h * 0.9))
        rx = rnd.randint(int(w * 0.15), int(w * 0.3))
        desenho.ellipse([x - rx, y - 18, x + rx, y + 18], fill=(200, 200, 210, 70))


def _casa(desenho, w, h, cor=(12, 10, 18)):
    """Casa assustadora: silhueta com telhado pontudo e janela acesa."""
    x0, y0 = int(w * 0.24), int(h * 0.78)
    bw, bh = int(w * 0.52), int(h * 0.26)
    desenho.rectangle([x0, y0 - bh, x0 + bw, y0], fill=cor)
    desenho.polygon([(x0 - 12, y0 - bh), (x0 + bw // 2, y0 - bh - int(h * 0.14)),
                     (x0 + bw + 12, y0 - bh)], fill=cor)
    desenho.rectangle([x0 + bw // 2 - 14, y0 - 26, x0 + bw // 2 + 14, y0],
                      fill=(30, 25, 35))  # porta
    desenho.rectangle([x0 + 18, y0 - bh + 16, x0 + 52, y0 - bh + 48],
                      fill=(255, 200, 90))  # janela acesa
    desenho.line([x0 + 35, y0 - bh + 16, x0 + 35, y0 - bh + 48], fill=cor, width=3)
    desenho.line([x0 + 18, y0 - bh + 32, x0 + 52, y0 - bh + 32], fill=cor, width=3)


def _lampada(desenho, w, h):
    """Lâmpada de ideia acesa (explicação)."""
    cx, cy, r = int(w * 0.5), int(h * 0.3), int(w * 0.09)
    for ang in range(0, 360, 45):
        x2 = cx + int(r * 1.9 * (1 if ang % 90 == 0 else 0.7))
        y2 = cy + int(r * 1.9 * (1 if ang % 90 == 90 else 0.7))
        desenho.line([cx + int(r * 1.25 * (1 if ang in (0, 180) else 0)),
                      cy + int(r * 1.25 * (1 if ang in (90, 270) else 0)), x2, y2],
                     fill=(255, 220, 90), width=4)
    desenho.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 230, 130))
    desenho.polygon([(cx - r // 2, cy + r), (cx + r // 2, cy + r),
                     (cx + r // 4, cy + r + 22), (cx - r // 4, cy + r + 22)],
                    fill=(120, 120, 130))


def _livro(desenho, w, h):
    """Livro aberto (tutorial / explicação)."""
    cx, cy = int(w * 0.5), int(h * 0.62)
    bw, bh = int(w * 0.3), int(h * 0.09)
    desenho.polygon([(cx - bw, cy - bh // 2), (cx, cy), (cx - bw, cy + bh // 2),
                     (cx - bw, cy - bh // 2)], fill=(245, 240, 225))
    desenho.polygon([(cx + bw, cy - bh // 2), (cx, cy), (cx + bw, cy + bh // 2),
                     (cx + bw, cy - bh // 2)], fill=(230, 225, 205))
    for i in range(3):
        y = cy - bh // 3 + i * bh // 3
        desenho.line([cx - bw + 16, y, cx - 16, y], fill=(120, 120, 130), width=2)
        desenho.line([cx + 16, y, cx + bw - 16, y], fill=(120, 120, 130), width=2)


def _controle(desenho, w, h):
    """Controle de videogame neon (gameplay)."""
    cx, cy = int(w * 0.5), int(h * 0.68)
    bw, bh = int(w * 0.34), int(h * 0.1)
    desenho.rounded_rectangle([cx - bw, cy - bh, cx + bw, cy + bh], radius=28,
                              fill=(40, 20, 70), outline=(120, 255, 220), width=4)
    desenho.ellipse([cx - bw + 26, cy - 18, cx - bw + 62, cy + 18], fill=(120, 255, 220))
    desenho.ellipse([cx + bw - 62, cy - 18, cx + bw - 26, cy + 18], fill=(255, 80, 200))
    for dx, dy, cor in ((-14, -30, (255, 220, 60)), (14, -30, (80, 200, 255)),
                        (-14, 6, (80, 255, 120)), (14, 6, (255, 120, 120))):
        desenho.ellipse([cx + bw - 90 + dx - 7, cy + dy - 7, cx + bw - 90 + dx + 7,
                         cy + dy + 7], fill=cor)


def _panela(desenho, w, h):
    """Panela com vapor (receita)."""
    cx, cy = int(w * 0.5), int(h * 0.72)
    bw, bh = int(w * 0.3), int(h * 0.08)
    desenho.rectangle([cx - bw, cy, cx + bw, cy + bh], fill=(60, 60, 70))
    desenho.rectangle([cx - bw - 24, cy + 8, cx - bw, cy + 22], fill=(60, 60, 70))
    desenho.rectangle([cx + bw, cy + 8, cx + bw + 24, cy + 22], fill=(60, 60, 70))
    desenho.ellipse([cx - bw, cy - 14, cx + bw, cy + 14], fill=(90, 90, 100))
    for dx in (-40, 0, 40):
        desenho.arc([cx + dx - 12, cy - 90, cx + dx + 12, cy - 40], 180, 360,
                    fill=(255, 255, 255), width=4)


def _megafone(desenho, w, h):
    """Megafone (propaganda)."""
    cx, cy = int(w * 0.5), int(h * 0.55)
    desenho.polygon([(cx - 90, cy - 30), (cx + 40, cy - 70), (cx + 40, cy + 70),
                     (cx - 90, cy + 30)], fill=(255, 90, 60))
    desenho.rectangle([cx - 130, cy - 22, cx - 90, cy + 22], fill=(200, 60, 40))
    desenho.ellipse([cx + 40 - 14, cy - 70, cx + 40 + 14, cy + 70], fill=(255, 220, 90))
    for r in (50, 80):
        desenho.arc([cx + 40 - r, cy - r, cx + 40 + r, cy + r], 300, 60,
                    fill=(255, 220, 90), width=4)


def _piramides(desenho, w, h, cor=(190, 150, 90)):
    y0 = int(h * 0.75)
    desenho.polygon([(int(w * 0.15), y0), (int(w * 0.35), int(h * 0.4)), (int(w * 0.55), y0)], fill=cor)
    desenho.polygon([(int(w * 0.5), y0), (int(w * 0.68), int(h * 0.5)), (int(w * 0.86), y0)],
                    fill=tuple(max(0, c - 25) for c in cor))


def _cidade(desenho, w, h, cor=(70, 70, 90)):
    y0 = int(h * 0.75)
    x = 0
    rnd = random.Random(7)
    while x < w:
        bw = rnd.randint(int(w * 0.06), int(w * 0.12))
        bh = rnd.randint(int(h * 0.1), int(h * 0.28))
        desenho.rectangle([x, y0 - bh, x + bw, y0], fill=cor)
        for wy in range(y0 - bh + 10, y0 - 8, 22):
            for wx in range(x + 8, x + bw - 8, 18):
                if rnd.random() < 0.5:
                    desenho.rectangle([wx, wy, wx + 8, wy + 10], fill=(255, 220, 120))
        x += bw + 6


def _cidade_antiga(desenho, w, h):
    """Cidade bíblica de pedra/tijolo de barro, com cúpulas e muralha."""
    y0 = int(h * 0.75)
    x = 0
    rnd = random.Random(11)
    while x < w:
        bw = rnd.randint(int(w * 0.10), int(w * 0.18))
        bh = rnd.randint(int(h * 0.16), int(h * 0.34))
        tom = rnd.choice([(188, 152, 104), (204, 168, 116),
                          (172, 136, 92), (216, 182, 128)])
        desenho.rectangle([x, y0 - bh, x + bw, y0], fill=tom)
        for yy in range(y0 - bh + 12, y0 - 6, 18):
            desenho.line([x + 3, yy, x + bw - 3, yy],
                         fill=tuple(int(c * 0.86) for c in tom), width=1)
        if rnd.random() < 0.42:
            desenho.pieslice([x + bw * 0.12, y0 - bh - bw * 0.42,
                              x + bw * 0.88, y0 - bh + bw * 0.20],
                             180, 360, fill=tuple(int(c * 0.82) for c in tom))
        else:
            desenho.rectangle([x - 3, y0 - bh - 7, x + bw + 3, y0 - bh],
                              fill=tuple(int(c * 0.78) for c in tom))
        for wy in range(y0 - bh + 18, y0 - 14, 28):
            for wx in range(x + 10, x + bw - 10, 24):
                if rnd.random() < 0.5:
                    desenho.rectangle([wx, wy, wx + 7, wy + 11],
                                      fill=(74, 54, 38))
        x += bw + rnd.randint(4, 12)
    desenho.rectangle([0, y0 - int(h * 0.045), w, y0], fill=(160, 126, 84))


def _imagem_asset(descricao: str, largura: int, altura: int):
    """Se houver imagem própria em assets/ com palavra-chave da descrição,
    devolve o caminho dela. Senão, None."""
    if not os.path.isdir(ASSETS_DIR):
        return None
    palavras = [p for p in descricao.lower().replace(",", " ").split() if len(p) > 3]
    for nome in sorted(os.listdir(ASSETS_DIR)):
        if not nome.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            continue
        base = os.path.splitext(nome)[0].lower()
        if any(p in base or base in p for p in palavras):
            return os.path.join(ASSETS_DIR, nome)
    return None


def _redimensionar_cobrir(img: Image.Image, largura: int, altura: int) -> Image.Image:
    """Redimensiona e corta a imagem para cobrir exatamente o formato."""
    escala = max(largura / img.width, altura / img.height)
    novo = (int(img.width * escala) + 1, int(img.height * escala) + 1)
    img = img.resize(novo, Image.LANCZOS)
    x = (img.width - largura) // 2
    y = (img.height - altura) // 2
    return img.crop((x, y, x + largura, y + altura))


def gerar_imagem(descricao: str, largura: int, altura: int, caminho: str,
                 seed: int = 0, tipo: str = None, paleta: str = None) -> str:
    """Gera a imagem da cena e salva em `caminho`. Retorna o caminho.
    `tipo` (ex.: "terror", "tutorial") orienta paleta e elementos; as
    palavras-chave da descrição somam elementos ao tema.
    `paleta` (ex.: "terror", "por_do_sol") força uma paleta — usada pelo
    estilo de edição do molde."""
    asset = _imagem_asset(descricao, largura, altura)
    if asset:
        img = Image.open(asset).convert("RGB")
        img = _redimensionar_cobrir(img, largura, altura)
        img.save(caminho, quality=92)
        return caminho

    # A paleta da CENA manda (mar azul, tempestade escura, deserto areia);
    # tipo/estilo só quando a descrição é genérica. Antes eles
    # sobrescreviam tudo e o mar saía verde-grama com sol na tempestade.
    paleta_nome, elementos = _escolher_cena(descricao)
    especificas = {"mar", "tempestade", "deserto", "noite", "neve",
                   "floresta", "por_do_sol", "amanhecer"}
    if tipo in _PALETAS_TIPO:
        paleta_tipo, elementos_tipo = _PALETAS_TIPO[tipo]
        elementos = tuple(dict.fromkeys(list(elementos_tipo) + list(elementos)))
        if paleta_nome not in especificas:
            paleta_nome = paleta_tipo
    if paleta in PALETAS and paleta_nome not in especificas:
        paleta_nome = paleta
    topo, base, cor_sol, cor_chao, cor_mont = PALETAS[paleta_nome]

    img = _gradiente(largura, altura, topo, base)
    desenho = ImageDraw.Draw(img, "RGBA")

    if "lua" in elementos and "chuva" not in elementos:
        _sol(desenho, largura, altura, cor_sol, lua=True)
        _estrelas(desenho, largura, altura, seed=seed)
    elif "sol" in elementos and "chuva" not in elementos:
        _sol(desenho, largura, altura, cor_sol)
    if "estrelas" in elementos:
        _estrelas(desenho, largura, altura, seed=seed + 1)
    if "nuvens" in elementos:
        _nuvens(desenho, largura, altura, seed=seed)
    if "arcoiris" in elementos:
        _arcoiris(desenho, largura, altura)
    if "montanhas" in elementos:
        _montanhas(desenho, largura, altura, cor_mont, int(altura * 0.6), seed=seed)
    if "piramides" in elementos:
        _piramides(desenho, largura, altura)
    if "cidade" in elementos:
        if tipo == "biblica":
            _cidade_antiga(desenho, largura, altura)
        else:
            _cidade(desenho, largura, altura)

    y_chao = int(altura * 0.72)
    if "mar" in elementos:
        cor_mar = (14, 52, 92) if paleta_nome == "tempestade" else (16, 78, 138)
        _mar(desenho, largura, altura, cor_mar, y_chao)
    elif "dunas" in elementos:
        _dunas(desenho, largura, altura, cor_chao)
    elif "rio" in elementos:
        _chao(desenho, largura, altura, cor_chao, y_chao)
        desenho.rectangle([int(largura * 0.42), y_chao, int(largura * 0.58), altura],
                          fill=(60, 130, 180))
    else:
        _chao(desenho, largura, altura, cor_chao, y_chao)

    if "arvores" in elementos:
        _arvores(desenho, largura, altura, seed=seed)
    if "ovelhas" in elementos:
        _ovelhas(desenho, largura, altura, seed=seed)
    if "passaros" in elementos:
        _passaros(desenho, largura, altura, seed=seed)
    if "chuva" in elementos:
        _chuva(desenho, largura, altura, seed=seed)
    if "guerreiro" in elementos:
        _pessoa(desenho, largura, altura, x=int(largura * 0.68), escala=1.6)
        _pessoa(desenho, largura, altura, x=int(largura * 0.3), escala=0.9)
    if "camelo" in elementos:
        # silhueta simples de camelo (corpo + corcova + pescoço)
        x, y = int(largura * 0.6), int(altura * 0.8)
        desenho.ellipse([x, y - 30, x + 90, y + 10], fill=(50, 40, 30))
        desenho.ellipse([x + 25, y - 55, x + 65, y - 25], fill=(50, 40, 30))
        desenho.line([x + 85, y - 20, x + 105, y - 75], fill=(50, 40, 30), width=8)
        desenho.ellipse([x + 95, y - 85, x + 115, y - 65], fill=(50, 40, 30))
    if "barco" in elementos:
        # Navio bem maior que a tripulação: casco largo, mastro alto,
        # vela grande e 3 marinheiros de palito no convés.
        x, y = int(largura * 0.5), int(altura * 0.76)
        larg = int(largura * 0.88)
        topo = y - int(altura * 0.40)
        desenho.line([x, y, x, topo], fill=(80, 55, 32), width=7)
        if paleta_nome == "tempestade":
            desenho.polygon([(x - larg * 0.24, topo + int(altura * 0.04)),
                             (x + larg * 0.24, topo + int(altura * 0.04)),
                             (x + larg * 0.21, topo + int(altura * 0.11)),
                             (x - larg * 0.21, topo + int(altura * 0.11))],
                            fill=(232, 226, 210))
        else:
            desenho.polygon([(x - larg * 0.25, topo + int(altura * 0.04)),
                             (x + larg * 0.25, topo + int(altura * 0.04)),
                             (x + larg * 0.21, y - int(altura * 0.18)),
                             (x - larg * 0.21, y - int(altura * 0.18))],
                            fill=(246, 242, 230))
        desenho.line([x, topo, x - larg * 0.47, y], fill=(70, 54, 38), width=2)
        desenho.line([x, topo, x + larg * 0.47, y], fill=(70, 54, 38), width=2)
        for fx, cor in ((0.22, (52, 96, 140)), (0.50, (226, 216, 192)),
                        (0.78, (74, 122, 84))):
            _pessoa(desenho, largura, altura, x=int(largura * fx),
                    escala=0.85, cor=cor, y0=y)
        desenho.polygon([(x - larg // 2, y), (x + larg // 2, y),
                         (x + int(larg * 0.40), y + int(altura * 0.11)),
                         (x - int(larg * 0.40), y + int(altura * 0.11))],
                        fill=(104, 70, 40))
        for frac in (0.3, 0.6, 0.85):
            yy = y + int(altura * 0.11 * frac)
            desenho.line([x - larg * (0.50 - 0.10 * frac), yy,
                          x + larg * (0.50 - 0.10 * frac), yy],
                         fill=(78, 52, 30), width=2)
    if "arca" in elementos:
        # Arca enorme de madeira texturizada, com telhado, janela e porta.
        x, y = int(largura * 0.5), int(altura * 0.82)
        larg, alt = int(largura * 0.92), int(altura * 0.42)
        topo = y - alt
        desenho.polygon([(x - larg // 2, y - int(alt * 0.18)),
                         (x + larg // 2, y - int(alt * 0.18)),
                         (x + int(larg * 0.42), y),
                         (x - int(larg * 0.42), y)], fill=(116, 80, 46))
        desenho.rectangle([x - int(larg * 0.46), topo + int(alt * 0.22),
                           x + int(larg * 0.46), y - int(alt * 0.16)],
                          fill=(150, 106, 62))
        for i in range(7):
            yy = topo + int(alt * (0.27 + i * 0.085))
            desenho.line([x - int(larg * 0.46), yy, x + int(larg * 0.46), yy],
                         fill=(116, 80, 46), width=2)
        desenho.polygon([(x - larg // 2, topo + int(alt * 0.24)),
                         (x - int(larg * 0.34), topo),
                         (x + int(larg * 0.34), topo),
                         (x + larg // 2, topo + int(alt * 0.24))],
                        fill=(92, 62, 38))
        desenho.rectangle([x + int(larg * 0.20), topo + int(alt * 0.34),
                           x + int(larg * 0.34), topo + int(alt * 0.52)],
                          fill=(62, 42, 28))
        desenho.rectangle([x - int(larg * 0.17), y - int(alt * 0.48),
                           x - int(larg * 0.03), y - int(alt * 0.16)],
                          fill=(74, 50, 30))
    if "fogo" in elementos:
        x, y = int(largura * 0.5), int(altura * 0.8)
        desenho.polygon([(x - 35, y), (x, y - 90), (x + 35, y)], fill=(255, 140, 0))
        desenho.polygon([(x - 18, y), (x, y - 55), (x + 18, y)], fill=(255, 220, 60))
    if "pedras" in elementos:
        rnd = random.Random(seed)
        for _ in range(6):
            x = rnd.randint(int(largura * 0.1), int(largura * 0.85))
            y = int(altura * 0.82) + rnd.randint(0, int(altura * 0.08))
            desenho.ellipse([x, y, x + 26, y + 18], fill=(130, 125, 115))
    if "leao" in elementos:
        x, y = int(largura * 0.5), int(altura * 0.8)
        desenho.ellipse([x - 60, y - 25, x + 60, y + 15], fill=(180, 130, 60))
        desenho.ellipse([x + 55, y - 40, x + 95, y - 5], fill=(180, 130, 60))
    if "nevoeiro" in elementos:
        _nevoeiro(desenho, largura, altura, seed=seed)
    if "casa" in elementos:
        _casa(desenho, largura, altura)
    if "lampada" in elementos:
        _lampada(desenho, largura, altura)
    if "livro" in elementos:
        _livro(desenho, largura, altura)
    if "controle" in elementos:
        _controle(desenho, largura, altura)
    if "panela" in elementos:
        _panela(desenho, largura, altura)
    if "megafone" in elementos:
        _megafone(desenho, largura, altura)
    if "colinas" in elementos or "passaros" in elementos:
        pass  # chão + pássaros já desenhados

    # Vinheta suave nas bordas + leve textura
    vinheta = Image.new("L", (largura, altura), 0)
    dv = ImageDraw.Draw(vinheta)
    dv.ellipse([-largura * 0.25, -altura * 0.25, largura * 1.25, altura * 1.25], fill=255)
    vinheta = vinheta.filter(ImageFilter.GaussianBlur(120))
    preto = Image.new("RGB", (largura, altura), (0, 0, 0))
    img = Image.composite(img, preto, vinheta)

    img.save(caminho, quality=92)
    return caminho
