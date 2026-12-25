# -*- coding: utf-8 -*-
"""Etapa 3: escolhe os nomes, abrevia e coloca cada um no lugar.

O resultado fica gravado nos atributos oficiais de edição (texto_edicao, label_x,
label_y, justificativa_txt). Quem abrir o GeoPackage no QGIS com o Ferramentas de
Edição pode mover qualquer nome à mão, como faria numa carta comum.
"""
import json
import math
import os

import numpy as np
from osgeo import gdal
from qgis.core import NULL, QgsFeatureRequest, QgsGeometry, QgsPointXY

import montar as mt
import posicao as ps
from textos import REGRAS, quebrar, texto_da_carta

CLASSES = ("constr_edificacao_a", "constr_edificacao_p", "constr_deposito_a", "constr_deposito_p", "constr_ocupacao_solo_a",
           "constr_ocupacao_solo_p", "constr_extracao_mineral_a", "constr_extracao_mineral_p", "infra_elemento_energia_a",
           "infra_elemento_infraestrutura_p", "llp_localidade_p", "constr_area_uso_especifico_a")
PX_MM = 300 / 25.4


def _vazio(v):
    return v is None or v == NULL or str(v).strip() == ""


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
    """Carta sem nomes e os textos que não são colocados aqui (cotas, vegetação, grade)."""
    cam = comp._obra.camadas_carta
    lig = {c.id() for c in cam if c.labeling() is not None and c.labelsEnabled()}
    mt._rotulos(cam, lambda c: False)
    a = _Tela(mt._imagem(comp, os.path.join(pasta, "_sem.tif"), 300))
    mt._rotulos(cam, lambda c: c.id() in lig and c.name() not in CLASSES and c.name() not in
                ("llp_limite_especial_a", "cobter_massa_dagua_a"))
    b = _Tela(mt._imagem(comp, os.path.join(pasta, "_fixos.tif"), 300))
    mt._rotulos(cam, lambda c: c.id() in lig)
    fixo = (np.abs(b.img.astype(np.int16) - a.img).max(2) > 40).astype(np.uint8)
    for n in ("_sem", "_fixos"):
        for e in (".tif", ".tfw", ".tif.aux.xml"):
            if os.path.exists(os.path.join(pasta, n + e)):
                os.remove(os.path.join(pasta, n + e))
    return a, fixo


def _agrupar(itens, escala=25):
    """Um complexo com vários prédios de mesmo nome recebe o nome uma vez só."""
    fica, porchave = [], {}
    for it in itens:
        porchave.setdefault((it["texto"], it["grupo"] == "local"), []).append(it)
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


def _escolher(itens, fundo, moldura_px, pesos, varreduras=6):
    """Escolha conjunta das posições: melhora um nome por vez, dado onde estão os outros."""
    X0, Y0, X1, Y1 = moldura_px
    centros = np.array([(i["cx"], i["cy"]) for i in itens])
    for it in itens:
        d = np.hypot(centros[:, 0] - it["cx"], centros[:, 1] - it["cy"])
        outras = centros[(d > 3) & (d < 500)]
        C = []
        for nl in (1, 2, 3):
            q = quebrar(it["texto"], nl)
            if q is None or (nl == 3 and len(it["texto"]) < 24):
                continue
            w, h = ps.medir(q, it["fonte"])
            cands = ps.candidatas(it["caixa"], w, h)
            x, y, F = ps.atributos(cands, w, h, nl, fundo, it["caixa"], outras)
            nota = F @ pesos[it["grupo"]] - 6.0 * F[:, ps.CAMPOS.index("texto_fixo")]
            for j in np.flatnonzero((x > X0) & (y > Y0) & (x + w < X1) & (y + h < Y1)):
                C.append((nota[j], x[j], y[j], w, h, q, cands[j][3], F[j, 0], F[j, ps.CAMPOS.index("texto_fixo")]))
        C.sort(key=lambda c: -c[0])
        C = C[:90]
        it["cand"] = C
        it["B"] = np.array([(c[1] - 4, c[2] - 3, c[1] + c[3] + 4, c[2] + c[4] + 3) for c in C]) if C else np.zeros((0, 4))
        it["U"] = np.array([c[0] for c in C])
        it["j"] = 0 if C else None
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
    # o que ainda se sobrepõe, ou cobre edificação ou outro texto, sai: primeiro o menos importante
    fora = []
    for i in range(n - 1, -1, -1):
        c = itens[i]["cand"][itens[i]["j"]]
        viz = np.flatnonzero(ativos)
        viz = viz[viz != i]
        if (len(viz) and sobre(atual[i][None], atual[viz]).any()) or c[7] > 1.6 or c[8] > 0.35:
            ativos[i] = False
            fora.append(i)
    passada()
    for i in reversed(fora):  # tenta devolver, agora com mais espaço
        it = itens[i]
        livre = ~sobre(it["B"], atual[ativos]).any(1) if ativos.any() else np.ones(len(it["B"]), bool)
        bons = [j for j in np.flatnonzero(livre) if it["cand"][j][7] <= 1.6 and it["cand"][j][8] <= 0.35]
        if bons:
            it["j"] = max(bons, key=lambda j: it["U"][j])
            atual[i] = it["B"][it["j"]]
            ativos[i] = True
    return [it for i, it in enumerate(itens) if ativos[i]], [it for i, it in enumerate(itens) if not ativos[i]]


def _corpo_area(geom_mm2):
    for lim, pt in ((770, 6), (2300, 7), (3600, 8), (5200, 9), (9800, 10), (16650, 12), (25000, 14), (36000, 16)):
        if geom_mm2 <= lim:
            return pt
    return 18


def _areas_especiais(b, tela, fundo, moldura_geom, escala, ocupadas):
    """Só a unidade que ocupa a maior parte da folha recebe nome, em até 3 linhas, no lugar mais limpo."""
    lyr = b["llp_limite_especial_a"]
    k = [f.name() for f in lyr.fields()]
    mud = {f.id(): {k.index("texto_edicao"): None} for f in lyr.getFeatures()}
    partes = [(f, f.geometry().intersection(moldura_geom)) for f in lyr.getFeatures() if not _vazio(f["nome"])]
    if partes:
        f, g = max(partes, key=lambda p: p[1].area())
        # corpo 10 no treino, mesmo em área maior que o limite da norma para 18
        texto = texto_da_carta(f["nome"], classe="llp_limite_especial_a")
        fnt = ps.fonte("Condensed", 10)
        q = quebrar(texto, 3 if len(texto) > 34 else 2 if len(texto) > 16 else 1) or texto
        w, h = ps.medir(q, fnt)
        # longe das manchas urbanas, onde o nome cobriria outros
        urbana = [u.geometry() for u in b["cobter_area_edificada_a"].getFeatures()]
        livre = g.difference(QgsGeometry.unaryUnion(urbana).buffer(4 * escala, 4)) if urbana else g
        x0, y0, x1, y1 = tela.caixa(g)
        xs, ys = np.meshgrid(np.arange(x0 + 60, x1 - w - 60, 60), np.arange(y0 + 60, y1 - h - 60, 60))
        xs, ys = xs.ravel(), ys.ravel()
        if len(xs):
            nota = sum(p * ps.soma(fundo[c], xs - 10, ys - 10, xs + w + 10, ys + h + 10) / (w * h) * 10 for c, p in
                       (("cheio", -4), ("linha", -4), ("energia", -4), ("agua", -2), ("curva", -1), ("texto_fixo", -8)))
            nota = nota - 0.4 * np.hypot((xs + w / 2 - (x0 + x1) / 2) / (x1 - x0), (ys + h / 2 - (y0 + y1) / 2) / (y1 - y0))
            motores = []
            for area in (livre, g):
                if not area.isEmpty():
                    motores.append(QgsGeometry.createGeometryEngine(area.constGet()))
                    motores[-1].prepareGeometry()
            ordem = np.argsort(-nota)
            for mot, j in ((m, j) for m in motores for j in ordem):
                cantos = [QgsPointXY(*tela.utm(xs[j] + a * w, ys[j] + c * h)) for a, c in ((0, 0), (1, 0), (1, 1), (0, 1))]
                quadro = QgsGeometry.fromPolygonXY([cantos])  # em variável: o motor guarda só o ponteiro
                if mot.contains(quadro.constGet()):
                    ux, uy = tela.utm(xs[j], ys[j] + h + 8)
                    mud[f.id()] = {k.index("texto_edicao"): q, k.index("label_x"): float(ux), k.index("label_y"): float(uy),
                                   k.index("tamanho_txt"): 10, k.index("justificativa_txt"): 2}
                    ocupadas.append((xs[j], ys[j], xs[j] + w, ys[j] + h))
                    break
    lyr.dataProvider().changeAttributeValues(mud)


def _rios(b, tela, moldura_geom, escala, ocupadas):
    """Nome do rio de margem dupla: uma vez, espaçado, onde a água é mais larga. Setas de corrente."""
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
    agua = QgsGeometry.unaryUnion([f.geometry() for f in massa.getFeatures()]).intersection(moldura_geom.buffer(-150, 4))
    if agua.isEmpty():
        return
    margem = QgsGeometry(agua.constGet().boundary())
    mm = escala  # 1 mm na carta = `escala` metros
    novos, setas = [], []
    def comprimento(n):
        return sum(g.length() for g in nomes[n])

    # nas folhas de treino têm nome dentro da água o rio represado e os ribeirões largos; os córregos afogados não
    principais = [n for n in nomes if n.lower().startswith("rio ")
                  or (n.lower().startswith("ribeir") and comprimento(n) > 120 * mm)]
    principais = principais or sorted(nomes, key=comprimento)[-1:]
    limites = [f.geometry() for c in ("llp_limite_legal_l", "edicao_limite_especial_l")
               for f in b[c].getFeatures()]
    limites = QgsGeometry.unaryUnion(limites) if limites else QgsGeometry()
    for nome in principais:
        gs = nomes[nome]
        linha = QgsGeometry.unaryUnion(gs).mergeLines().intersection(agua)
        partes = [p for p in (linha.asGeometryCollection() if not linha.isEmpty() else []) if p.length() > 60 * mm]
        if not partes:
            continue
        texto = nome.upper()
        passo = 5.6 * mm  # largura média por letra, já com o espaçamento
        comp = len(texto) * passo
        melhor = None
        for p in partes:
            curva = p.simplify(8 * mm).smooth(3)
            total = curva.length()
            if total < comp * 1.05:
                continue
            for ini in np.arange(0, total - comp, max(comp / 4, 200)):
                t = curva.constGet().curveSubstring(ini, ini + comp) if hasattr(curva.constGet(), "curveSubstring") else None
                if t is None:
                    continue
                centro = QgsGeometry(t)
                for desvio in (0, 6, -6, 12, -12, 20, -20):
                    t = centro.offsetCurve(desvio * mm, 8, QgsGeometry.JoinStyleRound, 5) if desvio else centro
                    if t.isEmpty() or t.isMultipart():
                        continue
                    larg = min(margem.distance(t.interpolate(t.length() * q)) for q in (0, 0.25, 0.5, 0.75, 1))
                    reta = t.constGet().startPoint().distance(t.constGet().endPoint()) / comp
                    nota = min(larg, 25 * mm) / mm + 40 * reta - abs(desvio) / 4
                    if not limites.isEmpty() and limites.distance(t) < 4 * mm:
                        nota -= 30
                    if larg > 4 * mm and agua.contains(t) and (melhor is None or nota > melhor[0]):
                        melhor = (nota, t)
            for d in np.arange(35 * mm, total, 110 * mm):
                a, c = curva.interpolate(d - 5).asPoint(), curva.interpolate(d + 5).asPoint()
                if margem.distance(QgsGeometry.fromPointXY(c)) > 6 * mm:
                    setas.append((QgsGeometry.fromPointXY(c), {"simb_rot": round(a.azimuth(c)) % 360}))
        if melhor:
            pts = [QgsPointXY(v) for v in melhor[1].vertices()] if melhor[1] else []
            if pts and pts[0].x() > pts[-1].x():
                pts.reverse()
            novos.append((QgsGeometry.fromPolylineXY(pts), {"texto_edicao": texto, "estilo_fonte": "Italic", "tamanho_txt": 14,
                                                            "espacamento": 2.0, "cor": "#00a0df"}))
            ocupadas.append(tela.caixa(melhor[1]))
    b.inserir("edicao_texto_generico_l", novos)
    b.inserir("edicao_simb_direcao_corrente_p", [s for s in setas if all(s[0].distance(n[0]) > 12 * mm for n in novos)])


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
    """Pista desenhada em vários trechos vizinhos recebe um nome só, no trecho mais longo."""
    it, postos, mud = lyr.fields().indexOf("texto_edicao"), [], {}
    for f in sorted(lyr.getFeatures(), key=lambda f: -f.geometry().length()):
        t = f["texto_edicao"]
        if _vazio(t):
            continue
        if any(t == u and f.geometry().distance(g) < alcance for u, g in postos):
            mud[f.id()] = {it: None}
        else:
            postos.append((t, f.geometry()))
    lyr.dataProvider().changeAttributeValues(mud)


def rotular(comp, b, moldura_geom, pasta, municipio=None, uf=None, escala=25, registrar=print):
    fn = {"rural": ps.fonte("CondensedLight"), "local": ps.fonte("CondensedLight"), "ponto": ps.fonte(), "area": ps.fonte()}
    cidade = ps.fonte("CondensedBold", 10)
    _serras(b, escala)
    _um_nome_por_conjunto(b["constr_ocupacao_solo_l"])
    tela, fixo = _desenhos(comp, pasta)
    ocupadas = []
    _rios(b, tela, moldura_geom, escala, ocupadas)
    fundo = ps.fundo_de(tela.img, fixo)
    _areas_especiais(b, tela, fundo, moldura_geom, escala, ocupadas)
    # o número da rodovia some se um nome encostar no escudo
    for f in b["edicao_identificador_trecho_rod_p"].getFeatures():
        for p in f.geometry().vertices():
            x, y = tela.px(p.x(), p.y())
            ocupadas.append((x - 40, y - 30, x + 40, y + 30))
    for x0, y0, x1, y1 in ocupadas:
        fixo[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = 1
    from imagem import integral

    fundo["texto_fixo"] = integral(fixo)
    mx = tela.caixa(moldura_geom)
    # a moldura em UTM é levemente girada: usa o retângulo interno
    v = [tela.px(p.x(), p.y()) for p in moldura_geom.asPolygon()[0]] if not moldura_geom.isMultipart() else \
        [tela.px(p.x(), p.y()) for p in moldura_geom.asMultiPolygon()[0][0]]
    mcx, mcy = (mx[0] + mx[2]) / 2, (mx[1] + mx[3]) / 2
    caixa = (max(p[0] for p in v if p[0] < mcx - 0.45 * (mx[2] - mx[0])) + 6, max(p[1] for p in v if p[1] < mcy - 0.45 * (mx[3] - mx[1])) + 6,
             min(p[0] for p in v if p[0] > mcx + 0.45 * (mx[2] - mx[0])) - 6, min(p[1] for p in v if p[1] > mcy + 0.45 * (mx[3] - mx[1])) - 6)
    itens, sem_tipo = [], set(REGRAS["sem_nome"]["tipos"])
    for classe in CLASSES:
        lyr = b[classe]
        k = [f.name() for f in lyr.fields()]
        if "texto_edicao" not in k or lyr.featureCount() == 0:
            continue
        it = k.index("texto_edicao")
        limpar = {}
        for f in lyr.getFeatures():
            limpar[f.id()] = {it: None}
            tipo = f["tipo"] if "tipo" in k else None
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
    postos, fora = _escolher(itens, fundo, caixa, ps.pesos())
    mud = {}
    for it in postos:
        nota, x, y, w, h, q, lado, *_ = it["cand"][it["j"]]
        k = [f.name() for f in b[it["classe"]].fields()]
        ux, uy = tela.utm(x, y + h + 5.0)  # o QGIS ancora na descendente da última linha
        alinh = {"D": 1, "E": 3}.get(lado, 2)
        v = {"texto_edicao": q, "label_x": float(ux), "label_y": float(uy), "justificativa_txt": alinh}
        mud.setdefault(it["classe"], {})[it["fid"]] = {k.index(c): val for c, val in v.items() if c in k}
    for classe, m in mud.items():
        b[classe].dataProvider().changeAttributeValues(m)
    for c in comp._obra.camadas_carta:
        c.reload()
    registrar(f"  ok   nomes: {len(postos)} colocados, {len(fora)} sem lugar, {len(improvaveis)} omitidos pela seleção, "
              f"{total - unicos} repetidos no mesmo conjunto")
    return {"colocados": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"], "px": [float(v) for v in i["cand"][i["j"]][1:5]]}
                          for i in postos],
            "sem_lugar": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"]} for i in fora],
            "omitidos": [{"texto": i["texto"], "nome": i["nome"], "classe": i["classe"]} for i in improvaveis]}
