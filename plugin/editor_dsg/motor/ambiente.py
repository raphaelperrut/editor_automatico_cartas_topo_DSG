# -*- coding: utf-8 -*-
"""Sobe o QGIS sem interface e carrega o DSGTools e o Ferramentas de Edição.

Os dois plugins foram escritos para camadas PostGIS: descobrem a classe por
layer.dataProvider().uri().table(). Aqui as camadas vêm de GeoPackage, então
uri() é estendido para devolver o nome da tabela também nesse caso.
"""
import os
import sys
import warnings

if os.name == "posix" and not os.environ.get("DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qt6  # noqa: E402

qt6.preparar()  # antes de qualquer código de terceiros

from qgis.core import QgsApplication, QgsDataProvider, QgsDataSourceUri, QgsExpression  # noqa: E402

ALGS_DSGTOOLS = (
    "ValidationAlgs.deaggregateGeometriesAlgorithm",
    "ValidationAlgs.mergeLinesAlgorithm",
    "GeneralizationAlgs.generalizeNetworkEdgesFromLengthAlgorithm",
    "GeneralizationAlgs.reclassifyGroupsOfPixelsToNearestNeighborAlgorithm",
)

_app = None
pasta_fontes, familias = "", {}  # arquivo da fonte -> famílias com que o sistema a registrou
_uri_original = QgsDataProvider.uri


class _Uri(QgsDataSourceUri):
    tabela = ""

    def table(self):
        return self.tabela


def _uri(self):
    if self.name() == "ogr":
        u = _Uri()
        fonte = self.dataSourceUri()
        if "layername=" in fonte:
            u.tabela = fonte.split("layername=")[1].split("|")[0]
        return u
    return _uri_original(self)


def _carregar_fontes(terceiros):
    from qgis.PyQt.QtGui import QFontDatabase

    global pasta_fontes
    pasta = pasta_fontes = os.path.join(terceiros, "fontes")
    if os.path.isdir(pasta):
        for raiz, _, arqs in os.walk(pasta):
            for a in arqs:
                if a.lower().endswith((".ttf", ".otf")):
                    n = QFontDatabase.addApplicationFont(os.path.join(raiz, a))
                    familias[a] = list(QFontDatabase.applicationFontFamilies(n)) if n >= 0 else []


def _dsgtools_minimo(terceiros):
    """Registra o pacote DsgTools sem executar seu __init__, que carrega toda a
    interface e, nas versões atuais, exige um QGIS mais novo que o de produção."""
    import types

    if "DsgTools" not in sys.modules:
        pacote = types.ModuleType("DsgTools")
        pacote.__path__ = [os.path.join(terceiros, "DsgTools")]
        sys.modules["DsgTools"] = pacote


def _provedor_dsgtools():
    """Provedor 'dsgtools' só com os algoritmos que o Ferramentas de Edição chama."""
    import importlib
    import inspect

    from qgis.core import QgsProcessingAlgorithm, QgsProcessingProvider

    class Provedor(QgsProcessingProvider):
        def id(self):
            return "dsgtools"

        def name(self):
            return "DSGTools (mínimo)"

        def loadAlgorithms(self):
            for modulo in ALGS_DSGTOOLS:
                nome = "DsgTools.core.DSGToolsProcessingAlgs.Algs." + modulo
                mod = importlib.import_module(nome)
                for _, cls in inspect.getmembers(mod, inspect.isclass):
                    if cls.__module__ == nome and issubclass(cls, QgsProcessingAlgorithm):
                        self.addAlgorithm(cls())

    return Provedor()


def _paleta(terceiros):
    """Paleta de cores oficial: os estilos buscam as cores do projeto por project_color('...')."""
    from qgis.core import QgsProject, QgsSymbolLayerUtils
    from qgis.PyQt.QtCore import QFile

    arq = os.path.join(terceiros, "ferramentas_edicao", "modules", "mapBuilder", "resources", "products", "common",
                       "paleta.gpl")
    cores = QgsSymbolLayerUtils.importColorsFromGpl(QFile(arq), "paleta")[0]
    QgsProject.instance().setProjectColors(cores)


def _campo_repetido():
    """O QGIS 4 recusa numerar feições num campo que já existe; os algoritmos oficiais fazem isso em cadeia
    e não usam o segundo campo, que aqui ganha outro nome."""
    import processing
    import qgis.processing

    original = processing.run

    def rodar(alg, parametros, *a, **k):
        if alg == "native:addautoincrementalfield" and hasattr(parametros.get("INPUT"), "fields"):
            existentes = {f.name().lower() for f in parametros["INPUT"].fields()}
            nome, n = parametros["FIELD_NAME"], 2
            while nome.lower() in existentes:
                nome, n = f"{parametros['FIELD_NAME']}_{n}", n + 1
            parametros = dict(parametros, FIELD_NAME=nome)
        return original(alg, parametros, *a, **k)

    processing.run = qgis.processing.run = rodar  # os plugins importam por um nome ou pelo outro


def iniciar(terceiros):
    global _app
    if _app is not None:
        return _app
    _app = QgsApplication([], True)
    if os.name == "posix" and not os.environ.get("QGIS_PREFIX_PATH"):
        import qgis

        # .../share/qgis/python/qgis no pacote próprio; no Debian o módulo fica fora do prefixo, que é /usr
        raiz = os.path.abspath(os.path.join(os.path.dirname(qgis.__file__), *[os.pardir] * 4))
        QgsApplication.setPrefixPath(raiz if os.path.isdir(os.path.join(raiz, "share", "qgis", "resources")) else "/usr", True)
    QgsApplication.initQgis()
    base = QgsApplication.pkgDataPath()
    # as cópias embutidas vêm antes de versões do DSGTools e do Ferramentas de Edição instaladas no QGIS
    sys.path.insert(0, terceiros)
    for p in (os.path.join(base, "python", "plugins"), "/usr/share/qgis/python/plugins", os.path.join(terceiros, "bibliotecas")):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)
    QgsDataProvider.uri = _uri
    _carregar_fontes(terceiros)
    _paleta(terceiros)
    from processing.core.Processing import Processing

    Processing.initialize()
    warnings.simplefilter("ignore")  # o QGIS religa os avisos de função antiga ao carregar
    _campo_repetido()
    _dsgtools_minimo(terceiros)
    from ferramentas_edicao.modules.processings.provider import Provider

    reg = QgsApplication.processingRegistry()
    _app._provedores = [Provider(), _provedor_dsgtools()]
    for p in _app._provedores:
        reg.addProvider(p)
    from ferramentas_edicao.modules.expressionFunctions.functions import createCustomGridNumbers as cg

    QgsExpression.registerFunction(cg.longNumber)
    QgsExpression.registerFunction(cg.shortNumber)
    return _app
