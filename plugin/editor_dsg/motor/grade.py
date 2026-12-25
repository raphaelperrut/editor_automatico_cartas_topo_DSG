# -*- coding: utf-8 -*-
"""Números da quadrícula no meio da folha.

O algoritmo oficial põe cada número no meio do lado da célula, sem olhar o que há embaixo. Aqui ele corre sobre a própria
linha, sem chegar perto dos cruzamentos, até o trecho com menos símbolos. A edificação genérica que ainda sobrar embaixo
dele deixa de ser desenhada: continua no vetor, com visivel = 2.
"""
import numpy as np
from qgis.core import QgsGeometry, QgsPointXY

import posicao as ps
from imagem import integral

MM = 300 / 25.4  # pixels por mm no desenho de trabalho
CORRE_MM = 11    # a célula tem 40 mm: o número fica a pelo menos 9 mm do cruzamento
FOLGA = 4
PESOS = {"simbolo": 6.0, "texto": 6.0, "energia_l": 3.0, "traco": 0.6, "rio": 0.3, "cota": 3.0}


def _caixa(c, r, w, h):
    r += 0.3 * MM  # o QGIS centra a linha de texto inteira; os algarismos ficam um pouco abaixo do ponto
    return c - w / 2 - FOLGA, r - h / 2 - FOLGA, c + w / 2 + FOLGA, r + h / 2 + FOLGA


def acomodar(b, tela, masc, fixo, moldura_geom, escala):
    """Move os números, esconde as genéricas embaixo deles e marca o lugar em `fixo`.

    Devolve (números movidos, genéricas escondidas, números que ainda tocam um símbolo)."""
    lyr = b["edicao_grid_numerico_p"]
    fonte = ps.fonte("Condensed", 15)
    # a cota é escrita depois, ao lado do ponto, e não pode ser omitida: o número deixa esse lugar livre
    cotas = np.zeros_like(fixo)
    for f in b["elemnat_ponto_cotado_p"].getFeatures():
        for v in f.geometry().vertices():
            c, r = (int(k) for k in tela.px(v.x(), v.y()))
            cotas[max(0, r - 18):max(0, r + 18), max(0, c - 60):max(0, c + 60)] = 1
    planos = {n: integral(p) for n, p in {**masc, "texto": fixo, "cota": cotas}.items() if n in PESOS}
    dentro = moldura_geom.buffer(-10 * escala, 4)
    muda, caixas, tocam = {}, [], 0
    for f in lyr.getFeatures():
        p0 = f.geometry().centroid().asPoint()
        x0, y0, x1, y1 = fonte.getbbox(str(f["numero"]))
        w, h = x1 - x0, y1 - y0
        melhor = None
        for d in np.arange(-CORRE_MM, CORRE_MM + 0.1, 0.5):
            # "E" marca a linha horizontal, "N" a vertical
            p = QgsPointXY(p0.x() + d * escala, p0.y()) if f["direcao"] == "E" else QgsPointXY(p0.x(), p0.y() + d * escala)
            if d and not dentro.contains(QgsGeometry.fromPointXY(p)):
                continue
            cx = _caixa(*tela.px(p.x(), p.y()), w, h)
            area = (cx[2] - cx[0]) * (cx[3] - cx[1])
            v = {n: ps.soma(ii, *(np.array([k]) for k in cx))[0] / area for n, ii in planos.items()}
            nota = sum(PESOS[n] * k for n, k in v.items()) + 0.10 * abs(d) / CORRE_MM
            if melhor is None or nota < melhor[0]:
                melhor = nota, d, p, cx
        _, d, p, cx = melhor
        caixas.append(cx)
        if d:
            muda[f.id()] = QgsGeometry.fromPointXY(p)
            if lyr.wkbType() in (4, 1004, 2004, 3004):
                muda[f.id()].convertToMultiType()
    lyr.dataProvider().changeGeometryValues(muda)

    edif = b["constr_edificacao_p"]
    iv, fora = edif.fields().indexOf("visivel"), {}
    for f in edif.getFeatures():
        if f["tipo"] != 0 or f["visivel"] == 2 or f["nome"] not in (None, "") and str(f["nome"]) != "NULL":
            continue
        q = f.geometry().centroid().asPoint()
        c, r = tela.px(q.x(), q.y())
        if any(x0 - 6 < c < x1 + 6 and y0 - 6 < r < y1 + 6 for x0, y0, x1, y1 in caixas):
            fora[f.id()] = {iv: 2}
            masc["simbolo"][max(0, int(r) - 8):int(r) + 9, max(0, int(c) - 8):int(c) + 9] = 0
    edif.dataProvider().changeAttributeValues(fora)

    for x0, y0, x1, y1 in caixas:
        jan = np.s_[max(0, int(y0)):int(y1) + 1, max(0, int(x0)):int(x1) + 1]
        tocam += int(masc["simbolo"][jan].sum()) > 25
        fixo[jan] = 1
    return len(muda), len(fora), tocam
