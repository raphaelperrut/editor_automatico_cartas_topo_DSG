# -*- coding: utf-8 -*-
"""Tabelas da margem (fases da produção, informações técnicas, municípios) no QGIS 4.

A folha modelo traz essas tabelas em HTML, e o QGIS 4 não tem mais o componente que desenhava HTML no
layout: elas saem em branco. Aqui o mesmo HTML é lido e a tabela é desenhada em SVG, com as medidas
que ela tem no QGIS 3.
"""
import re
from html.parser import HTMLParser

U = 100.0  # unidades do desenho por milímetro
EM = 14.6991 * 25.4 / 96  # corpo do texto na folha modelo, em mm
LINHA = 1.22
LETRA = 0.88  # o QGIS 3 desenha a letra menor do que o corpo pedido, mas mantém o passo entre linhas
COLUNAS = {"left": 0.40, "right": 0.60, "lef": 0.41, "mid": 0.48, "rig": 0.11}


class _Leitor(HTMLParser):
    """Separa o HTML em tabelas, linhas e células, e guarda o texto solto por classe de <div>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabelas, self.textos, self.celula, self.div, self.mudo = [], [], None, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "title"):
            self.mudo = True
        elif tag == "div":
            self.div = a.get("class")
        elif tag == "table":
            self.tabelas.append({"id": a.get("id"), "linhas": []})
        elif tag == "tr" and self.tabelas:
            self.tabelas[-1]["linhas"].append({"estilo": a.get("style", ""), "celulas": []})
        elif tag in ("td", "th") and self.tabelas and self.tabelas[-1]["linhas"]:
            linha = self.tabelas[-1]["linhas"][-1]
            self.celula = {"titulo": tag == "th", "classe": a.get("class"), "texto": "", "altura": int(a.get("rowspan", 1)),
                           "centro": tag == "th" or a.get("class") == "rig" or "center" in a.get("style", ""),
                           "negrito": tag == "th" or "bold" in linha["estilo"]}
            linha["celulas"].append(self.celula)
        elif tag == "br" and self.celula is not None:
            self.celula["texto"] += "\n"

    def handle_endtag(self, tag):
        if tag in ("style", "title"):
            self.mudo = False
        elif tag in ("td", "th"):
            self.celula = None
        elif tag == "div":
            self.div = None

    def handle_data(self, dado):
        if self.mudo:
            return
        if self.celula is not None:
            self.celula["texto"] += dado
        elif self.div and dado.strip():
            self.textos.append((self.div, dado))


def _fonte(mm, negrito=False):
    from qgis.PyQt.QtGui import QFont

    f = QFont("Noto Sans")
    f.setPixelSize(max(1, round(mm * U * LETRA)))
    f.setBold(negrito)
    return f


def _passo(fonte):
    return LINHA * fonte.pixelSize() / LETRA


def _quebrar(texto, fonte, largura):
    from qgis.PyQt.QtGui import QFontMetricsF

    m, linhas = QFontMetricsF(fonte), []
    for paragrafo in texto.split("\n"):
        atual = ""
        for palavra in paragrafo.split():
            junto = f"{atual} {palavra}".strip()
            if atual and m.horizontalAdvance(junto) > largura:
                linhas.append(atual)
                atual = palavra
            else:
                atual = junto
        if atual:
            linhas.append(atual)
    return linhas or [""]


def _escrever(p, linhas, fonte, x, y, largura, centro):
    """Escreve as linhas a partir do topo y; devolve o y seguinte. O texto vira contorno, sem depender da fonte."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QColor, QFontMetricsF, QPainterPath

    m = QFontMetricsF(fonte)
    passo = _passo(fonte)
    for t in linhas:
        base = y + (passo - m.ascent() - m.descent()) / 2 + m.ascent()
        c = QPainterPath()
        c.addText(x + ((largura - m.horizontalAdvance(t)) / 2 if centro else 0), base, fonte, t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0))
        p.drawPath(c)
        y += passo
    return y


def _producao(p, linhas, largura):
    """Tabela com bordas. Devolve a altura ocupada."""
    from qgis.PyQt.QtCore import QRectF, Qt
    from qgis.PyQt.QtGui import QColor, QPen

    corpo = 0.7 * EM
    folga_x, folga_y, borda = 0.4 * corpo * U, 0.18 * corpo * U, 0.08 * corpo * U
    minimo = 5.2 * U if any(c["classe"] == "rig" for li in linhas for c in li["celulas"]) else 0
    preparadas, abertas = [], 0
    for li in linhas:
        # a folha modelo às vezes declara um rowspan e deixa a linha seguinte vazia
        if not li["celulas"]:
            abertas = max(0, abertas - 1)
            continue
        cels, x, alt = [], 0.0, minimo
        if abertas > 0:
            coluna = "lef" if any(c["classe"] == "rig" for c in li["celulas"]) else "left"
            x, abertas = COLUNAS[coluna] * largura, abertas - 1
        for c in li["celulas"]:
            f = _fonte(corpo * (1.39 if c["titulo"] else 1), c["negrito"])
            w = largura if c["titulo"] else COLUNAS.get(c["classe"], 0.5) * largura
            fx = 0 if c["centro"] else folga_x
            fy = 0.34 * 1.39 * corpo * U if c["titulo"] else folga_y
            t = _quebrar(c["texto"].upper() if c["titulo"] else c["texto"], f, w - 2 * fx - borda)
            h = _passo(f) * len(t) + 2 * fy + borda
            vaos = c["altura"]
            if vaos > 1:
                abertas = vaos - 1
            else:
                alt = max(alt, h)
            cels.append((x, w, t, f, fx, c["centro"], vaos, h))
            x += w
        preparadas.append([alt, cels])
    # rowspan que a folha modelo declara maior do que as linhas que existem de fato
    for i, (_, cels) in enumerate(preparadas):
        for j, c in enumerate(cels):
            if c[6] > 1:
                reais = 1
                while reais < c[6] and i + reais < len(preparadas) and preparadas[i + reais][1][0][0] > 0:
                    reais += 1
                cels[j] = c[:6] + (reais, c[7])
                falta = c[7] - sum(q[0] for q in preparadas[i:i + reais])
                if falta > 0:
                    preparadas[i + reais - 1][0] += falta
    y = borda / 2
    for i, (alt, cels) in enumerate(preparadas):
        for x, w, t, f, fx, centro, vaos, _ in cels:
            h = sum(q[0] for q in preparadas[i:i + vaos])
            p.setPen(QPen(QColor(0, 0, 0), borda))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(x + (borda / 2 if x == 0 else 0), y, w - (borda if x == 0 and w == largura else borda / 2), h))
            _escrever(p, t, f, x + fx, y + (h - _passo(f) * len(t)) / 2, w - fx, centro)
        y += alt
    return y + borda / 2


def desenhar(html, largura_mm, altura_mm, arquivo):
    """Grava em SVG o quadro descrito pelo HTML da folha modelo."""
    from qgis.PyQt.QtCore import QRectF, QSize
    from qgis.PyQt.QtGui import QPainter
    from qgis.PyQt.QtSvg import QSvgGenerator

    leitor = _Leitor()
    leitor.feed(html)
    W, H = largura_mm * U, altura_mm * U
    g = QSvgGenerator()
    g.setFileName(arquivo)
    g.setSize(QSize(round(W), round(H)))
    g.setViewBox(QRectF(0, 0, W, H))
    p = QPainter(g)
    y = 0.0
    for classe, texto in leitor.textos:
        f = _fonte((10 if classe == "title" else 8) * 25.4 / 72, classe == "title")
        margem = 3 * U
        y = _escrever(p, _quebrar(texto, f, W - 2 * margem), f, margem, y + margem, W - 2 * margem, classe == "title")
    for t in leitor.tabelas:
        classes = {c["classe"] for li in t["linhas"] for c in li["celulas"]}
        if t["id"] == "obs":
            f = _fonte(0.64 * EM)
            for li in t["linhas"]:
                for c in li["celulas"]:
                    y = _escrever(p, _quebrar(c["texto"], f, W - 0.8 * f.pixelSize()), f, 0.4 * f.pixelSize(), y, W, False) + 0.15 * U
        elif classes <= {"mid", "header"}:  # municípios: cada linha da tabela é uma coluna de nomes
            corpo = re.search(r"td\.mid\s*\{[^}]*font-size:\s*([\d.]+)em", html)  # menor quando são muitos
            f = _fonte(float(corpo.group(1) if corpo else 0.6) * EM)
            linhas = [li for li in t["linhas"] if li["celulas"]]
            passo = min(4.57 * U, (H - 1.1 * U) / max(1, max((len(li["celulas"]) for li in linhas), default=1)))
            for k, li in enumerate(linhas):
                w = W / len(linhas)
                yc = y + 1.1 * U
                for c in li["celulas"]:
                    texto = _quebrar(c["texto"], f, w - U)
                    _escrever(p, texto, f, k * w, yc, w, False)
                    yc += max(passo, _passo(f) * len(texto) + 0.3 * U)
        else:
            y = _producao(p, t["linhas"], W) + y
    p.end()
    return arquivo


def trocar(comp, quadros, pasta):
    """Põe uma figura no lugar de cada quadro HTML visível."""
    import os

    from qgis.core import QgsLayoutItemPicture

    figuras = []
    for nome, q in quadros.items():
        for quadro in q.quadro.frames():
            if not quadro.isVisible():
                continue
            r = quadro.rect()
            fig = QgsLayoutItemPicture(comp)
            fig.setPicturePath(desenhar(q.quadro.html(), r.width(), r.height(), os.path.join(pasta, nome + ".svg")))
            fig.setResizeMode(QgsLayoutItemPicture.ResizeMode.Stretch)
            comp.addLayoutItem(fig)
            fig.setReferencePoint(quadro.referencePoint())
            fig.attemptResize(quadro.sizeWithUnits())
            fig.attemptMove(quadro.positionWithUnits(), True, False, quadro.page())
            quadro.setVisibility(False)
            figuras.append(fig)
    return figuras
