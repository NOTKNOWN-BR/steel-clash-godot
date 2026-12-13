"""
gerador/thumbnail.py — Gera a thumbnail 1280x720 do vídeo.

Usa uma imagem de cena (a do meio do vídeo, em geral a mais forte),
recorta para 16:9, aplica o visual do estilo (escurecer, saturar, etc.)
e escreve o título curto em texto grande, com contorno grosso — o padrão
de thumbnail que chama clique.

Nada de internet ou GPU: só PIL.
"""

import os
import textwrap

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

LARGURA = 1280
ALTURA = 720
FONTE = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# estilo -> (cor do texto, cor do contorno, escurecimento, saturação)
_VISUAL = {
    "dinamico": ((255, 255, 0), (0, 0, 0), 0.55, 1.4),
    "minimalista": ((255, 255, 255), (0, 0, 0), 0.45, 0.95),
    "cinema": ((255, 255, 255), (0, 0, 0), 0.55, 1.1),
    "cartoon": ((255, 255, 0), (0, 0, 0), 0.5, 1.7),
    "terror": ((255, 30, 30), (0, 0, 0), 0.6, 0.8),
    "retro": ((0, 255, 0), (0, 0, 0), 0.5, 0.9),
    "3d": ((255, 255, 255), (0, 0, 0), 0.55, 1.3),
}


def titulo_curto(titulo: str, max_palavras: int = 6) -> str:
    """Encurta o título para poucas palavras de impacto."""
    palavras = titulo.replace("—", " ").replace(":", " ").split()
    # tira palavras fracas do começo
    while palavras and palavras[0].lower() in ("o", "a", "os", "as", "um", "uma"):
        palavras = palavras[1:]
    escolhidas = palavras[:max_palavras]
    # não termina em conector solto ("... metros sem")
    while len(escolhidas) > 2 and escolhidas[-1].lower() in (
            "sem", "de", "do", "da", "e", "para", "com", "que", "em",
            "no", "na", "o", "a"):
        escolhidas = escolhidas[:-1]
    curto = " ".join(escolhidas)
    return curto.upper() if len(curto) <= 45 else curto[:45].rsplit(" ", 1)[0].upper()


def gerar_thumbnail(titulo: str, imagem_cena: str, estilo: str, caminho: str) -> str:
    """Gera a thumbnail e salva em `caminho`. Retorna o caminho."""
    cor_texto, cor_contorno, escurecer, saturacao = _VISUAL.get(
        estilo, _VISUAL["cinema"])

    img = Image.open(imagem_cena).convert("RGB")
    # cobre 1280x720 (corta o excesso)
    escala = max(LARGURA / img.width, ALTURA / img.height)
    img = img.resize((int(img.width * escala) + 1, int(img.height * escala) + 1),
                     Image.LANCZOS)
    x = (img.width - LARGURA) // 2
    y = (img.height - ALTURA) // 2
    img = img.crop((x, y, x + LARGURA, y + ALTURA))

    img = ImageEnhance.Color(img).enhance(saturacao)
    img = ImageEnhance.Brightness(img).enhance(1.05)
    img = img.filter(ImageFilter.GaussianBlur(1))

    # faixa escura embaixo para o texto ler bem
    faixa = Image.new("RGBA", (LARGURA, ALTURA), (0, 0, 0, 0))
    df = ImageDraw.Draw(faixa)
    df.rectangle([0, ALTURA - 330, LARGURA, ALTURA],
                 fill=(0, 0, 0, int(255 * escurecer)))
    img = Image.alpha_composite(img.convert("RGBA"), faixa).convert("RGB")

    texto = titulo_curto(titulo)
    linhas = textwrap.wrap(texto, width=22)
    fonte = ImageFont.truetype(FONTE, 92)
    desenho = ImageDraw.Draw(img)
    total_altura = len(linhas) * 105
    y_texto = ALTURA - 300 + max(0, (260 - total_altura) // 2)
    for linha in linhas:
        largura_texto = desenho.textlength(linha, font=fonte)
        desenho.text(((LARGURA - largura_texto) / 2, y_texto), linha,
                     font=fonte, fill=cor_texto, stroke_width=8,
                     stroke_fill=cor_contorno)
        y_texto += 105

    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    img.save(caminho, quality=92)
    return caminho
