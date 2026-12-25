# -*- coding: utf-8 -*-
"""Pontes encostadas no símbolo da via, como pede a ET-RDG (classe Ponte, 1.8.12).

Depois da generalização, a linha da ponte e a da via deixam de coincidir: o símbolo sai torto ou estreito em relação à
via. Aqui a ponte passa a ser um trecho da própria via, com a largura do símbolo dela. O corte ou aterro para onde a
ponte começa.
"""
from qgis.core import QgsFeatureRequest, QgsGeometry, QgsSpatialIndex, QgsWkbTypes

PONTES = (201, 202, 203, 204, 301, 302, 303)
CORTE_ATERRO = (26, 27)


def largura_do_simbolo(via):
    """Largura total, em mm, com que o estilo oficial desenha a via."""
    tipo, pavimentada = via["tipo"], via["revestimento"] == 3
    pronta = via["situacao_fisica"] in (0, 3)
    faixas = str(via["nr_faixas"] or "")
    faixas = int(faixas) if faixas.isdigit() else 2
    if tipo in (2, 4):
        if via["canteiro_divisorio"] == 1:
            return 1.25 if pronta else 1.1
        if not pronta:
            return 0.7
        if not pavimentada and via["trafego"] != 1:
            return 0.5
        return 0.9 if faixas >= 4 else 0.5 if faixas == 1 else 0.7
    if tipo == 5:
        return 0.5 if pronta else 0.7
    return {3: 0.25, 6: 0.2}.get(tipo, 0.5)


def _trecho(linha, a, z):
    """Pedaço da linha entre duas distâncias medidas ao longo dela."""
    return QgsGeometry(linha.constGet().curveSubstring(a, z))


def _simples(g):
    g = QgsGeometry(g)
    g.convertToSingleType()
    return g


def _multi(g):
    g = QgsGeometry(g)
    g.convertToMultiType()
    return g


def ajustar(b, escala, minimo_mm=1.5, alcance_mm=0.5):
    """alcance_mm: distância, na carta, até onde se aceita que a ponte pertence à via."""
    lyr, vias = b["infra_elemento_viario_l"], b["infra_via_deslocamento_l"]
    pontes = [f for f in lyr.getFeatures() if f["tipo"] in PONTES]
    if not pontes:
        return 0
    mm = escala
    ix = QgsSpatialIndex(vias.getFeatures(QgsFeatureRequest().setNoAttributes()))
    # emendas entre trechos da mesma via não podem cortar a ponte
    fv = {f.id(): f for f in vias.getFeatures()}
    il, geo, atr, postas, fora = lyr.fields().indexOf("largura_simbologia"), {}, {}, [], []
    for f in sorted(pontes, key=lambda p: (not p["nome"], -p.geometry().length())):
        g = _simples(f.geometry())
        zona = g.buffer(alcance_mm * mm, 6)
        perto = [(fv[i], fv[i].geometry().intersection(zona).length()) for i in ix.intersects(zona.boundingBox())]
        perto = [p for p in perto if p[1] > 0]
        if perto:
            via = max(perto, key=lambda p: p[1])[0]
            largura = largura_do_simbolo(via)
            atr[f.id()] = {il: largura}
            mesmas = [v.geometry() for v in fv.values() if v["tipo"] == via["tipo"] and
                      v.geometry().boundingBox().intersects(zona.boundingBox().buffered(40 * mm))]
            eixo = QgsGeometry.unaryUnion(mesmas).mergeLines()
            partes = [QgsGeometry(p) for p in eixo.asGeometryCollection()] if eixo.isMultipart() else [eixo]
            meio = g.interpolate(g.length() / 2)
            eixo = max(partes, key=lambda p: (p.intersection(zona).length(), -p.distance(meio)))
            pts = [QgsGeometry.fromPointXY(p) for p in (g.asPolyline()[0], g.asPolyline()[-1])]
            a, z = sorted(eixo.lineLocatePoint(eixo.nearestPoint(p)) for p in pts)
            c = (a + z) / 2
            meia = (z - a) / 2
            if escala > 25:  # na carta generalizada, a ponte curta vira um borrão sobre a via
                meia = max(meia, minimo_mm * mm / 2)
            a, z = max(0, c - meia), min(eixo.length(), c + meia)
            if z - a > 0.5 * g.length() and eixo.distance(meio) <= alcance_mm * mm:
                novo = _trecho(eixo, a, z)
                if not novo.isEmpty():
                    g = novo
                    geo[f.id()] = _multi(g)
        # duas pistas que a generalização juntou deixam duas pontes no mesmo lugar
        if any(g.buffer(0.4 * mm, 4).intersection(o).length() > 0.6 * min(g.length(), o.length()) for o in postas):
            if escala > 25 and not f["nome"]:
                fora.append(f.id())
                continue
        postas.append(g)
    lyr.dataProvider().changeGeometryValues({k: v for k, v in geo.items() if k not in fora})
    lyr.dataProvider().changeAttributeValues({k: v for k, v in atr.items() if k not in fora})
    if fora:
        lyr.dataProvider().deleteFeatures(fora)
    lyr.reload()
    # os traços de corte e aterro param na ponta da ponte
    alt = b["infra_alteracao_fisiografica_antropica_l"]
    vao = QgsGeometry.unaryUnion([p.buffer(1.0 * mm, 6) for p in postas])
    mud, some = {}, []
    for f in alt.getFeatures():
        if f["tipo"] not in CORTE_ATERRO or not f.geometry().intersects(vao):
            continue
        resto = f.geometry().difference(vao)
        partes = [p for p in resto.asGeometryCollection() if p.type() == QgsWkbTypes.LineGeometry and p.length() > 1.0 * mm] \
            if not resto.isEmpty() else []
        if partes:
            mud[f.id()] = _multi(QgsGeometry.collectGeometry(partes))
        else:
            some.append(f.id())
    alt.dataProvider().changeGeometryValues(mud)
    alt.dataProvider().deleteFeatures(some)
    alt.reload()
    return len(geo)
