# -*- coding: utf-8 -*-
"""Onde pôr cada nome: posições candidatas em volta da feição e a nota de cada uma.

A nota é uma soma ponderada do que fica embaixo do texto (edificação, via, água,
curva), da folga até a feição, do lado e do número de linhas. Os pesos foram
ajustados (logit condicional) para reproduzir as escolhas dos editores nas folhas
de treino. Tudo em pixels a 300 dpi; em 1:25.000, 1 px = 2,1 m.
"""
import json
import os

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
CAMPOS = ["cheio", "linha", "energia", "agua", "curva", "folga", "folga2", "acima", "abaixo", "dentro", "esquerda",
          "deslocamento", "largura", "linhas2", "linhas3", "perto_de_outra", "texto_fixo"]
MARGEM = 3


def fonte(peso="Condensed", pt=6, dpi=300):
    from PIL import ImageFont

    return ImageFont.truetype(os.path.join(AQUI, "..", "terceiros", "fontes", f"NotoSans-{peso}.ttf"), round(pt * dpi / 72))


def medir(texto, fnt):
    """Largura e altura do bloco. O QGIS separa as linhas em 27 px no corpo 6."""
    ls = texto.split("\n")
    return max(fnt.getlength(t) for t in ls), (21 + 27.2 * (len(ls) - 1)) * fnt.size / 25


def fundo_de(img, texto=None):
    """Integrais das classes de cor da carta sem nomes (H x W x 3, RGB)."""
    from imagem import abertura, integral

    a = img.astype(np.int16)
    mx, mn = a.max(2), a.min(2)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    escuro = ((mx < 130) & (mx - mn < 45)).astype(np.uint8)
    cheio = abertura(escuro, 6)
    planos = {
        "cheio": cheio, "linha": escuro & (1 - cheio),
        "energia": ((b > 130) & (b - r > 40) & (b - g > 40)).astype(np.uint8),
        "agua": ((r < 60) & (b > 180) & (g > 120)).astype(np.uint8),
        "curva": ((r > 130) & (r - g > 85)).astype(np.uint8),
        "texto_fixo": np.zeros_like(escuro) if texto is None else (texto > 0).astype(np.uint8),
    }
    return {k: integral(v) for k, v in planos.items()}


def soma(ii, x0, y0, x1, y1):
    H, W = ii.shape[0] - 1, ii.shape[1] - 1
    x0, x1 = np.clip(x0, 0, W).astype(int), np.clip(x1, 0, W).astype(int)
    y0, y1 = np.clip(y0, 0, H).astype(int), np.clip(y1, 0, H).astype(int)
    return ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]


def candidatas(caixa, w, h, alcance=48):
    """caixa: (x0,y0,x1,y1) da feição. Devolve [(x, y, folga, lado, deslocamento)].

    alcance: maior folga aceita entre o nome e a feição, em pixels."""
    x0, y0, x1, y1 = caixa
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    out = []
    for f in [f for f in (6, 9, 12, 16, 20, 26, 32, 40, 48) if f <= alcance]:
        for d in (-1, -0.75, -0.5, -0.25, 0, 0.25, 0.5, 0.75, 1):
            dy = d * (h / 2 + 4)
            out.append((x1 + f, cy + dy - h / 2, f, "D", abs(d)))
            out.append((x0 - f - w, cy + dy - h / 2, f, "E", abs(d)))
        for d in (-1, -0.8, -0.6, -0.4, -0.25, 0, 0.25, 0.4, 0.6, 0.8, 1):
            dx = d * w / 2
            out.append((cx + dx - w / 2, y0 - f - h, f, "A", abs(d)))
            out.append((cx + dx - w / 2, y1 + f, f, "B", abs(d)))
    for dx in (0, -0.25, 0.25):
        for dy in (0, -1, 1, -2, 2):
            # subir ou descer o nome centrado serve a feição grande; em símbolo pequeno isso o jogaria além do alcance
            if abs(dy) * h - h / 2 - (y1 - y0) / 2 <= alcance:
                out.append((cx + dx * w - w / 2, cy + dy * h - h / 2, 0, "C", (abs(dx) + abs(dy)) / 2))
    return out


def atributos(cands, w, h, nl, fundo, caixa, outras):
    """Matriz (candidatas x CAMPOS). outras: centros das demais feições com nome."""
    x = np.array([c[0] for c in cands])
    y = np.array([c[1] for c in cands])
    folga = np.array([c[2] for c in cands]) / 12.0
    lado = np.array([c[3] for c in cands])
    area = w * h
    F = np.zeros((len(cands), len(CAMPOS)))
    k = {c: i for i, c in enumerate(CAMPOS)}
    for c in ("cheio", "linha", "energia", "agua", "curva", "texto_fixo"):
        F[:, k[c]] = soma(fundo[c], x - 1, y - 1, x + w + 1, y + h + 1) / area * 10
    F[:, k["folga"]] = folga
    F[:, k["folga2"]] = np.maximum(0, folga - 1.7)
    for c, s in (("acima", "A"), ("abaixo", "B"), ("dentro", "C"), ("esquerda", "E")):
        F[:, k[c]] = lado == s
    F[:, k["deslocamento"]] = [c[4] for c in cands]
    F[:, k["largura"]] = w / 100
    F[:, k["linhas2"]] = nl == 2
    F[:, k["linhas3"]] = nl == 3
    if len(outras):
        ox, oy = outras[:, 0][None], outras[:, 1][None]
        d = np.hypot(np.maximum(0, np.maximum(x[:, None] - ox, ox - x[:, None] - w)),
                     np.maximum(0, np.maximum(y[:, None] - oy, oy - y[:, None] - h))).min(1)
        F[:, k["perto_de_outra"]] = d < np.maximum(8, folga * 12)
    return x, y, F


def pesos():
    d = json.load(open(os.path.join(AQUI, "pesos_posicao.json"), encoding="utf-8"))
    return {g: np.array([v[c] for c in CAMPOS]) for g, v in d["pesos"].items()}


def grupo(classe, tipo):
    if classe == "llp_localidade_p":
        return "local"
    if tipo == 1212:
        return "rural"
    return "area" if classe.endswith("_a") else "ponto"
