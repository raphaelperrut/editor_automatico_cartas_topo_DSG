# -*- coding: utf-8 -*-
"""Símbolo sobre símbolo.

A pegada de cada símbolo é lida do desenho dele, um por um, no estilo e no tamanho em que sai na carta.
"""
import math

import numpy as np
from qgis.core import QgsExpressionContextUtils, QgsFeatureRequest, QgsMapToPixel, QgsPointXY, QgsRenderContext
from qgis.PyQt.QtGui import QColor, QImage, QPainter

MM = 300 / 25.4 / 1.5  # pixels por mm: 200 dpi bastam para saber se um símbolo toca o outro
LADO = 180             # janela de um símbolo de ponto: 23 mm

PONTOS = ("constr_edificacao_p", "constr_deposito_p", "constr_extracao_mineral_p", "constr_ocupacao_solo_p", "infra_elemento_energia_p",
          "infra_elemento_infraestrutura_p", "infra_pista_pouso_p", "elemnat_elemento_hidrografico_p", "elemnat_sumidouro_vertedouro_p",
          "elemnat_ponto_cotado_p", "edicao_simb_area_p", "edicao_simb_torre_energia_p")
AREAS = ("constr_edificacao_a", "constr_deposito_a")
OBRAS = ("infra_elemento_viario_l", "infra_barragem_l")  # ponte, bueiro, vau, túnel e barragem: o símbolo é maior que a linha


class Pegadas:
    """Desenha uma feição de cada vez e devolve os pixels cobertos, em coordenadas globais (coluna, linha)."""

    def __init__(self, camadas, escala, moldura_geom):
        self.escala, self.upp = escala, escala / MM  # unidades (m) por pixel
        self.cam = {c.name(): c for c in camadas}
        self.moldura = moldura_geom

    def _uma(self, lyr, rend, f):
        g = f.geometry()
        cx = g.boundingBox()
        p = g.centroid().asPoint() if g.type() == 0 else cx.center()
        w = LADO if g.type() == 0 else int(max(cx.width(), cx.height()) / self.upp) + LADO
        # o canto da janela cai na malha global, para as pegadas se compararem pixel a pixel
        c0, r0 = round(p.x() / self.upp) - w // 2, round(-p.y() / self.upp) - w // 2
        im = QImage(w, w, QImage.Format.Format_ARGB32)
        im.fill(QColor(0, 0, 0, 0))
        im.setDotsPerMeterX(round(MM * 1000))
        im.setDotsPerMeterY(round(MM * 1000))
        pt = QPainter(im)
        ctx = QgsRenderContext.fromQPainter(pt)
        ctx.setScaleFactor(MM)
        ctx.setRendererScale(self.escala * 1000)
        ctx.setMapToPixel(QgsMapToPixel(self.upp, (c0 + w / 2) * self.upp, -(r0 + w / 2) * self.upp, w, w, 0))
        ctx.expressionContext().appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(lyr))
        ctx.expressionContext().setFeature(f)
        rend.startRender(ctx, lyr.fields())
        rend.renderFeature(f, ctx)
        rend.stopRender(ctx)
        pt.end()
        b = im.constBits()
        b.setsize(im.sizeInBytes())
        a = np.frombuffer(b, np.uint8).reshape(w, im.bytesPerLine() // 4, 4)[:, :w, 3] > 60
        r, c = np.nonzero(a)
        return np.stack([c + c0, r + r0], 1)

    def de(self, classe, so=None):
        lyr = self.cam.get(classe)
        if lyr is None:
            return {}
        rend = lyr.renderer().clone()
        ped = QgsFeatureRequest().setFilterRect(self.moldura.boundingBox())
        if so is not None:
            ped = QgsFeatureRequest().setFilterFids(so)
        saida = {}
        for f in lyr.getFeatures(ped):
            if so is None and not f.geometry().intersects(self.moldura):
                continue
            p = self._uma(lyr, rend, f)
            if len(p):
                saida[classe, f.id()] = p, f
        return saida


def _engordar(p, folga):
    d = [(i, j) for i in range(-folga, folga + 1) for j in range(-folga, folga + 1) if i * i + j * j <= folga * folga]
    return np.unique(np.concatenate([p + x for x in d]), axis=0)


def _vazio(v):
    return v is None or str(v).strip() in ("", "NULL")


def _tipo(f):
    v = f["tipo"] if "tipo" in f.fields().names() else 0
    return 0 if _vazio(v) else int(v)


def _nome(f):
    v = f["nome"] if "nome" in f.fields().names() else None
    return "" if _vazio(v) else str(v)


FIXAS = ("elemnat_ponto_cotado_p", "elemnat_elemento_hidrografico_p", "elemnat_sumidouro_vertedouro_p") + OBRAS
BANDEIRA = {11: (5,), 15: (20,), 19: (6,), 20: (6,), 13: (6,)}  # tipo do símbolo de área -> centena do tipo da edificação


def _comum(classe, f):
    """Edificação que sai como quadradinho sem nome: some quando não cabe."""
    return classe == "constr_edificacao_p" and _tipo(f) == 0 and not _nome(f)


def _importancia(classe, f):
    if classe in AREAS:
        return 100
    if classe in FIXAS:
        return 95
    if classe == "edicao_simb_area_p":
        return 90
    if classe == "edicao_simb_torre_energia_p":  # enfeite da linha de energia, sem posição própria
        return 5
    if classe != "constr_edificacao_p":
        return 45
    if _comum(classe, f):
        return 0
    t = _tipo(f)
    grupo = 80 if t // 100 == 20 else 70 if t // 100 == 5 else 60 if t // 100 in (13, 17, 19, 21, 22, 24, 26, 29, 30) else 50 if t // 100 == 6 else 30
    return grupo + (3 if _nome(f) else 0)


def _mesma(a, b):
    """Duas representações da mesma coisa: mesmo nome, ou mesmo tipo com um dos dois sem nome."""
    na, nb = _nome(a).lower(), _nome(b).lower()
    return bool(na) and na == nb or _tipo(a) == _tipo(b) and _tipo(a) != 0 and (not na or not nb)


def separar(camadas, b, moldura_geom, escala, max_mm, folga_mm=0.2):
    """Nenhum símbolo sobre outro. Do mais importante ao menos importante, cada um ocupa o seu lugar; quem encosta em um já posto:

    1. sai, se for edificação comum sem nome, torre desenhada pelo editor ou repetição do que já está ali;
    2. anda o mínimo que o livra, até `max_mm` na carta, de preferência sem atravessar via;
    3. sai, se nem assim couber, e vai para o relatório.

    Quem sai continua no GeoPackage, com visivel = 2. Devolve o que foi feito."""
    from qgis.core import QgsGeometry, QgsSpatialIndex

    peg = Pegadas(camadas, escala, moldura_geom)
    todas = {}
    for c in PONTOS + AREAS + OBRAS:
        todas.update(peg.de(c))
    folga = max(1, round(folga_mm * MM))
    dono, areas = {}, {k: v for k, v in todas.items() if k[0] in AREAS}
    vias = b["infra_via_deslocamento_l"]
    ruas = {f.id(): f.geometry() for f in vias.getFeatures()}
    ix = QgsSpatialIndex(vias.getFeatures())
    r = {"movidos": [], "comuns": 0, "repetidos": 0, "torres": 0, "omitidos": [], "restam": 0}
    esconder, mover, apagar = {}, {}, {}

    def ocupar(k, p):
        for x in map(tuple, p.tolist()):
            dono.setdefault(x, k)

    def toca(p, livres=(), comum=False):
        encosta = set(map(tuple, p.tolist())) if comum else ()
        q = _engordar(p, folga) if len(p) else p
        c = {}
        for x in map(tuple, q.tolist()):
            o = dono.get(x)
            if comum and x not in encosta and o in todas and _comum(o[0], todas[o][1]):
                continue  # entre edificações comuns basta não encostar: casas vizinhas ficam mesmo juntas
            if o is not None and o not in livres:
                c[o] = c.get(o, 0) + 1
        return c

    # o número da rodovia é escrito pelo rótulo: reserva-se o lugar do escudo
    if "edicao_identificador_trecho_rod_p" in peg.cam:
        for f in peg.cam["edicao_identificador_trecho_rod_p"].getFeatures():
            for v in f.geometry().asMultiPoint() if f.geometry().isMultipart() else [f.geometry().asPoint()]:
                c, l = round(v.x() / peg.upp), round(-v.y() / peg.upp)
                n = int(1.6 * MM)
                ocupar(("edicao_identificador_trecho_rod_p", f.id()), np.array([(c + i, l + j) for i in range(-n, n + 1) for j in range(-n, n + 1)]))

    ordem = sorted(todas, key=lambda k: (-_importancia(k[0], todas[k][1]), k))
    for k in ordem:
        classe, fid = k
        p, f = todas[k]
        if classe in AREAS:
            ocupar(k, p)
            continue
        proprias = ()
        if classe == "edicao_simb_area_p":  # a bandeira fica sobre o prédio dela
            perto = [(f.geometry().distance(v[1].geometry()), _tipo(v[1]) // 100 not in BANDEIRA.get(_tipo(f), ()), a) for a, v in areas.items()
                     if f.geometry().distance(v[1].geometry()) < 3 * escala]
            proprias = (min(perto, key=lambda t: (t[1], t[0]))[2],) if perto else ()
        choque = toca(p, proprias, _comum(classe, f))
        if not choque or classe in FIXAS:
            r["restam"] += bool(choque)
            ocupar(k, p)
            continue
        if classe == "edicao_simb_area_p":
            if any(o[0] == classe and _tipo(todas[o][1]) == _tipo(f) for o in choque):  # prédios vizinhos da mesma escola: uma bandeira basta
                apagar.setdefault(classe, []).append(fid)
                r["repetidos"] += 1
                continue
        elif classe == "edicao_simb_torre_energia_p":
            esconder.setdefault(classe, []).append(fid)
            r["torres"] += 1
            continue
        elif _comum(classe, f):
            esconder.setdefault(classe, []).append(fid)
            r["comuns"] += 1
            continue
        elif any(o in todas and o[0] not in OBRAS and (_mesma(f, todas[o][1]) or classe == "constr_deposito_p" and o[0] == "constr_deposito_a"
                                 and todas[o][1].geometry().contains(f.geometry())) for o in choque):
            esconder.setdefault(classe, []).append(fid)
            r["repetidos"] += 1
            continue
        onde, melhor = f.geometry().centroid().asPoint(), None
        limite = max_mm * MM
        predio = set(map(tuple, todas[proprias[0]][0].tolist())) if proprias else None
        em_volta = visivel = None
        if predio:  # a bandeira não é posição: pode mudar de lado no prédio, desde que encoste nele e não suma no preto dele
            limite = 4 * MM
            em_volta = set(map(tuple, _engordar(todas[proprias[0]][0], 1).tolist()))
            if _tipo(f) in (11, 13, 19, 20):
                visivel = 0.9 * sum(x not in predio for x in map(tuple, p.tolist()))
        def da_via(pt):
            q = QgsGeometry.fromPointXY(pt)
            return min((ruas[i].distance(q) for i in ix.intersects(q.boundingBox().buffered(escala))), default=escala)

        antes = da_via(onde)
        for raio in np.arange(1, limite + 0.5, 1):
            if melhor is not None and raio > melhor[0]:
                break
            for ang in np.arange(0, 2 * math.pi, math.pi / 8):
                d = np.array([round(raio * math.cos(ang)), round(raio * math.sin(ang))])
                q = p + d
                if toca(q, proprias):
                    continue
                if predio:
                    q_ = set(map(tuple, q.tolist()))
                    if not em_volta & q_ or visivel is not None and len(q_ - predio) < visivel:
                        continue
                alvo = QgsPointXY(onde.x() + d[0] * peg.upp, onde.y() - d[1] * peg.upp)
                passo = QgsGeometry.fromPolylineXY([onde, alvo])
                atravessa = not predio and any(ruas[i].intersects(passo) for i in ix.intersects(passo.boundingBox()))
                depois = antes if predio else da_via(alvo)
                em_cima = depois < 0.7 * escala and depois < antes - 0.05 * escala  # não fugir de um símbolo para cima da via
                nota = math.hypot(*d) + 0.6 * MM * (atravessa or em_cima)
                if melhor is None or nota < melhor[0]:
                    melhor = nota, d, q
        if melhor is None:
            if classe == "edicao_simb_area_p":
                apagar.setdefault(classe, []).append(fid)
            else:
                esconder.setdefault(classe, []).append(fid)
            por = todas[max(choque, key=choque.get)][1] if max(choque, key=choque.get) in todas else None
            r["omitidos"].append({"classe": classe, "nome": _nome(f), "tipo": _tipo(f), "onde": [round(onde.x()), round(onde.y())],
                                  "junto_de": (_nome(por) or f"tipo {_tipo(por)}") if por is not None else "número da rodovia"})
            continue
        _, d, q = melhor
        ocupar(k, q)
        g = QgsGeometry(f.geometry())
        g.translate(d[0] * peg.upp, -d[1] * peg.upp)
        mover.setdefault(classe, {})[fid] = g
        r["movidos"].append({"classe": classe, "nome": _nome(f), "tipo": _tipo(f), "onde": [round(onde.x()), round(onde.y())],
                             "mm": round(math.hypot(*d) / MM, 2)})
    for c, ids in esconder.items():
        i = b[c].fields().indexOf("visivel")
        b[c].dataProvider().changeAttributeValues({n: {i: 2} for n in ids})
    for c, m in mover.items():
        b[c].dataProvider().changeGeometryValues(m)
    for c, ids in apagar.items():
        b[c].dataProvider().deleteFeatures(ids)
    return r
