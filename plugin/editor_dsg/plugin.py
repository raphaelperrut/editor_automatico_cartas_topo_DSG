"""Registra o provedor de Processing e o item de menu."""
from qgis.core import QgsApplication
from qgis.PyQt.QtGui import QIcon

try:                                   # Qt 6
    from qgis.PyQt.QtGui import QAction
except ImportError:                    # Qt 5
    from qgis.PyQt.QtWidgets import QAction

from .provedor import Provedor


class PluginEditor:
    def __init__(self, iface):
        self.iface, self.provedor, self.acao = iface, None, None

    def initProcessing(self):
        self.provedor = Provedor()
        QgsApplication.processingRegistry().addProvider(self.provedor)

    def initGui(self):
        self.initProcessing()
        self.acao = QAction(QIcon(self.provedor.caminho_icone()), "Editar carta...", self.iface.mainWindow())
        self.acao.triggered.connect(self.abrir)
        self.iface.addPluginToVectorMenu("Editor de Cartas DSG", self.acao)

    def abrir(self):
        from qgis import processing
        processing.execAlgorithmDialog("editor_cartas_dsg:editar")

    def unload(self):
        if self.acao:
            self.iface.removePluginVectorMenu("Editor de Cartas DSG", self.acao)
        if self.provedor:
            QgsApplication.processingRegistry().removeProvider(self.provedor)
