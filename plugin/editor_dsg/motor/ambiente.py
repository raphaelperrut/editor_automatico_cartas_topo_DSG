# -*- coding: utf-8 -*-
"""Sobe o QGIS sem interface e carrega o DSGTools e o Ferramentas de Edição.

Os dois plugins foram escritos para camadas PostGIS: descobrem a classe por
layer.dataProvider().uri().table(). Aqui as camadas vêm de GeoPackage, então
uri() é estendido para devolver o nome da tabela também nesse caso.
"""
import os
import sys

if os.name == "posix" and not os.environ.get("DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication, QgsDataProvider, QgsDataSourceUri, QgsExpression  # noqa: E402

ALGS_DSGTOOLS = (
    "ValidationAlgs.deaggregateGeometriesAlgorithm",
    "ValidationAlgs.mergeLinesAlgorithm",
    "GeneralizationAlgs.generalizeNetworkEdgesFromLengthAlgorithm",
    "GeneralizationAlgs.reclassifyGroupsOfPixelsToNearestNeighborAlgorithm",
)

_app = None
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

    pasta = os.path.join(terceiros, "fontes")
    if os.path.isdir(pasta):
        for raiz, _, arqs in os.walk(pasta):
            for a in arqs:
                if a.lower().endswith((".ttf", ".otf")):
                    QFontDatabase.addApplicationFont(os.path.join(raiz, a))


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


def iniciar(terceiros):
    global _app
    if _app is not None:
        return _app
    _app = QgsApplication([], True)
    if os.name == "posix" and not os.environ.get("QGIS_PREFIX_PATH"):
        QgsApplication.setPrefixPath("/usr", True)
    QgsApplication.initQgis()
    base = QgsApplication.pkgDataPath()
    for p in (os.path.join(base, "python", "plugins"), "/usr/share/qgis/python/plugins", terceiros,
              os.path.join(terceiros, "bibliotecas")):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)
    QgsDataProvider.uri = _uri
    _carregar_fontes(terceiros)
    _paleta(terceiros)
    from processing.core.Processing import Processing

    Processing.initialize()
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
