# -*- coding: utf-8 -*-
"""Etapa 2: executa, sem interface, o fluxo oficial "Edição Topo 1.4".

A sequência é a do arquivo edicao.workflow (dsgoficial/configuracoes_producao).
Cada passo que falha é registrado e não interrompe os demais.
"""
import time

import processing
from qgis.core import (
    NULL,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)

import pontes
from completar import completar

ESCALAS6 = {5: 0, 10: 1, 25: 2, 50: 3, 100: 4, 250: 5}
RODOVIA, ARRUAMENTO = 2, 5
ESCALAS4 = {25: 0, 50: 1, 100: 2, 250: 3}


class Banco:
    """Acesso às camadas do GeoPackage de edição pelo nome da classe."""

    def __init__(self, gpkg):
        self.gpkg = gpkg
        self.camadas = {}
        self.completados = {}  # atributo -> quantos valores o editor preencheu

    def __getitem__(self, nome):
        if nome not in self.camadas:
            lyr = QgsVectorLayer(f"{self.gpkg}|layername={nome}", nome, "ogr")
            if not lyr.isValid():
                raise KeyError(nome)
            QgsProject.instance().addMapLayer(lyr, False)
            self.camadas[nome] = lyr
        return self.camadas[nome]

    def gravar(self):
        erros = []
        for nome, lyr in self.camadas.items():
            if lyr.isEditable() and not lyr.commitChanges():
                erros.append((nome, lyr.commitErrors()))
                lyr.rollBack()
        return erros

    def inserir(self, nome, feicoes):
        """feicoes: lista de (geometria, {atributo: valor})."""
        lyr = self[nome]
        novas = []
        for geom, atr in feicoes:
            f = QgsFeature(lyr.fields())
            g = QgsGeometry(geom)
            g.convertToMultiType()
            f.setGeometry(g)
            for k, v in atr.items():
                f[k] = v
            novas.append(f)
        ok, _ = lyr.dataProvider().addFeatures(novas)
        lyr.updateExtents()
        lyr.reload()
        return ok


def moldura_da_folha(inom, epsg):
    from ferramentas_edicao.modules.mapBuilder.factories.gridFactory.gridFactory import GridFactory

    grade = GridFactory()
    lyr, feat = grade.getNewGridFromInom(inom)
    g = QgsGeometry(feat.geometry())
    # adensa para acompanhar a curvatura dos paralelos em UTM
    g = g.densifyByDistance(0.005)
    g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"),
                                       QgsCoordinateReferenceSystem(f"EPSG:{epsg}"), QgsProject.instance()))
    return grade, lyr, feat, g


def _grid(b, moldura, escala):
    r = processing.run("ferramentasedicao:makegrid", {
        "INPUT_FRAME": moldura, "INPUT_SCALE": ESCALAS6[escala], "GENERATE_LAT_LON_TICKS": True,
        "GENERATE_GRID_NUMBERS": True, "OUTPUT": "memory:", "OUTPUT_GRID_NUMBERS": "memory:"})
    for origem, destino in ((r["OUTPUT"], "edicao_grid_edicao_l"), (r["OUTPUT_GRID_NUMBERS"], "edicao_grid_numerico_p")):
        if isinstance(origem, str):
            origem = QgsProject.instance().mapLayer(origem) or QgsVectorLayer(origem, "g", "memory")
        campos = {f.name() for f in origem.fields()} & {f.name() for f in b[destino].fields()} - {"fid", "id"}
        b.inserir(destino, [(f.geometry(), {c: f[c] for c in campos}) for f in origem.getFeatures()])


def _faixas(via):
    """Caminho carroçável chega sem número de faixas e pistas; o ponto de mudança exige número."""
    idx = {c: via.fields().indexOf(c) for c in ("nr_faixas", "nr_pistas")}
    mud = {}
    for f in via.getFeatures():
        d = {i: "1" for c, i in idx.items() if f[c] in (None, NULL, "")}
        if d:
            mud[f.id()] = d
    via.dataProvider().changeAttributeValues(mud)


def _ponto_cotado(b):
    """O algoritmo oficial esconde o ponto do ponto cotado; nas 5 folhas de treino ele aparece sempre."""
    lyr = b["elemnat_ponto_cotado_p"]
    i = lyr.fields().indexOf("suprimir_simbologia")
    lyr.dataProvider().changeAttributeValues({f.id(): {i: 2} for f in lyr.getFeatures()})


def _mudanca_em_rua(b):
    """Na carta generalizada, a rua transversal que saiu deixa emendas de duas ruas, e cada uma vira um traço
    de ponto de mudança. Entre dois arruamentos o desenho é o mesmo dos dois lados: o traço não diz nada."""
    vias, pontos = b["infra_via_deslocamento_l"], b["edicao_ponto_mudanca_p"]
    fora = []
    for f in pontos.getFeatures():
        area = f.geometry().boundingBox().buffered(1)
        tipos = {v["tipo"] for v in vias.getFeatures(QgsFeatureRequest().setFilterRect(area))
                 if v.geometry().distance(f.geometry()) < 1}
        if tipos and tipos <= {ARRUAMENTO}:
            fora.append(f.id())
    pontos.dataProvider().deleteFeatures(fora)
    pontos.reload()


def _escudos(b, escala):
    """Um número de rodovia por trecho: em escala menor, os de pistas paralelas caem um sobre o outro."""
    lyr, vias = b["edicao_identificador_trecho_rod_p"], b["infra_via_deslocamento_l"]
    mm, postos, fora, mud = escala, [], [], {}
    linhas = [f.geometry() for f in vias.getFeatures() if f["tipo"] == RODOVIA]
    for f in lyr.getFeatures():
        g, sigla = f.geometry(), f["sigla"]
        if any(s == sigla and g.distance(p) < 15 * mm for s, p in postos):
            fora.append(f.id())
            continue
        if any(g.distance(p) < 7 * mm for _, p in postos) and linhas:
            via = min(linhas, key=g.distance)
            base = via.lineLocatePoint(g)
            livres = [q for q in (via.interpolate(base + d * mm) for d in (8, -8, 12, -12, 16, -16) if 0 < base + d * mm < via.length())
                      if all(q.distance(p) >= 7 * mm for _, p in postos)]
            if livres:
                g = livres[0]
                novo = QgsGeometry(g)
                novo.convertToMultiType()
                mud[f.id()] = novo
        postos.append((sigla, g))
    lyr.dataProvider().changeGeometryValues(mud)
    lyr.dataProvider().deleteFeatures(fora)
    lyr.reload()


def _escudos_fora_das_obras(b, escala, livre_mm=2.1, alcance_mm=10):
    """O número da rodovia corre pela própria via até deixar de cobrir ponte, bueiro ou barragem."""
    lyr, vias = b["edicao_identificador_trecho_rod_p"], b["infra_via_deslocamento_l"]
    obras = [f.geometry() for c in ("infra_elemento_viario_l", "infra_barragem_l") for f in b[c].getFeatures()]
    escudos = {f.id(): f.geometry() for f in lyr.getFeatures()}
    mud = {}
    for i, g in escudos.items():
        if all(g.distance(o) >= livre_mm * escala for o in obras):
            continue
        area = g.boundingBox().buffered((alcance_mm + 2) * escala)
        perto = [v.geometry() for v in vias.getFeatures(QgsFeatureRequest().setFilterRect(area)) if v["tipo"] == RODOVIA]
        if not perto:
            continue
        eixo = QgsGeometry.unaryUnion(perto).mergeLines()
        eixo = min((QgsGeometry(p) for p in eixo.asGeometryCollection()) if eixo.isMultipart() else [eixo], key=g.distance)
        base = eixo.lineLocatePoint(g)
        for passo in range(1, int(alcance_mm * 2) + 1):
            lugares = [eixo.interpolate(d) for d in (base + passo * escala / 2, base - passo * escala / 2) if 0 < d < eixo.length()]
            livres = [q for q in lugares if all(q.distance(o) >= livre_mm * escala for o in obras)
                      and all(q.distance(e) >= 5 * escala for k, e in escudos.items() if k != i)]
            if livres:
                escudos[i] = livres[0]
                novo = QgsGeometry(livres[0])
                novo.convertToMultiType()
                mud[i] = novo
                break
    lyr.dataProvider().changeGeometryValues(mud)
    lyr.reload()


def _limite_especial(b, moldura_geom):
    """Contorno das áreas especiais, sem o trecho que coincide com a moldura."""
    borda = moldura_geom.convertToType(QgsWkbTypes.LineGeometry, True).buffer(2, 4)
    saida = []
    for f in b["llp_limite_especial_a"].getFeatures():
        linha = f.geometry().convertToType(QgsWkbTypes.LineGeometry, True).difference(borda)
        if linha.isEmpty():
            continue
        saida.append((linha, {"nome": f["nome"], "tipo": f["tipo"], "geometria_aproximada": f["geometria_aproximada"],
                              "sobreposto": 2, "exibir_rotulo_aproximado": 1, "visivel": 1}))
    b.inserir("edicao_limite_especial_l", saida)


def executar(gpkg, inom, epsg, escala, registrar=print):
    b = Banco(gpkg)
    _, _, _, geom = moldura_da_folha(inom, epsg)
    if b["aux_moldura_a"].featureCount() == 0:
        campos = [f.name() for f in b["aux_moldura_a"].fields()]
        b.inserir("aux_moldura_a", [(geom, {k: v for k, v in (("nome", inom), ("inom", inom), ("mi", inom)) if k in campos})])
    m = b["aux_moldura_a"]
    e6, e4 = ESCALAS6[escala], ESCALAS4[escala]
    fe = "ferramentasedicao:"
    via, dren = b["infra_via_deslocamento_l"], b["elemnat_trecho_drenagem_l"]
    fer, massa = b["infra_ferrovia_l"], b["cobter_massa_dagua_a"]
    editaveis = [n for n in _tabelas_editaveis(gpkg)]

    registro = QgsApplication.processingRegistry()

    def alg(nome, **p):
        for d in registro.algorithmById(fe + nome).parameterDefinitions():
            if d.name() not in p and d.name().startswith(("ONLY_SELECTED", "ONLU_SELECTED")):
                p[d.name()] = False
        return lambda: processing.run(fe + nome, p)

    passos = [
        ("atributos que faltam no 3.0", lambda: b.completados.update(completar(b, registrar))),
        ("número de faixas ausente", lambda: _faixas(via)),
        ("grid", lambda: _grid(b, m, escala)),
        ("orientação das curvas", alg("setcurveorientation", INPUT=b["elemnat_curva_nivel_l"], ORIENTATION=0)),
        ("atributos de edição", alg("changeattributetopo", INPUT_LAYER=[b[n] for n in editaveis], SCALE=e6)),
        ("ponto dos pontos cotados", lambda: _ponto_cotado(b)),
        ("limite especial", lambda: _limite_especial(b, geom)),
        ("cota mais alta", alg("highestspotontheframe", INPUT_LAYER_P=b["elemnat_ponto_cotado_p"], INPUT_SPOT_FIELD="cota",
                              INPUT_HIGHEST_SPOT_FIELD="cota_mais_alta", INPUT_FRAME=m)),
        ("tamanho do texto de rios", alg("sizetextriverline", BUFFER=1, INPUT_FRAME_A=m, INPUT_LAYER_L=dren, PRODUCT=1, SCALE=e6)),
        ("rotação de edificações", alg("definebuildingrotation", INPUT=b["constr_edificacao_p"],
                                       INPUT_BUILT_UP_AREAS=b["cobter_area_edificada_a"], INPUT_DRAINAGES=dren, INPUT_FIELD="simb_rot",
                                       INPUT_MIN_DIST=escala * 2, INPUT_RAILWAYS=fer, INPUT_ROADS=via, INPUT_WATER_BODIES=massa)),
        ("largura de barragens", alg("damWidth", INPUT_DAM=b["infra_barragem_l"], INPUT_FIELDS="largura_simbologia", INPUT_HIGHWAY=via)),
        ("largura de pontes e bueiros", alg("bridgeandmanholewidth", INPUT_FIELD_LAYER_L="largura_simbologia",
                                            INPUT_HIGHWAY=via, INPUT_LAYER_L=b["infra_elemento_viario_l"])),
        ("pontes encostadas na via", lambda: pontes.ajustar(b, escala)),
        ("rotação de quedas d'água", alg("rapidsandwaterfallrotation", INPUT_DRAINAGE=dren, INPUT_FIELD_LAYER_P="simb_rot",
                                         INPUT_LAYER_P=b["elemnat_elemento_hidrografico_p"], INPUT_MIN_DIST=1)),
        ("rotação de sumidouros", alg("definespillwaysinkrotation", INPUT=b["elemnat_sumidouro_vertedouro_p"], INPUT_DRAINAGES=dren,
                                      INPUT_FIELD="simb_rot")),
        ("identificador de rodovia", alg("insertroadmarker", INPUT_FRAME=m, MARKER=b["edicao_identificador_trecho_rod_p"], ROAD=via, SCALE=e6)),
        ("torres de energia", alg("insertEnergyTower", INPUT_ENERGY=b["infra_elemento_energia_l"], INPUT_FRAME=m,
                                  INPUT_TOWER=b["edicao_simb_torre_energia_p"], MIN_DISTANCE_FROM_FRAME=3, SCALE=e6)),
        ("borda de elemento hidrográfico", alg("placeborderofhydrographicelement", INPUT=b["elemnat_elemento_hidrografico_a"],
                                               INPUT_SYMBOL_LAYER=b["edicao_borda_elemento_hidrografico_l"], INPUT_WATER_BODIES=massa)),
        ("símbolos de vegetação", alg("placevegetationsymbol", INPUT=b["cobter_vegetacao_a"],
                                      INPUT_SYMBOL_LAYER=b["edicao_simb_vegetacao_p"], SCALE=e6)),
        ("ponto de mudança", alg("placepointofchange", FRAME_LAYER=m, INPUT=via, LABEL_LAYER=b["edicao_texto_generico_l"],
                                 PRODUCT_TYPE=1, SCALE=e6, SYMBOL_LAYER=b["edicao_ponto_mudanca_p"], TOLERANCE=0,
                                 OUTPUT="memory:")),
        ("símbolos de ocupação do solo", alg("placepointsymbolinsidearea", INPUT=b["constr_ocupacao_solo_a"],
                                             INPUT_SYMBOL_LAYER=b["edicao_simb_area_p"], INPUT_VISIBLE_FIELD="visivel", SCALE=e6)),
        ("símbolos de extração mineral", alg("placemineralextractionsymbol", HIDE_FEATS=False, INPUT=b["constr_extracao_mineral_a"],
                                             INPUT_SYMBOL_LAYER=b["edicao_simb_area_p"], INPUT_VISIBLE_FIELD="visivel", SCALE=e4)),
        ("símbolos de energia", alg("placepowerplantsymbol", HIDE_FEATS=False, INPUT=b["infra_elemento_energia_a"],
                                    INPUT_SYMBOL_LAYER=b["edicao_simb_area_p"], INPUT_VISIBLE_FIELD="visivel", SCALE=e4)),
        ("símbolos de edificação", alg("placebuildingsymbol", INPUT=b["constr_edificacao_a"], INPUT_SYMBOL_LAYER=b["edicao_simb_area_p"],
                                       INPUT_SYMBOL_LAYER_ROTATION_FIELD="simb_rot")),
        ("rótulo das curvas mestras", alg("placemastercontourlabels", INPUT=b["elemnat_curva_nivel_l"], HEIGHT_FIELD="cota",
                                          CONTOUR_SYMBOL_LAYER=b["edicao_simb_cota_mestra_l"],
                                          MAP_LAYERS=[b[n] for n in ("constr_edificacao_p", "constr_edificacao_a", "infra_via_deslocamento_l",
                                                                     "elemnat_trecho_drenagem_l", "elemnat_ponto_cotado_p")],
                                          GEOGRAPHIC_BOUNDARY=m, SCALE=e6)),
    ]
    if escala > 25:
        passos += [("pontos de mudança entre ruas", lambda: _mudanca_em_rua(b)), ("números de rodovia repetidos", lambda: _escudos(b, escala))]
    passos.append(("números de rodovia fora das pontes", lambda: _escudos_fora_das_obras(b, escala)))
    rel = []
    for nome, f in passos:
        t = time.time()
        try:
            f()
            erros = b.gravar()
            rel.append({"passo": nome, "ok": not erros, "erro": str(erros)[:400] if erros else "", "s": round(time.time() - t, 1)})
        except Exception as e:  # um passo com falha não pode derrubar a carta inteira
            for lyr in b.camadas.values():
                if lyr.isEditable():
                    lyr.rollBack()
            rel.append({"passo": nome, "ok": False, "erro": f"{type(e).__name__}: {e}"[:400], "s": round(time.time() - t, 1)})
        registrar(f"  {'ok  ' if rel[-1]['ok'] else 'FALHA'} {nome} ({rel[-1]['s']} s) {rel[-1]['erro']}")
    return b, rel


def _tabelas_editaveis(gpkg):
    from osgeo import ogr

    ds = ogr.Open(gpkg)
    nomes = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount()) if ds.GetLayer(i).GetFeatureCount() > 0]
    return [n for n in nomes if n.split("_")[0] in ("cobter", "constr", "elemnat", "infra", "llp")]
