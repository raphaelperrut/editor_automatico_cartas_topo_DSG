import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algoritmo import EditarCarta


class Provedor(QgsProcessingProvider):
    def loadAlgorithms(self):
        self.addAlgorithm(EditarCarta())

    def id(self):
        return "editor_cartas_dsg"

    def name(self):
        return "Editor de Cartas DSG"

    @staticmethod
    def caminho_icone():
        return os.path.join(os.path.dirname(__file__), "icone.svg")

    def icon(self):
        return QIcon(self.caminho_icone())
