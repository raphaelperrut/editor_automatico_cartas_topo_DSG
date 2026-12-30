# -*- coding: utf-8 -*-
"""Etapa 4: aplica estilos e folha modelo oficiais e exporta PDF e GeoTIFF."""
import json
import os

from osgeo import gdal
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsLayoutExporter,
    QgsNullSymbolRenderer,
    QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QT_VERSION

import curvas


def mde_das_curvas(gpkg, moldura, epsg, saida, passo=30):
    """MDE aproximado, interpolado das curvas e pontos cotados, só para o diagrama de elevação."""
    import numpy as np
    from osgeo import osr
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

    pts = []
    c = QgsVectorLayer(f"{gpkg}|layername=elemnat_curva_nivel_l", "c", "ogr")
    for f in c.getFeatures():
        g = f.geometry().densifyByDistance(passo * 2)  # a geometria precisa viver enquanto se percorrem os vértices
        pts += [(v.x(), v.y(), float(f["cota"])) for v in g.vertices()]
    p = QgsVectorLayer(f"{gpkg}|layername=elemnat_ponto_cotado_p", "p", "ogr")
    for f in p.getFeatures():
        g = f.geometry()
        for v in g.vertices():
            pts.append((v.x(), v.y(), float(f["cota"])))
    a = np.array(pts)
    r = moldura.boundingBox()
    r.grow(500)
    nx, ny = int(r.width() / passo), int(r.height() / passo)
    X, Y = np.meshgrid(r.xMinimum() + (np.arange(nx) + 0.5) * passo, r.yMaximum() - (np.arange(ny) + 0.5) * passo)
    z = LinearNDInterpolator(a[:, :2], a[:, 2])(X, Y)
    falta = np.isnan(z)
    z[falta] = NearestNDInterpolator(a[:, :2], a[:, 2])(X[falta], Y[falta])
    ds = gdal.GetDriverByName("GTiff").Create(saida, nx, ny, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((r.xMinimum(), passo, 0, r.yMaximum(), 0, -passo))
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    ds.SetProjection(s.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(z.astype("float32"))
    ds = None
    return saida


def _controlador(dados, terceiros):
    """Dados derivados do INOM (MI, escala, fuso), como faz o MapBuildController."""
    from ferramentas_edicao.controllers.mapBuilderControllerUtils import MapBuildControllerUtils
    from ferramentas_edicao.modules.mapBuilder.factories.gridFactory.gridFactory import GridFactory

    grade = GridFactory()
    inom = dados["inom"]
    escala = grade.getScale(inom)
    lyr, feat = grade.getNewGridFromInom(inom)
    info = dados.setdefault("info_tecnica", {})
    dados.update({
        "mi": grade.get_MI_MIR_from_inom(inom), "hemisphere": inom[0], "timeZone": int(inom[3:5]), "scale": escala,
        "epsg": MapBuildControllerUtils().getEpsg(inom[0], int(inom[3:5])),
        "equidistancia": int(info.get("equidistancia_personalizada", curvas.PADRAO.get(int(escala), 0))),
        "exibirAuxiliar": int(info.get("exibir_curva_auxiliar", 0)),
        "productType": "topoMap", "productName": "Carta Topográfica", "productVersion": "1.4", "versionFolder": "1_4",
        "tipo_produto": "Carta Topográfica", "useLayerFilter": False,
    })
    return lyr, feat


def _tela_ficticia(feat, dados):
    """O gerador de números da grade consulta a tela do QGIS; sem interface, recebe um equivalente."""
    from ferramentas_edicao.modules.gridGenerator import labeling_engine
    from qgis.core import QgsMapSettings
    from qgis.PyQt.QtCore import QSize

    class Tela:
        def mapSettings(self):
            s = QgsMapSettings()
            s.setOutputSize(QSize(1000, 1000))
            s.setExtent(feat.geometry().boundingBox())
            return s

    class Interface:
        def mapCanvas(self):
            return Tela()

    labeling_engine.iface = Interface()


class _QuadroHtml:
    """Faz um quadro HTML atender como o rótulo que o plugin procura."""

    def __init__(self, quadro):
        self.quadro = quadro

    def setText(self, html):
        self.quadro.setHtml(html)
        self.quadro.loadHtml()

    def setMode(self, *_):
        pass

    def refresh(self):
        pass

    def setVisibility(self, v):
        for q in self.quadro.frames():
            q.setVisibility(v)


def _achar_quadros(comp, modelo):
    """O QGIS atual converte os rótulos HTML da folha modelo em quadros sem nome. O plugin então não
    os encontra e as tabelas saem com os dados de exemplo. Religa cada quadro ao nome original."""
    import html
    import re

    textos = {}
    for m in re.finditer(r'<LayoutItem(?:\s+[\w:]+="[^"]*")*', open(modelo, encoding="utf-8").read()):
        ident, txt = re.search(r' id="([^"]+)"', m.group(0)), re.search(r'labelText="([^"]*)"', m.group(0))
        if ident and txt:
            textos[re.sub(r"\s+", "", html.unescape(txt.group(1)))] = ident.group(1)
    quadros = {}
    for m in comp.multiFrames():
        if hasattr(m, "html"):
            nome = textos.get(re.sub(r"\s+", "", m.html()))
            if nome:
                quadros[nome] = _QuadroHtml(m)
    original = comp.itemById
    comp.itemById = lambda nome: quadros.get(nome) or original(nome)
    return quadros


def _cotas_sempre(camadas):
    """No estilo oficial, o número do ponto cotado e o da rodovia somem quando encostam em outro texto ou símbolo.
    Aqui eles procuram lugar livre e, se não houver, aparecem assim mesmo."""
    from qgis.core import Qgis, QgsLabelLineSettings

    for c in camadas:
        if c.name() not in ("elemnat_ponto_cotado_p", "edicao_identificador_trecho_rod_p", "edicao_texto_generico_l") or c.labeling() is None:
            continue
        novo = c.labeling().clone()
        for p in novo.subProviders():
            s = novo.settings(p)
            lugar = s.placementSettings()
            lugar.setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
            s.setPlacementSettings(lugar)
            if c.name() == "edicao_texto_generico_l":  # a linha já é o lugar escolhido: o texto não corre sobre ela de um desenho para outro
                eixo = s.lineSettings()
                eixo.setLineAnchorPercent(0.5)
                eixo.setAnchorType(QgsLabelLineSettings.AnchorType.Strict)
                s.setLineSettings(eixo)
            novo.setSettings(s, p)
        c.setLabeling(novo)


def _populacao_suposta(camadas):
    """Nome de cidade sem população no vetor: a letra é escolhida por um valor suposto, só no estilo (ver completar.POPULACAO)."""
    from qgis.core import QgsRuleBasedLabeling

    from completar import POPULACAO

    for c in camadas:
        if c.name() != "llp_localidade_p" or not isinstance(c.labeling(), QgsRuleBasedLabeling):
            continue
        novo = c.labeling().clone()
        for regra in novo.rootRule().descendants():
            if "populacao" in regra.filterExpression():
                regra.setFilterExpression(regra.filterExpression().replace("populacao", POPULACAO))
        c.setLabeling(novo)


def _sem_mascaras(camadas):
    """Desliga as máscaras nativas dos rótulos, que deixam o QGIS 4 vários minutos em cada desenho.
    O recorte das linhas atrás dos textos é feito em `desenhar`."""
    for c in camadas:
        if c.labeling() is None:
            continue
        novo = c.labeling().clone()
        for p in novo.subProviders():
            s = novo.settings(p)
            formato = s.format()
            mascara = formato.mask()
            mascara.setMaskedSymbolLayers([])
            mascara.setEnabled(False)
            formato.setMask(mascara)
            s.setFormat(formato)
            novo.setSettings(s, p)
        c.setLabeling(novo)


def _cortes(camadas):
    """O estilo oficial 1.4 não tem regra para corte (sai em vermelho) e desenha o aterro por cima da via.
    Aqui os dois são refeitos com as medidas lidas nas cartas de treino: traços para fora, dos dois lados."""
    from qgis.core import (QgsHashedLineSymbolLayer, QgsLineSymbol, QgsRuleBasedRenderer, QgsSimpleLineSymbolLayer)
    from qgis.PyQt.QtGui import QColor

    cor = QColor(155, 44, 48)

    def simbolo(passo, com_linha):
        s = QgsLineSymbol()
        s.deleteSymbolLayer(0)
        for lado in (-1, 1):
            t = QgsHashedLineSymbolLayer(True, passo)
            t.setHashLength(0.6)
            t.setOffset(lado * 1.0)
            sub = QgsLineSymbol()
            sub.setColor(cor)
            sub.setWidth(0.12)
            t.setSubSymbol(sub)
            s.appendSymbolLayer(t)
            if com_linha:
                linha = QgsSimpleLineSymbolLayer(cor, 0.12)
                linha.setOffset(lado * 0.7)
                s.appendSymbolLayer(linha)
        return s

    for c in camadas:
        if c.name() == "infra_alteracao_fisiografica_antropica_l":
            raiz = QgsRuleBasedRenderer.Rule(None)
            for tipo, passo, linha in ((26, 1.0, True), (27, 1.5, False)):
                raiz.appendChild(QgsRuleBasedRenderer.Rule(simbolo(passo, linha), 0, 0, f"visivel = 1 AND tipo = {tipo}"))
            c.setRenderer(QgsRuleBasedRenderer(raiz))


def montar(gpkg, dados, terceiros, pasta_trabalho, ajustar=None):
    """Devolve o layout pronto. `ajustar(nome, camada)` roda após o estilo oficial."""
    from ferramentas_edicao.config.configDefaults import ConfigDefaults
    from ferramentas_edicao.factories.compositionSingleton import CompositionSingleton
    from ferramentas_edicao.factories.topoMapBuilder import TopoMapBuilder
    from ferramentas_edicao.modules.mapBuilder.factories.componentFactory import ComponentFactory

    dados = json.loads(json.dumps(dados))
    lyr, feat = _controlador(dados, terceiros)
    proj = QgsProject.instance()
    proj.setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))

    class Construtor(TopoMapBuilder):
        def getLayerFromPostgres(self, uri, d):
            return QgsVectorLayer(f"{gpkg}|layername={d['table']}", d["table"], "ogr")

        def getLayersFromDB(self, *a, **k):
            camadas, ids = super().getLayersFromDB(*a, **k)
            if ajustar and a[4] == "map":
                for c in camadas:
                    ajustar(c.name(), c)
            if a[4] == "map":
                self.camadas_carta = camadas
            return camadas, ids

    if not dados.get("mde_diagrama_elevacao"):
        import preparar

        _, _, _, g = preparar.moldura_da_folha(dados["inom"], dados["epsg"])
        mde = mde_das_curvas(gpkg, g, dados["epsg"], os.path.join(pasta_trabalho, dados["inom"] + "_mde.tif"))
        dados["mde_diagrama_elevacao"] = {"caminho_mde": mde, "epsg": str(dados["epsg"])}
    _tela_ficticia(feat, dados)
    padrao = ConfigDefaults()
    comp = CompositionSingleton(padrao).getComposition(dados).clone()
    obra = Construtor(componentFactory=ComponentFactory(), versionFolder=dados["versionFolder"])
    obra.setParams(dados, padrao, None, comp, feat, lyr)
    quadros = _achar_quadros(comp, os.path.join(str(obra.productPath), "topoMap.qpt"))
    # a folha modelo põe sempre a data de hoje; aqui vale a que o usuário informou
    from ferramentas_edicao.modules.mapBuilder.components.table import Table

    if dados.get("info_tecnica", {}).get("data_edicao"):
        Table.getDataEdicao = lambda _: dados["info_tecnica"]["data_edicao"]
    obra.run(False)
    _cortes(obra.camadas_carta)
    _cotas_sempre(obra.camadas_carta)
    _sem_mascaras(obra.camadas_carta)
    _populacao_suposta(obra.camadas_carta)
    import letras

    for estilo, (fam, est, estica) in letras.acertar(obra.camadas_carta).items():
        print(f"  ok   letra {estilo}: o QGIS usava outra; trocada por {fam} {est}" + (f", estreitada a {estica}%" if estica != 100 else ""), flush=True)
    if QT_VERSION >= 0x060000:
        import quadros as qd

        comp._figuras = qd.trocar(comp, quadros, pasta_trabalho)
    comp._obra = obra  # mantém vivos os objetos referenciados pelo layout
    comp._dados = dados
    return comp


def marcar_rascunho(comp):
    """Carimbo no pé da margem direita, embaixo das tabelas e da nota. Fica fora do quadro da carta: o agente lê os
    pixels do mapa para achar lugar livre e para comparar o antes e o depois."""
    from qgis.core import QgsLayoutItemLabel, QgsLayoutPoint, QgsLayoutSize, QgsUnitTypes
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QColor, QFont

    folha = comp.pageCollection().page(0).pageSize()
    vermelho = QColor(200, 0, 0)
    # a tabela de informações técnicas cresce com os dados de terceiros; com muitos, só cabe a marca baixa
    muitos = len(comp._dados.get("info_tecnica", {}).get("dados_terceiros") or []) > 4
    itens = (("RASCUNHO. Não distribuir.", 14, 0.974, 0.014, False),) if muitos else (
        ("RASCUNHO", 30, 0.951, 0.024, True), ("Edição automática, sem aprovação. Não distribuir.", 10, 0.9765, 0.011, False))
    for texto, corpo, y, alt, quadro in itens:
        r = QgsLayoutItemLabel(comp)
        r.setText(texto)
        letra = QFont("Noto Sans", corpo)
        letra.setBold(True)
        r.setFont(letra)
        r.setFontColor(vermelho)
        r.setHAlign(Qt.AlignmentFlag.AlignHCenter)
        r.setVAlign(Qt.AlignmentFlag.AlignVCenter)
        comp.addLayoutItem(r)
        r.attemptMove(QgsLayoutPoint(folha.width() * 0.862, folha.height() * y, QgsUnitTypes.LayoutMillimeters))
        r.attemptResize(QgsLayoutSize(folha.width() * 0.125, folha.height() * alt, QgsUnitTypes.LayoutMillimeters))
        if quadro:
            r.setFrameEnabled(True)
            r.setFrameStrokeColor(vermelho)
        r.setZValue(10000)


FUNDO_OCULTO = ("edicao_grid_edicao_l", "elemnat_curva_nivel_l", "elemnat_trecho_drenagem_l", "infra_elemento_energia_l",
                "infra_ferrovia_l", "infra_via_deslocamento_l")


def _imagem(comp, base, dpi):
    s = QgsLayoutExporter.ImageExportSettings()
    s.dpi, s.generateWorldFile = dpi, True
    if QgsLayoutExporter(comp).exportToImage(base, s) != QgsLayoutExporter.Success:
        raise RuntimeError("falha ao desenhar a carta")
    return base


def _rotulos(camadas, visiveis):
    for c in camadas:
        if c.labeling() is not None:
            c.setLabelsEnabled(bool(visiveis(c)))


def _tramas(camadas, arquivo, ligada):
    """Liga ou desliga as tramas de vegetação que o masks.json manda apagar atrás dos textos."""
    veg = next((c for c in camadas if c.name() == "cobter_vegetacao_a"), None)
    if veg is None or veg.renderer().type() != "RuleRenderer":
        return
    alvos = {(r, tuple(cam)) for prov in json.load(open(arquivo, encoding="utf-8")).values() for lista in prov.values()
             for n, r, cam in lista if n == "cobter_vegetacao_a"}
    novo = veg.renderer().clone()
    for regra in novo.rootRule().descendants():
        for chave, caminho in alvos:
            if chave == regra.ruleKey() and len(caminho) == 1 and regra.symbol():
                simb = regra.symbol()
                if caminho[0] < simb.symbolLayerCount():
                    simb.symbolLayer(caminho[0]).setEnabled(ligada)
    veg.setRenderer(novo)


def desenhar(comp, base, dpi=400, halo_mm=0.2):
    """Desenha a folha com os textos recortando as linhas de baixo, como manda o masks.json.

    As máscaras nativas não servem aqui: o plugin as liga por posição, o que o QGIS deixou de
    aceitar na versão 3.30, e a folha inteira a 300 dpi passa de 10 GB de memória. São então
    três desenhos: a carta sem textos, o fundo sem as linhas e o fundo com os textos. O texto e um
    contorno de 0,2 mm em volta dele vêm do último.
    """
    import numpy as np

    from imagem import dilatar, ler_rgb as ler

    camadas, obra = comp._obra.camadas_carta, comp._obra
    ligadas = {c.id() for c in camadas if c.labeling() is not None and c.labelsEnabled()}
    mascaras = os.path.join(str(obra.productPath), "masks.json")

    # as linhas somem com um renderizador nulo, e não pela remoção da camada, para manter seus nomes
    linhas = {c.id(): c for c in camadas if c.name() in FUNDO_OCULTO}
    originais = {k: c.renderer().clone() for k, c in linhas.items()}
    _rotulos(camadas, lambda c: False)
    sem = ler(_imagem(comp, base + ".tif", dpi))
    _tramas(camadas, mascaras, False)
    for c in linhas.values():
        c.setRenderer(QgsNullSymbolRenderer())
    fundo = ler(_imagem(comp, base + "_1.tif", dpi))
    _rotulos(camadas, lambda c: c.id() in ligadas)
    com = ler(_imagem(comp, base + "_2.tif", dpi))
    for k, c in linhas.items():
        c.setRenderer(originais[k])
    _tramas(camadas, mascaras, True)
    r = max(1, round(halo_mm * dpi / 25.4))
    # em faixas, para a folha a 500 dpi (200 milhões de pixels) caber em memória comum
    for ini in range(0, sem.shape[0], 1024):
        a, z = max(0, ini - r), min(sem.shape[0], ini + 1024 + r)
        c, f = com[a:z], fundo[a:z]
        halo = dilatar((np.maximum(c, f) - np.minimum(c, f)).max(2) > 12, r)
        fim = min(ini + 1024, sem.shape[0])
        halo = halo[ini - a:fim - a]
        sem[ini:fim][halo] = com[ini:fim][halo]
    com = sem
    # georreferência do arquivo original é mantida: regrava só os pixels
    ds = gdal.Open(base + ".tif", gdal.GA_Update)
    for b in range(3):
        ds.GetRasterBand(b + 1).WriteArray(com[:, :, b])
    ds = None
    for n in ("_1", "_2"):
        for ext in (".tif", ".tfw", ".tif.aux.xml"):
            if os.path.exists(base + n + ext):
                os.remove(base + n + ext)
    return base + ".tif"


def exportar(comp, base, dpi=400, pdf=True, tif=True):
    """GeoTIFF em SIRGAS 2000 e PDF georreferenciado, os dois a partir do mesmo desenho."""
    saidas, epsg = {}, comp._dados["epsg"]
    utm = desenhar(comp, base + "_utm", dpi)
    if tif:
        # mesmo tratamento do plugin: reprojeta para SIRGAS 2000 e comprime em JPEG
        gdal.Warp(base + "_geo.tif", utm, srcSRS=f"EPSG:{epsg}", dstSRS="EPSG:4674", multithread=True)
        gdal.Translate(base + ".tif", base + "_geo.tif", bandList=[1, 2, 3], creationOptions=[
            "COMPRESS=JPEG", "JPEG_QUALITY=90", "TILED=YES", "PHOTOMETRIC=YCBCR"],
            metadataOptions=[f"TIFFTAG_XRESOLUTION={dpi}", f"TIFFTAG_YRESOLUTION={dpi}", "TIFFTAG_RESOLUTIONUNIT=2"])
        os.remove(base + "_geo.tif")
        saidas["tif"] = base + ".tif"
    if pdf:
        gdal.Translate(base + ".pdf", utm, format="PDF", bandList=[1, 2, 3], outputSRS=f"EPSG:{epsg}",
                       creationOptions=[f"DPI={dpi}", "COMPRESS=JPEG", "JPEG_QUALITY=92"])
        saidas["pdf"] = base + ".pdf"
    for ext in (utm, base + "_utm.tfw", utm + ".aux.xml", base + ".pdf.aux.xml", base + ".tif.aux.xml"):
        if os.path.exists(ext):
            os.remove(ext)
    return saidas
