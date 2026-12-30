# -*- coding: utf-8 -*-
"""Etapa 3: escolhe os nomes, abrevia e coloca cada um no lugar.

O resultado fica gravado nos atributos oficiais de edição (texto_edicao, label_x,
label_y, justificativa_txt). Quem abrir o GeoPackage no QGIS com o Ferramentas de
Edição pode mover qualquer nome à mão, como faria numa carta comum.
"""
import json
import math
import os
import re
import unicodedata

import numpy as np
from osgeo import gdal
from qgis.core import NULL, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsWkbTypes

import grade
import simbolos
import montar as mt
import obstaculos as ob
import posicao as ps
from completar import populacao
from textos import REGRAS, nome_proprio, quebrar, texto_da_carta

CLASSES = ("constr_edificacao_a", "constr_edificacao_p", "constr_deposito_a", "constr_deposito_p", "constr_ocupacao_solo_a",
           "constr_ocupacao_solo_p", "constr_extracao_mineral_a", "constr_extracao_mineral_p", "infra_elemento_energia_a",
           "infra_elemento_infraestrutura_p", "llp_localidade_p", "constr_area_uso_especifico_a")
# nomes que o estilo oficial poria sobre a feição; o texto vem pronto do vetor. (corpo, fonte, prioridade, aceita ficar na água)
PRONTOS = {
    "elemnat_ponto_cotado_p": (8, "Condensed", 5, False),
    "infra_elemento_viario_l": (6, "CondensedItalic", 2.4, True),
    "infra_pista_pouso_l": (7, "Condensed", 2.2, False),
    "elemnat_ilha_a": (6, "CondensedItalic", 2.0, True),
    "elemnat_toponimo_fisiografico_natural_p": (7, "CondensedItalic", 1.6, True),
    "elemnat_elemento_hidrografico_p": (6, "Condensed", 1.8, True),
    "constr_ocupacao_solo_l": (6, "Condensed", 1.2, False),
    "infra_elemento_infraestrutura_l": (6, "Condensed", 1.2, False),
}
PX_MM = 300 / 25.4
# tolerância em pixels: o halo do desenho e o serrilhado das máscaras encostam na caixa do nome
TOLERA = 3


def _vazio(v):
    return v is None or v == NULL or str(v).strip() == ""


def _chave_nome(texto):
    """Mesmo nome com grafia diferente em duas folhas ("Grota Olho D' Água", "Grota Olho D'água") tem a mesma chave."""
    t = unicodedata.normalize("NFD", str(texto).lower())
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"[-\n]", " ", t)).replace(" ", "")


def _palavras(texto):
    t = unicodedata.normalize("NFD", str(texto).lower())
    return set(re.sub(r"[^a-z0-9 ]", "", re.sub(r"[-\n]", " ", t)).split())


class _Tela:
    """Conversão entre UTM e pixel do desenho da folha."""

    def __init__(self, tif):
        ds = gdal.Open(tif)
        self.g = ds.GetGeoTransform()
        self.inv = gdal.InvGeoTransform(self.g)
        self.img = np.moveaxis(ds.ReadAsArray()[:3], 0, 2)

    def px(self, x, y):
        i = self.inv
        return i[0] + i[1] * x + i[2] * y, i[3] + i[4] * x + i[5] * y

    def utm(self, c, r):
        g = self.g
        return g[0] + g[1] * c + g[2] * r, g[3] + g[4] * c + g[5] * r

    def caixa(self, geom):
        r = geom.boundingBox()
        p = [self.px(x, y) for x in (r.xMinimum(), r.xMaximum()) for y in (r.yMinimum(), r.yMaximum())]
        return min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)


def _desenhos(comp, pasta):
    """Carta sem nomes, os textos que não são colocados aqui (vegetação à parte) e as máscaras do que não se cobre."""
    cam = comp._obra.camadas_carta
    lig = {c.id() for c in cam if c.labeling() is not None and c.labelsEnabled()}
    nossas = set(CLASSES) | set(PRONTOS) | {"llp_limite_especial_a", "cobter_massa_dagua_a", "elemnat_trecho_drenagem_l"}

    def tela(nome):
        t = _Tela(mt._imagem(comp, os.path.join(pasta, nome + ".tif"), 300))
        for e in (".tif", ".tfw", ".tif.aux.xml"):
            if os.path.exists(os.path.join(pasta, nome + e)):
                os.remove(os.path.join(pasta, nome + e))
        return t

    mt._rotulos(cam, lambda c: False)
    a = tela("_sem")
    masc = ob.mascaras(comp, lambda: tela("_grupo").img)
    mt._rotulos(cam, lambda c: c.id() in lig and c.name() not in nossas and c.name() not in ("edicao_simb_vegetacao_p", "edicao_grid_numerico_p"))
    b = tela("_fixos")
    mt._rotulos(cam, lambda c: c.id() in lig)
    fixo = (np.abs(b.img.astype(np.int16) - a.img).max(2) > 40).astype(np.uint8)
    return a, fixo, masc


def _agrupar(itens, escala=25):
    """Um complexo com vários prédios de mesmo nome recebe o nome uma vez só."""
    fica, porchave = [], {}
    for it in itens:
        porchave.setdefault((_chave_nome(it["texto"]), it["grupo"] == "local"), []).append(it)
    for lista in porchave.values():
        generico = lista[0]["texto"].isupper() and len(lista[0]["texto"]) < 9
        raio = (60 if generico else 1500) * 25 / escala
        resto = list(lista)
        while resto:
            semente = resto[0]
            grupo = [i for i in resto if math.hypot(i["cx"] - semente["cx"], i["cy"] - semente["cy"]) <= raio]
            mx, my = np.mean([i["cx"] for i in grupo]), np.mean([i["cy"] for i in grupo])
            fica.append(min(grupo, key=lambda i: math.hypot(i["cx"] - mx, i["cy"] - my) - (40 if i["classe"].endswith("_a") else 0)))
            resto = [i for i in resto if i not in grupo]
    return fica


def _um_por_feicao(itens, encosta):
    """Ponte, pista, praia ou ilha que a junção das folhas deixou em pedaços recebe o nome uma vez na carta.

    São a mesma feição: os pedaços de mesmo nome e os pedaços encostados em que um nome contém o outro ("Ponte Siqueira
    Campos" e "Ponte Governador José Wilson Siqueira Campos"). Fica o nome mais completo, no pedaço maior.
    """
    dono = list(range(len(itens)))

    def raiz(i):
        while dono[i] != i:
            i = dono[i]
        return i

    for i, a in enumerate(itens):
        for j in range(i):
            c = itens[j]
            if a["classe"] != c["classe"]:
                continue
            pa, pc = _palavras(a["texto"]), _palavras(c["texto"])
            if _chave_nome(a["texto"]) == _chave_nome(c["texto"]) or \
                    (min(len(pa), len(pc)) > 1 and (pa <= pc or pc <= pa) and a["geom"].distance(c["geom"]) <= encosta):
                dono[raiz(i)] = raiz(j)
    grupos = {}
    for i, it in enumerate(itens):
        grupos.setdefault(raiz(i), []).append(it)
    fica = []
    for g in grupos.values():
        maior = max(g, key=lambda i: (i["geom"].area(), i["geom"].length()))
        nome = max((i["texto"] for i in g), key=len)
        fica.append({**maior, "texto": nome, "nome": nome})
    return fica, len(itens) - len(fica)


def _selecionar(itens, corte=0.4):
    """Chance de o nome ir para a carta, aprendida das folhas de treino; tira os improváveis."""
    d = json.load(open(os.path.join(ps.AQUI, "pesos_selecao.json"), encoding="utf-8"))
    pos = np.array([(i["cx"], i["cy"]) for i in itens]) if itens else np.zeros((0, 2))
    fica, fora = [], []
    for it in itens:
        viz = (np.hypot(pos[:, 0] - it["cx"], pos[:, 1] - it["cy"]) < 250).sum() - 1
        cat = it["grupo"] if it["grupo"] in ("local", "rural") else str(int(it["tipo"]) // 100) if it["classe"].startswith("constr_ed") else "outro"
        z = (d["constante"] + d["vizinhos_250px_por5"] * viz / 5 + d["letras_acima_de_20_por10"] * max(0, len(it["texto"]) - 20) / 10
             + d["poligono"] * it["classe"].endswith("_a") + d["peso_categoria"] * d["categoria"].get(cat, 0))
        p = 1 / (1 + math.exp(-z))
        if it["prioridade"] < 5:
            it["prioridade"] = 0.5 + 2 * p
        (fica if p >= corte or it["prioridade"] == 5 else fora).append(it)
    return fica, fora


def _escolher(itens, fundo, pesos, alcance=48, tracos=0.05, varreduras=6):
    """Escolha conjunta das posições: melhora um nome por vez, dado onde estão os outros.

    Uma posição que cobre edificação, outro símbolo, outro texto ou água não entra na disputa. Cruzar a grade, linha de
    energia, limite ou via custa caro, mas é aceito quando não há lugar melhor.
    """
    centros = np.array([(i["cx"], i["cy"]) for i in itens]) if itens else np.zeros((0, 2))
    for it in itens:
        d = np.hypot(centros[:, 0] - it["cx"], centros[:, 1] - it["cy"])
        outras = centros[(d > 3) & (d < 500)]
        C = []
        pronto = it["texto"].count("\n") + 1
        for nl in (1, 2, 3):
            if pronto > 1 or it.get("linhas"):
                q = it["texto"] if nl == pronto else None
            else:
                q = quebrar(it["texto"], nl)
            if q is None or (nl == 3 and pronto == 1 and len(it["texto"]) < 24):
                continue
            w, h = ps.medir(q, it["fonte"])
            cands = [c for cx in it.get("caixas", [it["caixa"]]) for c in ps.candidatas(cx, w, h, alcance)]
            x, y, F = ps.atributos(cands, w, h, nl, fundo, it["caixa"], outras)

            def cobre(plano):
                return ps.soma(fundo[plano], x - 2, y - 2, x + w + 2, y + h + 2)

            ruim = (cobre("simbolo") > TOLERA) | (cobre("texto_fixo") > TOLERA) | (cobre("energia_l") > 0)
            if not it.get("forcar"):
                ruim |= cobre("traco") > (0 if it["classe"] == "infra_elemento_viario_l" else tracos * w * h)
            if not it.get("na_agua"):
                ruim |= cobre("rio") > TOLERA
            nota = F @ pesos[it["grupo"]] - 3.0 * (cobre("grade") > TOLERA) - 0.5 * (cobre("traco") > TOLERA) - 15.0 * cobre("traco") / (w * h)
            if it.get("forcar"):
                # número de cota: o mais perto possível do ponto, à direita ou acima
                lado, desl = np.array([c[3] for c in cands]), F[:, ps.CAMPOS.index("deslocamento")]
                nota = -20.0 * ruim - 2.0 * F[:, ps.CAMPOS.index("folga")] - 2.0 * (cobre("grade") > TOLERA) \
                    - 25.0 * cobre("traco") / (w * h) - 0.3 * desl - 0.4 * (lado == "E") - 0.2 * (lado == "B") - 30.0 * (lado == "C")
                ruim = np.zeros(len(ruim), bool)
            for j in np.flatnonzero(~ruim & (cobre("fora") == 0)):
                C.append((nota[j], x[j], y[j], w, h, q, cands[j][3]))
        C.sort(key=lambda c: -c[0])
        C = C[:150]
        it["cand"] = C
        it["B"] = np.array([(c[1] - 5, c[2] - 5, c[1] + c[3] + 5, c[2] + c[4] + 5) for c in C]) if C else np.zeros((0, 4))
        it["U"] = np.array([c[0] for c in C])
        it["j"] = 0 if C else None
    presos = [i for i in itens if i["j"] is None]
    itens = [i for i in itens if i["j"] is not None]
    itens.sort(key=lambda i: -i["prioridade"])
    n = len(itens)
    atual = np.array([i["B"][0] for i in itens]) if n else np.zeros((0, 4))
    peso = np.array([i["prioridade"] for i in itens])
    ativos = np.ones(n, bool)

    def sobre(B, T):
        w = np.minimum(B[:, None, 2], T[None, :, 2]) - np.maximum(B[:, None, 0], T[None, :, 0])
        h = np.minimum(B[:, None, 3], T[None, :, 3]) - np.maximum(B[:, None, 1], T[None, :, 1])
        return (w > 0) & (h > 0)

    def passada():
        mud = 0
        for i, it in enumerate(itens):
            if not ativos[i]:
                continue
            viz = np.flatnonzero(ativos & (np.abs(atual[:, 0] - atual[i, 0]) < 1500) & (np.abs(atual[:, 1] - atual[i, 1]) < 400))
            viz = viz[viz != i]
            custo = (sobre(it["B"], atual[viz]) * (4 + 4 * peso[viz])[None]).sum(1) if len(viz) else 0
            j = int(np.argmax(it["U"] - custo))
            if j != it["j"]:
                it["j"], mud = j, mud + 1
                atual[i] = it["B"][j]
        return mud

    for _ in range(varreduras):
        if not passada():
            break
    # o que ainda se sobrepõe sai: primeiro o menos importante
    fora = []
    for i in range(n - 1, -1, -1):
        viz = np.flatnonzero(ativos)
        viz = viz[viz != i]
        if len(viz) and not itens[i].get("forcar") and sobre(atual[i][None], atual[viz]).any():
            ativos[i] = False
            fora.append(i)
    passada()
    for i in reversed(fora):  # tenta devolver, agora com mais espaço
        it = itens[i]
        livre = ~sobre(it["B"], atual[ativos]).any(1) if ativos.any() else np.ones(len(it["B"]), bool)
        bons = np.flatnonzero(livre)
        if len(bons):
            it["j"] = max(bons, key=lambda j: it["U"][j])
            atual[i] = it["B"][it["j"]]
            ativos[i] = True
    return [it for i, it in enumerate(itens) if ativos[i]], [it for i, it in enumerate(itens) if not ativos[i]] + presos


def _corpo_area(geom_mm2):
    for lim, pt in ((770, 6), (2300, 7), (3600, 8), (5200, 9), (9800, 10), (16650, 12), (25000, 14), (36000, 16)):
        if geom_mm2 <= lim:
            return pt
    return 18


def _areas_especiais(b, tela, fundo, moldura_geom, escala, tracos):
    """Só a unidade que ocupa a maior parte da folha recebe nome, em até 3 linhas, no lugar mais limpo em terra.

    Vale a mesma proibição dos demais nomes: nada sobre água, símbolo, linha de energia ou outro texto (número da grade
    incluído). Sem lugar assim, o nome não entra. Devolve (itens colocados, itens sem lugar).
    """
    lyr = b["llp_limite_especial_a"]
    k = [f.name() for f in lyr.fields()]
    mud = {f.id(): {k.index("texto_edicao"): None} for f in lyr.getFeatures()}
    partes = [(f, f.geometry().intersection(moldura_geom)) for f in lyr.getFeatures() if not _vazio(f["nome"])]
    postos, fora = [], []
    if partes:
        f, g = max(partes, key=lambda p: p[1].area())
        # corpo 10 no treino, mesmo em área maior que o limite da norma para 18
        texto = texto_da_carta(f["nome"], classe="llp_limite_especial_a")
        item = {"texto": texto, "nome": str(f["nome"]), "classe": "llp_limite_especial_a"}
        # longe das manchas urbanas, onde o nome cobriria outros
        urbana = [u.geometry() for u in b["cobter_area_edificada_a"].getFeatures()]
        livre = g.difference(QgsGeometry.unaryUnion(urbana).buffer(4 * escala, 4)) if urbana else g
        motores = []
        for area in (livre, g):
            if not area.isEmpty():
                motores.append(QgsGeometry.createGeometryEngine(area.constGet()))
                motores[-1].prepareGeometry()
        x0, y0, x1, y1 = tela.caixa(g)
        ideal = 3 if len(texto) > 34 else 2 if len(texto) > 16 else 1
        # folga em pixels: 1,2 mm, porque os acentos passam da caixa medida. Sem lugar no corpo 10, tenta menor
        for corpo, folga in ((10, 14), (8, 12), (7, 10)):
            fnt = ps.fonte("Condensed", corpo)
            cands = []
            for nl in (1, 2, 3):
                q = quebrar(texto, nl)
                if q is None:
                    continue
                w, h = ps.medir(q, fnt)
                xs, ys = np.meshgrid(np.arange(x0 + 20, x1 - w - 20, 20), np.arange(y0 + 20, y1 - h - 20, 20))
                xs, ys = xs.ravel(), ys.ravel()
                if not len(xs):
                    continue

                def cobre(plano, m=folga):
                    return ps.soma(fundo[plano], xs - m, ys - m, xs + w + m, ys + h + m)

                bom = np.ones(len(xs), bool)
                for plano in ("simbolo", "texto_fixo", "energia_l", "rio", "fora"):
                    bom &= cobre(plano) <= (0 if plano == "fora" else TOLERA)
                bom &= cobre("traco") <= tracos * w * h
                nota = sum(p * ps.soma(fundo[c], xs - 10, ys - 10, xs + w + 10, ys + h + 10) / (w * h) * 10 for c, p in
                           (("cheio", -4), ("linha", -4), ("curva", -1)))
                nota = nota - 3.0 * (cobre("grade") > TOLERA) - 0.3 * abs(nl - ideal)
                nota = nota - 0.4 * np.hypot((xs + w / 2 - (x0 + x1) / 2) / (x1 - x0), (ys + h / 2 - (y0 + y1) / 2) / (y1 - y0))
                cands += [(float(nota[j]), float(xs[j]), float(ys[j]), w, h, q, "C") for j in np.flatnonzero(bom)]
            cands.sort(key=lambda c: -c[0])
            for mot, c in ((m, c) for m in motores for c in cands):
                _, x, y, w, h, q, _ = c
                cantos = [QgsPointXY(*tela.utm(x + a * w, y + e * h)) for a, e in ((0, 0), (1, 0), (1, 1), (0, 1))]
                quadro = QgsGeometry.fromPolygonXY([cantos])  # em variável: o motor guarda só o ponteiro
                if mot.contains(quadro.constGet()):
                    ux, uy = tela.utm(x, y + h + 8)
                    mud[f.id()] = {k.index("texto_edicao"): q, k.index("label_x"): float(ux), k.index("label_y"): float(uy),
                                   k.index("tamanho_txt"): corpo, k.index("justificativa_txt"): 2}
                    postos.append({**item, "cand": [c], "j": 0})
                    break
            if postos:
                break
        if not postos:
            fora.append(item)
    lyr.dataProvider().changeAttributeValues(mud)
    return postos, fora


def _localidades(b, tela, fundo, moldura_geom, escala, alcance_mm=(8, 16, 30)):
    """Nome de cidade, vila e povoado: entra sempre, antes dos outros, perto do ponto e de preferência na mancha urbana.

    O nome em destaque pode cobrir rua, como nas cartas finais. Não cobre água, linha de energia nem outro texto; símbolo,
    só quando não há lugar sem nenhum, e então no ponto em que cobre menos. Os demais nomes desviam dele.
    """
    lyr = b["llp_localidade_p"]
    postos = []
    for f in sorted((f for f in lyr.getFeatures() if f["tipo"] in range(1, 8) and not _vazio(f["nome"])), key=lambda f: f["tipo"]):
        g = f.geometry()
        if ("visivel" in f.fields().names() and f["visivel"] == 2) or not g.intersects(moldura_geom):
            continue
        cidade = f["tipo"] in (1, 2, 3)
        texto = nome_proprio(f["nome"])
        if cidade and populacao(f) >= 100000:  # ET-RDG, 1.4.5: caixa alta a partir de 100 mil habitantes
            texto = texto.upper()
        fnt = ps.fonte("CondensedBold" if cidade else "Condensed", 10 if f["tipo"] < 5 else 8)
        c, r = tela.px(*g.centroid().asPoint())
        escolhido = None
        for alcance in alcance_mm:
            cands = []
            for nl in (1, 2):
                q = quebrar(texto, nl)
                if q is None:
                    continue
                w, h = ps.medir(q, fnt)
                d = np.arange(-alcance * PX_MM, alcance * PX_MM + 1, 8)
                xs, ys = np.meshgrid(c - w / 2 + d, r - h / 2 + d)
                xs, ys = xs.ravel(), ys.ravel()

                def cobre(plano, m=8):
                    return ps.soma(fundo[plano], xs - m, ys - m, xs + w + m, ys + h + m)

                bom = (cobre("fora") == 0) & (cobre("rio") <= TOLERA) & (cobre("energia_l") == 0) & (cobre("texto_fixo") <= TOLERA)
                for o in postos:
                    _, ox, oy, ow, oh = o["cand"][0][:5]
                    bom &= (xs > ox + ow + 12) | (xs + w < ox - 12) | (ys > oy + oh + 12) | (ys + h < oy - 12)
                longe = np.hypot(xs + w / 2 - c, ys + h / 2 - r) / PX_MM
                nota = -0.15 * longe - 8 * cobre("traco") / (w * h) - 1.0 * (cobre("grade") > TOLERA) + 3 * cobre("urbana") / (w * h) - 0.3 * (nl == 2)
                simb = cobre("simbolo", 4)
                cands += [(float(nota[j]), float(xs[j]), float(ys[j]), w, h, q, "C", float(simb[j])) for j in np.flatnonzero(bom)]
            limpas = [k for k in cands if k[7] <= TOLERA]
            if limpas:
                escolhido = max(limpas)
                break
            if cands and alcance == alcance_mm[-1]:
                escolhido = min(cands, key=lambda k: (k[7], -k[0]))
        if escolhido:
            postos.append({"classe": "llp_localidade_p", "fid": f.id(), "texto": texto, "nome": str(f["nome"]), "fonte": fnt,
                           "cand": [escolhido[:7]], "j": 0})
    return postos


def _setas(nomes, principais, trechos, agua, moldura_geom, escala, evitar, faixa_mm):
    """Seta de corrente só onde o rio cruza a borda da folha, do lado de dentro.

    Uma por travessia. O sentido é o da linha original do trecho, que na EDGV vai da nascente para a foz.
    """
    mm = escala
    contorno = moldura_geom.convertToType(QgsWkbTypes.LineGeometry, True)
    margem = QgsGeometry(agua.constGet().boundary())
    setas = []
    for nome in principais:
        linhas = nomes[nome]
        tronco = QgsGeometry.unaryUnion(linhas).mergeLines()
        pontos = []
        for p in (tronco.asGeometryCollection() if tronco.isMultipart() else [tronco]):
            if p.length() < faixa_mm[1] * mm:
                continue
            encontro = contorno.intersection(p)
            cruza = [QgsPointXY(v.x(), v.y()) for v in encontro.vertices()] if not encontro.isEmpty() else []
            # o vetor da folha termina na moldura e pode parar um pouco antes dela
            pts = p.asPolyline()
            cruza += [v for v in (pts[0], pts[-1]) if contorno.distance(QgsGeometry.fromPointXY(v)) < 1.0 * mm]
            pontos += [(p, v) for v in cruza]
        for p, v in pontos:
            # a linha submersa do afluente, já dentro do rio principal, não diz para onde corre a água dali
            if nome in trechos and trechos[nome].distance(QgsGeometry.fromPointXY(v)) > 10 * mm:
                continue
            onde = p.lineLocatePoint(QgsGeometry.fromPointXY(v))
            melhor = None
            for sentido in (1, -1):
                for d in np.arange(faixa_mm[0], faixa_mm[1], 2.0):
                    s = onde + sentido * d * mm
                    if not 0 < s < p.length():
                        break
                    eixo, antes = p.interpolate(s).asPoint(), p.interpolate(max(0, s - 2 * mm)).asPoint()
                    az = math.radians(antes.azimuth(eixo) + 90)
                    for lado in (0, 4, -4, 7, -7, 10, -10, 14, -14):  # sai do eixo quando há limite ou obra nele
                        c = QgsGeometry.fromPointXY(QgsPointXY(eixo.x() + lado * mm * math.sin(az), eixo.y() + lado * mm * math.cos(az)))
                        if not moldura_geom.contains(c) or not agua.contains(c):
                            continue
                        borda, folga = contorno.distance(c) / mm, margem.distance(c) / mm
                        if borda < faixa_mm[0] * 0.8 or folga < 1.5:
                            continue
                        livre = evitar.distance(c) / mm if not evitar.isEmpty() else 99
                        nota = min(livre, 4) * 4 + min(folga, 4) * 2 - 0.3 * borda - 0.2 * abs(lado)
                        if melhor is None or nota > melhor[0]:
                            melhor = (nota, c)
            if melhor is None or any(melhor[1].distance(s[0]) < 40 * mm for s in setas):
                continue
            c = melhor[1]
            g = min(linhas, key=c.distance)
            g = QgsGeometry(g)
            g.convertToSingleType()
            s = g.lineLocatePoint(c)
            a, z = g.interpolate(max(0, s - 2 * mm)), g.interpolate(min(g.length(), s + 2 * mm))
            setas.append((c, {"simb_rot": round(a.asPoint().azimuth(z.asPoint())) % 360}))
    return setas


def _curva_suave(t, letras):
    """Acima de 25 graus de uma letra para a outra o QGIS desiste da curva e escreve na horizontal, noutro lugar."""
    n = max(4, letras)
    e = [t.interpolate(t.length() * min(q / n, 0.9999)).asPoint() for q in range(n + 1)]
    rumo = np.unwrap([math.atan2(q.y() - p.y(), q.x() - p.x()) for p, q in zip(e, e[1:])])
    return len(rumo) < 2 or np.abs(np.diff(rumo)).max() < math.radians(16)


def _curso_curto(nome):
    """As abreviações que o Ferramentas de Edição usa no nome de curso d'água de margem simples."""
    return re.sub(r"^Ribeirão\b", "Rib", re.sub(r"^Córrego\b", "Corr", nome))


def _entre_margens(t, margem, alcance):
    """O nome do braço tem de estar entre duas margens: numa enseada larga do lago ele parece o nome do lago."""
    for q in (0.05, 0.5, 0.95):
        c, a, z = (t.interpolate(t.length() * min(max(k, 0), 0.9999)).asPoint() for k in (q, q - 0.05, q + 0.05))
        d = max(a.distance(z), 1e-6)
        nx, ny = -(z.y() - a.y()) / d * alcance, (z.x() - a.x()) / d * alcance
        lados = [QgsGeometry.fromPolylineXY([c, QgsPointXY(c.x() + k * nx, c.y() + k * ny)]).intersection(margem) for k in (1, -1)]
        if any(g.isEmpty() for g in lados) or sum(g.distance(QgsGeometry.fromPointXY(c)) for g in lados) > alcance:
            return False
    return True


def _reta_no_rumo(linha, comp):
    a, z, m = (linha.interpolate(linha.length() * q).asPoint() for q in (0, 0.9999, 0.5))
    d = max(a.distance(z), 1e-6)
    ux, uy = (z.x() - a.x()) / d * comp / 2, (z.y() - a.y()) / d * comp / 2
    cx, cy = ((a.x() + z.x()) / 2 + m.x()) / 2, ((a.y() + z.y()) / 2 + m.y()) / 2
    return QgsGeometry.fromPolylineXY([QgsPointXY(cx - ux, cy - uy), QgsPointXY(cx + ux, cy + uy)])


def _meio_da_agua(linha, onde, margem, mm):
    """Leva a linha submersa para o meio do braço e a suaviza."""
    p = linha.simplify(2 * mm)
    n = int(p.length() / mm)
    if n < 12:
        return linha
    pts = []
    for q in range(n + 1):
        a, z = (p.interpolate(min(max(q + d, 0), n) * p.length() / n * 0.9999).asPoint() for d in (-2, 2))
        c, d = p.interpolate(q * p.length() / n * 0.9999).asPoint(), max(a.distance(z), 1e-6)
        nx, ny = -(z.y() - a.y()) / d, (z.x() - a.x()) / d
        melhor = (-1, c)
        for k in np.arange(-8, 8.1, 1.0):
            v = QgsGeometry.fromPointXY(QgsPointXY(c.x() + nx * k * mm, c.y() + ny * k * mm))
            if onde.contains(v):
                f = min(margem.distance(v), 6 * mm) - 0.05 * abs(k) * mm
                if f > melhor[0]:
                    melhor = (f, v.asPoint())
        pts.append((melhor[1].x(), melhor[1].y()))
    a = np.array(pts)
    for _ in range(3):  # média móvel, com as pontas repetidas
        e = np.vstack([a[:1]] * 4 + [a] + [a[-1:]] * 4)
        a = np.stack([np.convolve(e[:, i], np.ones(9) / 9, "valid") for i in (0, 1)], 1)
    return QgsGeometry.fromPolylineXY([QgsPointXY(*v) for v in a])


def _vertices(g):
    denso = g.densifyByCount(1)  # precisa de nome: os vértices apontam para dentro dela
    return [QgsGeometry.fromPointXY(QgsPointXY(v)) for v in denso.vertices()]


CURSOS = {"rio", "ribeirao", "corrego", "riacho", "igarape", "arroio", "sanga"}


def _eixo_do_poligono(g, mm):
    """Reta que passa pelo ponto mais largo da água, no rumo em que ela é mais comprida; None se não houver polígono."""
    partes = [p for p in (g.asGeometryCollection() if g.isMultipart() else [g]) if p.type() == 2 and not p.isEmpty()]
    if not partes:
        return None
    g = max(partes, key=lambda p: p.area())
    c = g.poleOfInaccessibility(mm)[0].asPoint()
    melhor = None
    for grau in range(0, 180, 5):
        dx, dy = math.cos(math.radians(grau)) * 1e5, math.sin(math.radians(grau)) * 1e5
        reta = QgsGeometry.fromPolylineXY([QgsPointXY(c.x() - dx, c.y() - dy), QgsPointXY(c.x() + dx, c.y() + dy)]).intersection(g)
        for p in (reta.asGeometryCollection() if reta.isMultipart() else [reta]):
            if p.type() == 1 and p.distance(QgsGeometry.fromPointXY(c)) < 1 and (melhor is None or p.length() > melhor.length()):
                melhor = QgsGeometry(p)
    return melhor


def _trechos_dos_rios(nomes, massa, agua, entra=100):
    """{nome: parte da água que é daquele curso}.

    O vetor leva a linha do afluente, submersa, até o eixo do rio principal: só ela não diz onde o afluente acaba. Vale o
    polígono com o nome dele. Se o vetor traz o lago e os braços em um polígono só, o corpo do rio principal é achado pela
    largura, e o que sobra é dos braços. `entra`: quanto a linha avança no braço, em metros, para ele não ser só uma beira do lago."""
    poligonos = {}
    for f in massa.getFeatures():
        if not _vazio(f["nome"]):
            poligonos.setdefault(_chave_nome(f["nome"]), []).append(f.geometry())
    saida, sem = {}, []
    for n in nomes:
        g = poligonos.get(_chave_nome(n))
        if g:
            saida[n] = QgsGeometry.unaryUnion(g).intersection(agua)
        else:
            sem.append(n)
    rios = [n for n in nomes if n.lower().startswith("rio ")] or sorted(nomes, key=lambda n: -sum(g.length() for g in nomes[n]))[:1]
    if not sem:
        return saida
    # uma abertura (encolher e devolver) com pouco mais de metade da meia largura típica apaga os braços e deixa o corpo
    corpo = []
    for n in rios:
        onde = saida.get(n, agua)
        margem = QgsGeometry(onde.constGet().boundary())
        eixo = QgsGeometry.unaryUnion(nomes[n]).intersection(onde)
        larguras = [margem.distance(v) for v in _vertices(eixo)] if not eixo.isEmpty() else []
        if larguras:
            raio = 0.6 * float(np.median(larguras))
            aberto = onde.buffer(-raio, 6).buffer(raio * 1.02, 6).intersection(onde)
            corpo += [p for p in (aberto.asGeometryCollection() if aberto.isMultipart() else [aberto]) if not p.isEmpty() and p.intersects(eixo)]
            if n in saida and corpo:
                saida[n] = QgsGeometry.unaryUnion(corpo).intersection(onde)
    corpo = QgsGeometry.unaryUnion(corpo) if corpo else QgsGeometry()
    livre = agua.difference(corpo) if not corpo.isEmpty() else agua
    linhas = {n: QgsGeometry.unaryUnion(nomes[n]) for n in sem}
    for n in sem:
        if n in rios:
            saida[n] = corpo
    # cada braço é de quem tem mais linha dentro dele; os que só deságuam nele e as beiras do lago ficam de fora
    for p in [QgsGeometry(q) for q in livre.asGeometryCollection()] if livre.isMultipart() else [livre]:
        if p.type() != 2 or not corpo.isEmpty() and p.distance(corpo) > 1:
            continue
        dentro = {n: g.intersection(p) for n, g in linhas.items() if n not in rios and g.intersects(p)}
        if not dentro:
            continue
        n = max(dentro, key=lambda k: dentro[k].length())
        if corpo.isEmpty() or max(corpo.distance(v) for v in _vertices(dentro[n])) > entra:
            saida[n] = saida[n].combine(p) if n in saida else p
    return saida


def _rios(b, moldura_geom, escala, faixa_mm):
    """Nome do rio de margem dupla: uma vez, espaçado, onde a água é mais larga. Setas de corrente junto à borda."""
    dren, massa = b["elemnat_trecho_drenagem_l"], b["cobter_massa_dagua_a"]
    it = dren.fields().indexOf("texto_edicao")
    mud, nomes = {}, {}
    for f in dren.getFeatures():
        if f["situacao_em_poligono"] in (2, 3, 4):
            mud[f.id()] = {it: None}
            if not _vazio(f["nome"]):
                nomes.setdefault(f["nome"], []).append(f.geometry())
    dren.dataProvider().changeAttributeValues(mud)
    k = [f.name() for f in massa.fields()]
    massa.dataProvider().changeAttributeValues({f.id(): {k.index("texto_edicao"): None} for f in massa.getFeatures()})
    agua_toda = QgsGeometry.unaryUnion([f.geometry() for f in massa.getFeatures()]).intersection(moldura_geom)
    agua = agua_toda.intersection(moldura_geom.buffer(-150, 4))
    if agua.isEmpty():
        return [], [], {}
    mm = escala  # 1 mm na carta = `escala` metros
    # polígono com nome de rio e sem linha de drenagem com esse nome: o eixo do próprio polígono faz o papel dela
    com_linha = {_chave_nome(n) for n in nomes}
    sem_linha = set()  # o eixo não diz para que lado a água corre: nesses não vai seta
    for f in massa.getFeatures():
        if not _vazio(f["nome"]) and _chave_nome(f["nome"]) not in com_linha and _chave_nome(str(f["nome"]).split()[0]) in CURSOS:
            eixo = _eixo_do_poligono(f.geometry().intersection(agua), mm)
            if eixo is not None:
                nomes.setdefault(f["nome"], []).append(eixo)
                sem_linha.add(f["nome"])
    novos, fora = [], []

    def comprimento(n):
        return sum(g.length() for g in nomes[n])

    # nas folhas de treino, seta de corrente só no rio represado e nos ribeirões largos
    principais = [n for n in nomes if n.lower().startswith("rio ")
                  or (n.lower().startswith("ribeir") and comprimento(n) > 120 * mm)]
    principais = [n for n in principais or sorted(nomes, key=comprimento)[-1:] if n not in sem_linha]
    limites = [f.geometry() for c in ("llp_limite_legal_l", "edicao_limite_especial_l")
               for f in b[c].getFeatures()]
    limites = QgsGeometry.unaryUnion(limites) if limites else QgsGeometry()
    # nem o nome nem a seta caem sobre ponte, barragem, pista ou ilha que cruza a água
    obras = [f.geometry() for c in ("infra_elemento_viario_l", "infra_barragem_l", "infra_via_deslocamento_l", "edicao_grid_numerico_p",
                                    "elemnat_ilha_p", "elemnat_toponimo_fisiografico_natural_p")
             for f in b[c].getFeatures() if f.geometry().distance(agua) < 2 * mm]
    obras = QgsGeometry.unaryUnion(obras) if obras else QgsGeometry()
    trechos = _trechos_dos_rios(nomes, massa, agua, 3 * mm)
    margem = QgsGeometry(agua_toda.constGet().boundary())
    # primeiro os rios, depois os braços, do mais comprido ao mais curto
    for nome in sorted(nomes, key=lambda n: (not n.lower().startswith("rio "), -comprimento(n))):
        onde = trechos.get(nome)
        if onde is None or onde.isEmpty():
            continue
        grande = nome.lower().startswith("rio ")
        margem_dele = QgsGeometry(onde.constGet().boundary())
        linha = QgsGeometry.unaryUnion(nomes[nome]).mergeLines().intersection(onde)
        partes = [p for p in (linha.asGeometryCollection() if not linha.isEmpty() else []) if p.type() == 1 and p.length() > 10 * mm]
        meios = {} if grande else {id(p): _meio_da_agua(p, onde, margem_dele, mm) for p in partes}
        melhor = None
        # (corpo, espaçamento, mm por letra): letra menor só quando a grande não cabe ou encosta em limite, ponte ou número da grade
        for corpo, espaco, passo, castigo in ((14, 2.0, 5.6, 0), (12, 1.2, 4.3, 8), (10, 0.6, 3.2, 16), (8, 0.3, 2.4, 40), (7, 0.1, 1.95, 60)):
            for texto in (nome.upper(),):
                comp, alt = len(texto) * passo * mm, 0.26 * corpo * mm  # altura da maiúscula
                # braço estreito pede folga menor da margem; no rio largo o nome fica bem dentro da água
                folga = (4 * mm if corpo >= 12 else alt / 2 + (0.8 if corpo > 7 else 0.5) * mm) if not grande or corpo < 10 else 4 * mm
                for p in partes:
                    for curva in [p.simplify(8 * mm).smooth(3), p.simplify(3 * mm).smooth(3)] + ([] if grande else [meios[id(p)]]):
                        total = curva.length()
                        if total < comp * 1.02:
                            continue
                        for ini in np.arange(0, total - comp, max(comp / 6, 2 * mm)):
                            centro = QgsGeometry(curva.constGet().curveSubstring(ini, ini + comp))
                            for desvio, em_linha in [(d, False) for d in (0, 2, -2, 3, -3, 4, -4, 6, -6, 12, -12, 20, -20)] + \
                                    [(d, True) for d in (0, 1.5, -1.5, 3, -3, 5, -5)]:
                                if em_linha and centro.type() == 1:  # o leito submerso ziguezagueia: o nome vai reto, no mesmo rumo
                                    centro = _reta_no_rumo(centro, comp)
                                t = centro.offsetCurve(desvio * mm, 8, QgsGeometry.JoinStyleRound, 5) if desvio else centro
                                if t.isEmpty() or t.isMultipart() or not onde.contains(t) or not _curva_suave(t, len(texto)):
                                    continue
                                if not grande and not _entre_margens(t, margem, comp):
                                    continue
                                larg = min(margem_dele.distance(t.interpolate(t.length() * q)) for q in np.linspace(0, 1, 9))
                                if larg < folga:
                                    continue
                                reta = t.constGet().startPoint().distance(t.constGet().endPoint()) / comp
                                nota = min(larg, 25 * mm) / mm + 40 * reta - abs(desvio) / 4 - castigo
                                if not limites.isEmpty() and limites.distance(t) < alt / 2 + 0.8 * mm:
                                    nota -= 70
                                if not obras.isEmpty() and obras.distance(t) < alt / 2 + 2 * mm:
                                    nota -= 60
                                if any(t.distance(o) < 6 * mm for o, _ in novos):
                                    continue
                                if melhor is None or nota > melhor[0]:
                                    melhor = (nota, t, corpo, espaco, texto)
            if melhor and melhor[0] > 40 - castigo:  # já há bom lugar neste corpo; os menores só perderiam
                break
        if melhor and melhor[0] > -60:
            pts = [QgsPointXY(v) for v in melhor[1].vertices()]
            if pts[0].x() > pts[-1].x():
                pts.reverse()
            novos.append((QgsGeometry.fromPolylineXY(pts), {"texto_edicao": melhor[4], "estilo_fonte": "Italic", "tamanho_txt": melhor[2],
                                                            "espacamento": melhor[3], "cor": "#00a0df"}))
        elif onde.area() > 60 * mm * mm:
            fora.append(nome)
    b.inserir("edicao_texto_generico_l", novos)
    evitar = [g for g in (obras, limites) if not g.isEmpty()] + [n[0] for n in novos]
    evitar = QgsGeometry.unaryUnion(evitar) if evitar else QgsGeometry()
    b.inserir("edicao_simb_direcao_corrente_p", _setas(nomes, principais, {n: trechos.get(n, QgsGeometry.fromPointXY(QgsPointXY(0, 0))) for n in nomes}, agua_toda, moldura_geom, escala, evitar, faixa_mm))
    # braço mais estreito que a letra: a margem dele serve de guia para o nome ir em terra, ao lado
    tronco = [trechos[n] for n in trechos if n.lower().startswith("rio ") and not trechos[n].isEmpty()]
    margens = {}
    for n in fora:
        beira = QgsGeometry(trechos[n].constGet().boundary())
        for g in tronco:
            beira = beira.difference(g.buffer(mm, 4))
        if not beira.isEmpty():
            margens[_chave_nome(n)] = (_curso_curto(nome_proprio(n)), beira)
    return [a["texto_edicao"] for _, a in novos], fora, margens


def _corregos(b, tela, masc, fixo, moldura_geom, escala, lim, margens=None):
    """Nome de curso d'água de margem simples: acompanha a linha, a 0,5 mm dela, no trecho reto e livre mais próximo do meio.

    O estilo oficial escolhe o lugar sozinho e passa por cima de energia, edificação e grade. Aqui o lugar é testado nas
    máscaras; se o rio inteiro não tiver um trecho livre, o nome fica de fora e vai para o relatório.
    """
    lyr, mm = b["elemnat_trecho_drenagem_l"], escala
    it, grupos, limpar = lyr.fields().indexOf("texto_edicao"), {}, {}
    for f in lyr.getFeatures():
        if _vazio(f["texto_edicao"]):
            continue
        limpar[f.id()] = {it: None}
        if f["tipo"] != 4 and f["visivel"] == 1:
            g = grupos.setdefault(_chave_nome(f["texto_edicao"]), [[], 6, nome_proprio(f["texto_edicao"])])
            g[0].append(f.geometry())
            g[1] = max(g[1], 6 if _vazio(f["tamanho_txt"]) else f["tamanho_txt"])
    lyr.dataProvider().changeAttributeValues(limpar)
    so_na_margem = {k: m for k, m in (margens or {}).items() if _chave_nome(m[0]) not in grupos and k not in grupos}
    for k, (texto, beira) in so_na_margem.items():
        grupos[k] = [[beira], 7, texto]
    dentro = moldura_geom.buffer(-2 * mm, 4)
    H, W = fixo.shape
    novos, fora = [], []

    def coberto(plano, C, R):
        return plano[R, C].mean()

    def _ao_longo(eixo, texto, corpo, reto_min):
        fnt = ps.fonte("CondensedItalic", corpo)
        comp, alt = fnt.getlength(texto) * 1.04 / PX_MM, 21 * corpo / 6 / PX_MM
        achadas = []
        for p in ([QgsGeometry(q) for q in eixo.asGeometryCollection()] if eixo.isMultipart() else [eixo]):
            liso = p.simplify(0.8 * mm).smooth(2)
            total = liso.length() / mm
            if total < comp + 2:
                continue
            for ini in np.arange(1, total - comp - 1, 2.0):
                base = QgsGeometry(liso.constGet().curveSubstring(ini * mm, (ini + comp) * mm))
                pa, pz = base.interpolate(0).asPoint(), base.interpolate(base.length()).asPoint()
                reto = pa.distance(pz) / (comp * mm)
                if reto < reto_min or not dentro.contains(base):
                    continue
                if pa.x() > pz.x():  # lê-se da esquerda para a direita
                    base = QgsGeometry.fromPolylineXY([QgsPointXY(v.x(), v.y()) for v in base.vertices()][::-1])
                for lado in (1, -1):  # 1: acima da linha
                    t = base.offsetCurve(lado * (lim["folga_ideal_mm"] + alt / 2) * mm, 6, QgsGeometry.JoinStyleRound, 5)
                    if t.isEmpty() or t.isMultipart() or t.length() < 0.9 * comp * mm:
                        continue
                    n = int(comp * PX_MM / 2)
                    e = [t.interpolate(t.length() * min(q / n, 0.9999)).asPoint() for q in range(n + 1)]
                    x, y = tela.px(np.array([q.x() for q in e]), np.array([q.y() for q in e]))
                    if x[0] > x[-1]:
                        x, y = x[::-1], y[::-1]
                    dx, dy = np.gradient(x), np.gradient(y)
                    # acima de 25 graus de uma letra para a outra o QGIS desiste da curva e escreve na horizontal, noutro lugar
                    rumo = np.unwrap(np.arctan2(dy, dx))
                    letra = max(1, int(n / len(texto)))
                    if len(rumo) > letra and np.abs(rumo[letra:] - rumo[:-letra]).max() > math.radians(16):
                        continue
                    m = np.hypot(dx, dy) + 1e-9
                    s = np.arange(-alt / 2 * PX_MM - 2, alt / 2 * PX_MM + 3, 2)
                    C = np.clip((x[:, None] - dy[:, None] / m[:, None] * s).round().astype(int), 0, W - 1)
                    R = np.clip((y[:, None] + dx[:, None] / m[:, None] * s).round().astype(int), 0, H - 1)
                    if coberto(masc["simbolo"], C, R) > 0.003 or coberto(fixo, C, R) > 0.003 or coberto(masc["energia_l"], C, R) > 0 \
                            or coberto(masc["rio"], C, R) > 0.02:
                        continue
                    nota = 12 * reto + lado * 0.5 - 2 * (coberto(masc["grade"], C, R) > 0) - 60 * coberto(masc["traco"], C, R) \
                        - 80 * coberto(masc["rio"], C, R) \
                        - 1.5 * abs((ini + comp / 2) / total - 0.5)
                    achadas.append((nota, t, C, R))
        return achadas

    for chave, (linhas, corpo, texto) in grupos.items():
        eixo = QgsGeometry.unaryUnion(linhas).mergeLines()
        nome_cands = _ao_longo(eixo, texto, corpo, 0.88)
        if not nome_cands:
            corpo = 6
            nome_cands = _ao_longo(eixo, texto, corpo, 0.8)
        elif corpo > 6 and min(coberto(masc["traco"], C, R) for _, _, C, R in nome_cands) > 0.03:
            # em tamanho cheio só cabe sobre rua: a letra menor pode caber ao lado dela
            menores = _ao_longo(eixo, texto, 6, 0.8)
            if menores and max(c[0] for c in menores) > max(c[0] for c in nome_cands) + 1:
                corpo, nome_cands = 6, menores
        nome_cands.sort(key=lambda c: -c[0])
        postos = []
        for nota, t, C, R in nome_cands:
            if any(t.distance(o) < lim["corrego_repete_mm"] * mm for o in postos) or postos and chave in so_na_margem:
                continue
            postos.append(t)
            # sobra nas pontas: se a linha for mais curta que o texto, o QGIS também desiste da curva
            pts = t.extendLine(1.5 * mm, 1.5 * mm).densifyByDistance(0.7 * mm).asPolyline()
            if pts[0].x() > pts[-1].x():
                pts.reverse()
            novos.append((QgsGeometry.fromPolylineXY(pts), {"texto_edicao": texto, "estilo_fonte": "Condensed Italic", "tamanho_txt": corpo,
                                                            "espacamento": 0.0, "cor": "#00a0df"}))
            for d in (-1, 0, 1):
                fixo[np.clip(R + d, 0, H - 1), np.clip(C, 0, W - 1)] = 1
                fixo[np.clip(R, 0, H - 1), np.clip(C + d, 0, W - 1)] = 1
        if not postos:
            fora.append({"texto": texto, "nome": texto, "classe": "elemnat_trecho_drenagem_l"})
    b.inserir("edicao_texto_generico_l", novos)
    return len(novos), fora


def _serras(b, escala):
    """Serra com linha: nome em caixa alta espalhado pela linha."""
    lyr = b["elemnat_toponimo_fisiografico_natural_l"]
    k = [f.name() for f in lyr.fields()]
    mud = {}
    for f in lyr.getFeatures():
        if _vazio(f["nome"]):
            continue
        t = f["nome"].upper()
        mm = f.geometry().length() / escala
        mud[f.id()] = {k.index("tipo"): 1 if str(f["nome"]).lower().startswith(("serra", "cordilheira", "espinha")) else 2,
                       k.index("texto_edicao"): t, k.index("tamanho_txt"): 12,
                       k.index("espacamento"): round(float(np.clip(mm * 0.7 / len(t) - 2.8, 0, 9)), 1)}
    lyr.dataProvider().changeAttributeValues(mud)


def _um_nome_por_conjunto(lyr, alcance=300):
    """Feição desenhada em vários pedaços recebe um nome só, no pedaço maior. alcance None: um nome na folha toda."""
    it, postos, mud = lyr.fields().indexOf("texto_edicao"), [], {}
    for f in sorted(lyr.getFeatures(), key=lambda f: (-f.geometry().area(), -f.geometry().length())):
        t = f["texto_edicao"]
        if _vazio(t):
            continue
        if any(_chave_nome(t) == _chave_nome(u) and (alcance is None or f.geometry().distance(g) < alcance) for u, g in postos):
            mud[f.id()] = {it: None}
        else:
            postos.append((t, f.geometry()))
    lyr.dataProvider().changeAttributeValues(mud)


def _prontos(b, tela, moldura_geom, escala):
    """Itens das classes cujo texto já vem do vetor (ponte, pista, praia, ilha, cota) e o estilo poria sobre a feição.

    Devolve (itens, quantos nomes repetidos da mesma feição saíram)."""
    itens = []
    for classe, (pt, fam, prioridade, na_agua) in PRONTOS.items():
        lyr = b[classe]
        k = [f.name() for f in lyr.fields()]
        cota = classe == "elemnat_ponto_cotado_p"
        campo = "cota" if cota else "texto_edicao"
        limpar = {}
        for f in lyr.getFeatures():
            vau = classe == "infra_elemento_viario_l" and f["tipo"] in (401, 402) and _vazio(f[campo])
            if _vazio(f[campo]) and not vau or ("visivel" in k and f["visivel"] == 2):
                continue
            if not cota:
                limpar[f.id()] = {k.index("texto_edicao"): None}
            if classe == "elemnat_ilha_a":
                limpar[f.id()][k.index("tamanho_txt")] = _corpo_area(f.geometry().area() / escala ** 2)
            g = f.geometry().intersection(moldura_geom)
            if g.isEmpty():
                continue
            if vau and any(i.get("vau") and i["geom"].distance(g) < 6 * escala for i in itens):  # vaus vizinhos: um texto serve aos dois
                continue
            corpo, peso = pt, fam
            if cota and f["cota_mais_alta"] == 1:
                corpo, peso = 10, "CondensedBold"
            elif classe.startswith("elemnat_toponimo") and f["tipo"] == 12:
                corpo = 6
            elif classe == "elemnat_ilha_a":  # o vetor traz um corpo só, sem olhar o tamanho da ilha
                corpo = _corpo_area(f.geometry().area() / escala ** 2)
            elif classe == "elemnat_toponimo_fisiografico_natural_p" and not _vazio(f["tamanho_txt"]):
                corpo = f["tamanho_txt"]
            # a carta não tem símbolo para vau: o estilo oficial o mostra só pelo texto
            texto = str(int(round(float(f["cota"])))) if cota else "Vau" if vau else "\n".join(map(nome_proprio, str(f["texto_edicao"]).split("\n")))
            if classe == "elemnat_ilha_a":
                texto = texto.upper()
            caixas = []
            if g.type() == 1:  # linha: ao lado do meio, ou de outro ponto dela
                g1 = max(g.asGeometryCollection(), key=lambda p: p.length()) if g.isMultipart() else g
                for q in (0.5, 0.25, 0.75, 0.0, 1.0):
                    p = g1.interpolate(g1.length() * q).asPoint()
                    c, r = tela.px(p.x(), p.y())
                    caixas.append((c - 9, r - 9, c + 9, r + 9))
                caixas.append(tela.caixa(g1))
                p = g1.interpolate(g1.length() / 2).asPoint()
            elif classe.endswith("_a"):
                p = g.pointOnSurface().asPoint()
                caixas.append(tela.caixa(g))
            else:
                p = g.centroid().asPoint()
                c, r = tela.px(p.x(), p.y())
                m = 5 if cota else 7
                caixas.append((c - m, r - m, c + m, r + m))
            c, r = tela.px(p.x(), p.y())
            it = {"classe": classe, "fid": f.id(), "texto": texto, "grupo": "area" if classe.endswith("_a") else "ponto", "cx": c, "cy": r,
                  "caixa": caixas[0], "caixas": caixas, "fonte": ps.fonte(peso, corpo), "nome": texto, "prioridade": 4 if vau else prioridade, "vau": vau,
                  "tipo": 0, "na_agua": na_agua, "forcar": cota, "geom": g,
                  "linhas": classe.startswith("elemnat_toponimo") and len(texto) < 20}
            itens.append(it)
        lyr.dataProvider().changeAttributeValues(limpar)
    soltos = [i for i in itens if i["classe"] == "elemnat_ponto_cotado_p" or i.get("vau")]  # número ou "Vau": repetir é normal
    unicos, repetidos = _um_por_feicao([i for i in itens if not any(i is x for x in soltos)], 1.0 * escala)
    return unicos + soltos, repetidos


def _vegetacao(b, tela, postos, fundo, escala, alcance_mm=8):
    """Sigla de vegetação ("Cerr") que cai sobre nome, símbolo, rio ou grade anda dentro da mancha; sem lugar, sai."""
    lyr, manchas = b["edicao_simb_vegetacao_p"], b["cobter_vegetacao_a"]
    nomes = np.array([i["B"][i["j"]] for i in postos]) if postos else np.zeros((0, 4))
    fnt, mud, fora, feitas = ps.fonte(), {}, [], []
    k = [f.name() for f in lyr.fields()]
    voltas = [(0, 0)] + [(r * math.cos(a), r * math.sin(a)) for r in np.arange(1.5, alcance_mm + 0.1, 1.5) for a in np.arange(0, 6.28, 0.52)]
    for f in lyr.getFeatures():
        t = f["texto_edicao"]
        if _vazio(t) or ("visivel" in k and f["visivel"] == 2):
            continue
        w, h = ps.medir(str(t), fnt)
        g0 = f.geometry().centroid()
        area = next((m.geometry() for m in manchas.getFeatures(QgsFeatureRequest().setFilterRect(g0.boundingBox().buffered(1)))
                     if m.geometry().contains(g0)), None)
        achou = None
        for dx, dy in voltas:
            p = QgsPointXY(g0.asPoint().x() + dx * escala, g0.asPoint().y() + dy * escala)
            if area is not None and (dx or dy) and not area.contains(QgsGeometry.fromPointXY(p)):
                continue
            c, r = tela.px(p.x(), p.y())
            cx = np.array([[c - w / 2 - 3, r - h / 2 - 5, c + w / 2 + 3, r + h / 2 + 5]])
            if any(ps.soma(fundo[n], *cx.T)[0] > TOLERA for n in ("simbolo", "texto_fixo", "rio", "grade", "traco", "energia_l", "fora")):
                continue
            todas = np.vstack([nomes] + feitas) if feitas else nomes
            if len(todas) and ((np.minimum(cx[0, 2], todas[:, 2]) > np.maximum(cx[0, 0], todas[:, 0])) &
                               (np.minimum(cx[0, 3], todas[:, 3]) > np.maximum(cx[0, 1], todas[:, 1]))).any():
                continue
            achou = (p, cx, dx or dy)
            break
        if achou is None:
            fora.append(f.id())
            continue
        feitas.append(achou[1])
        if achou[2]:
            g = QgsGeometry.fromPointXY(achou[0])
            g.convertToMultiType()
            mud[f.id()] = g
    lyr.dataProvider().changeGeometryValues(mud)
    lyr.dataProvider().deleteFeatures(fora)
    return len(mud), len(fora)


def _conferir(postos, fundo):
    """Quantos nomes colocados ainda encostam em cada coisa. Vai para o relatório."""
    c = {"outro nome": 0, "simbolo": 0, "rio": 0, "texto_fixo": 0, "energia_l": 0, "grade": 0, "traco": 0}
    B = np.array([[*i["cand"][i["j"]][1:3], i["cand"][i["j"]][1] + i["cand"][i["j"]][3], i["cand"][i["j"]][2] + i["cand"][i["j"]][4]]
                  for i in postos]) if postos else np.zeros((0, 4))
    for n, i in enumerate(postos):
        b = B[n]
        o = (np.minimum(b[2], B[:, 2]) > np.maximum(b[0], B[:, 0])) & (np.minimum(b[3], B[:, 3]) > np.maximum(b[1], B[:, 1]))
        o[n] = False
        c["outro nome"] += bool(o.any())
        for p in ("simbolo", "rio", "texto_fixo", "energia_l", "grade", "traco"):
            if not (p == "rio" and i.get("na_agua")):
                c[p] += bool(ps.soma(fundo[p], *(np.array([v]) for v in b))[0] > TOLERA)
    return c


def rotular(comp, b, moldura_geom, pasta, municipio=None, uf=None, escala=25, registrar=print):
    fn = {"rural": ps.fonte("CondensedLight"), "local": ps.fonte("CondensedLight"), "ponto": ps.fonte(), "area": ps.fonte()}
    cidade = ps.fonte("CondensedBold", 10)
    _serras(b, escala)
    _um_nome_por_conjunto(b["constr_ocupacao_solo_l"])
    _um_nome_por_conjunto(b["infra_pista_pouso_a"], None)
    lim = ob.limites(escala)
    separados = simbolos.separar(comp._obra.camadas_carta, b, moldura_geom, escala, lim["simbolo_sobreposto_max_mm"])
    registrar(f"  ok   símbolos sobrepostos: {len(separados['movidos'])} deslocados, {separados['comuns']} edificações comuns, "
              f"{separados['torres']} torres e {separados['repetidos']} repetições retiradas, {len(separados['omitidos'])} omitidos por falta de lugar")
    na_agua, sem_agua, margens = _rios(b, moldura_geom, escala, lim["seta_da_borda_mm"])
    registrar(f"  ok   nomes dentro da água: {', '.join(na_agua) or 'nenhum'}" + (f"; sem espaço dentro da água: {', '.join(sem_agua)}" if sem_agua else ""))
    for c in comp._obra.camadas_carta:
        c.reload()
    tela, fixo, masc = _desenhos(comp, pasta)
    movidos, escondidas, tocam = grade.acomodar(b, tela, masc, fixo, moldura_geom, escala)
    registrar(f"  ok   números da grade: {movidos} movidos sobre a própria linha, {escondidas} edificações genéricas escondidas embaixo "
              f"deles, {tocam} ainda tocam um símbolo")
    ocupadas = []
    corregos, corregos_fora = _corregos(b, tela, masc, fixo, moldura_geom, escala, lim, margens)
    fundo = ps.fundo_de(tela.img, fixo)
    # o número da rodovia some se um nome encostar no escudo
    for f in b["edicao_identificador_trecho_rod_p"].getFeatures():
        for p in f.geometry().vertices():
            x, y = tela.px(p.x(), p.y())
            ocupadas.append((x - 40, y - 30, x + 40, y + 30))
    for x0, y0, x1, y1 in ocupadas:
        fixo[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = 1
    from imagem import integral

    fundo["texto_fixo"] = integral(fixo)
    for nome, plano in masc.items():
        fundo[nome] = integral(plano)
    # o que está fora da moldura (com 0,5 mm de recuo) também vira máscara: em UTM a folha é levemente girada
    from PIL import Image, ImageDraw

    interno = moldura_geom.buffer(-0.5 * escala, 4)
    anel = (interno.asMultiPolygon()[0] if interno.isMultipart() else interno.asPolygon())[0]
    fora_dela = Image.new("L", (fixo.shape[1], fixo.shape[0]), 1)
    ImageDraw.Draw(fora_dela).polygon([tela.px(p.x(), p.y()) for p in anel], fill=0)
    fundo["fora"] = integral(np.asarray(fora_dela, np.uint8))
    # mancha urbana, para o nome da localidade cair dentro dela
    mancha = Image.new("L", (fixo.shape[1], fixo.shape[0]), 0)
    for u in b["cobter_area_edificada_a"].getFeatures():
        g = u.geometry()
        for poligono in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]):
            ImageDraw.Draw(mancha).polygon([tela.px(p.x(), p.y()) for p in poligono[0]], fill=1)
    fundo["urbana"] = integral(np.asarray(mancha, np.uint8))
    cidades = _localidades(b, tela, fundo, moldura_geom, escala)
    toques_cidade = _conferir(cidades, fundo)
    for i in cidades:
        _, x, y, w, h = i["cand"][0][:5]
        fixo[max(0, int(y) - 8):int(y + h) + 8, max(0, int(x) - 8):int(x + w) + 8] = 1
    fundo["texto_fixo"] = integral(fixo)
    com_lugar = {i["fid"] for i in cidades}
    areas, areas_fora = _areas_especiais(b, tela, fundo, moldura_geom, escala, lim["tracos_sob_nome_max"])
    toques_area = _conferir(areas, fundo)  # antes de o próprio nome virar texto fixo
    for i in areas:
        _, x, y, w, h = i["cand"][0][:5]
        fixo[max(0, int(y) - 10):int(y + h) + 10, max(0, int(x) - 10):int(x + w) + 10] = 1
    fundo["texto_fixo"] = integral(fixo)
    itens, sem_tipo = [], set(REGRAS["sem_nome"]["tipos"])
    pistas = b["infra_pista_pouso_a"]
    das_pistas, com_terminal = {_chave_nome(f["texto_edicao"]) for f in pistas.getFeatures() if not _vazio(f["texto_edicao"])}, set()
    for classe in CLASSES:
        lyr = b[classe]
        k = [f.name() for f in lyr.fields()]
        if "texto_edicao" not in k or lyr.featureCount() == 0:
            continue
        it = k.index("texto_edicao")
        limpar = {}
        for f in lyr.getFeatures():
            limpar[f.id()] = {it: None}
            # o terminal com o nome do aeroporto dá o nome; a pista não o repete
            if classe.startswith("constr_edificacao") and not _vazio(f["nome"]) and _chave_nome(f["nome"]) in das_pistas:
                das_pistas.discard(_chave_nome(f["nome"]))
                com_terminal.add(_chave_nome(f["nome"]))
            tipo = f["tipo"] if "tipo" in k else None
            if classe == "llp_localidade_p" and f.id() in com_lugar:
                continue
            if _vazio(f["nome"]) or tipo in sem_tipo or ("visivel" in k and f["visivel"] == 2):
                continue
            g = f.geometry().intersection(moldura_geom)
            if g.isEmpty():
                continue
            texto = texto_da_carta(f["nome"], tipo, classe, municipio, uf)
            if not texto:
                continue
            if classe.endswith("_a"):
                p = g.pointOnSurface().asPoint()
                cx = tela.caixa(g)
            else:
                p = g.centroid().asPoint()
                c, r = tela.px(p.x(), p.y())
                m = 12 if tipo in (601, 602, 2025, 2026, 2027, 2028) or 500 <= (tipo or 0) < 600 else 7
                cx = (c - m, r - m, c + m, r + m)
            c, r = tela.px(p.x(), p.y())
            grupo = ps.grupo(classe, tipo)
            capital = classe == "llp_localidade_p" and tipo in (1, 2, 3)
            itens.append({"classe": classe, "fid": f.id(), "texto": texto, "grupo": grupo, "cx": c, "cy": r, "caixa": cx,
                          "fonte": cidade if capital else fn[grupo], "nome": str(f["nome"]),
                          "prioridade": 5 if capital else {"area": 2.0, "ponto": 1.5, "local": 1.6, "rural": 1.0}[grupo]
                          - min(0.8, len(texto) / 80), "tipo": 0 if _vazio(tipo) else tipo})
        lyr.dataProvider().changeAttributeValues(limpar)
    # torres e subestações sem nome não levam a palavra "Subestação"
    en = b["infra_elemento_energia_p"]
    ie, ino = en.fields().indexOf("texto_edicao"), en.fields().indexOf("nome")
    en.dataProvider().changeAttributeValues({f.id(): {ie: None} for f in en.getFeatures() if _vazio(f[ino])})
    total = len(itens)
    itens = _agrupar(itens, escala)
    unicos = len(itens)
    itens, improvaveis = _selecionar(itens)
    prontos, partidos = _prontos(b, tela, moldura_geom, escala)
    postos, fora = _escolher(itens + prontos, fundo, ps.pesos(), lim["nome_max_mm"] * PX_MM, lim["tracos_sob_nome_max"])
    mud = {}
    for it in postos + cidades:
        nota, x, y, w, h, q, lado = it["cand"][it["j"]]
        k = [f.name() for f in b[it["classe"]].fields()]
        ux, uy = tela.utm(x, y + h + 5.0 * it["fonte"].size / 25)  # o QGIS ancora na descendente da última linha
        alinh = {"D": 1, "E": 3}.get(lado, 2)
        v = {"texto_edicao": q, "label_x": float(ux), "label_y": float(uy), "justificativa_txt": alinh}
        mud.setdefault(it["classe"], {})[it["fid"]] = {k.index(c): val for c, val in v.items() if c in k}
    for classe, m in mud.items():
        b[classe].dataProvider().changeAttributeValues(m)
    postas = {_chave_nome(i["nome"]) for i in postos if i["classe"].startswith("constr_edificacao")} & com_terminal
    ip = pistas.fields().indexOf("texto_edicao")
    pistas.dataProvider().changeAttributeValues({f.id(): {ip: None} for f in pistas.getFeatures()
                                                 if not _vazio(f["texto_edicao"]) and _chave_nome(f["texto_edicao"]) in postas})
    movidas, tiradas = _vegetacao(b, tela, postos, fundo, escala)
    for c in comp._obra.camadas_carta:
        c.reload()
    toques = {n: v + toques_area[n] + toques_cidade[n] for n, v in _conferir(postos, fundo).items()}
    registrar(f"  ok   nomes: {len(postos) + len(cidades)} colocados, {len(fora)} sem lugar, {len(improvaveis)} omitidos pela seleção, "
              f"{total - unicos + partidos} repetidos na mesma feição ou conjunto")
    registrar(f"  ok   cursos d'água de margem simples: {corregos} nomes colocados, {len(corregos_fora)} sem trecho livre")
    registrar(f"  ok   sobreposições: {toques['outro nome']} com outro nome, {toques['simbolo']} com símbolo, {toques['rio']} com rio, "
              f"{toques['texto_fixo']} com texto fixo, {toques['energia_l']} com linha de energia; {toques['grade']} nomes cruzam a grade; siglas de vegetação: {movidas} movidas, "
              f"{tiradas} retiradas")
    return {"sobreposicoes": toques, "simbolos": separados, "rios_na_agua": na_agua, "rios_sem_espaco": sem_agua, "repetidos": total - unicos + partidos,
            "grade": {"movidos": movidos, "genericas_escondidas": escondidas, "tocam_simbolo": tocam}, "colocados": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"], "px": [float(v) for v in i["cand"][i["j"]][1:5]]}
                          for i in postos + cidades],
            "sem_lugar": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"]} for i in fora + areas_fora] + corregos_fora,
            "omitidos": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"]} for i in improvaveis]}
