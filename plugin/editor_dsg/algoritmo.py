"""Algoritmo do Processing. O motor roda em outro processo, para não mexer no projeto aberto."""
import os
import queue
import re
import subprocess
import sys
import threading

from qgis.core import (QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingOutputFile, QgsProcessingParameterBoolean, QgsProcessingParameterEnum,
                       QgsProcessingParameterFile, QgsProcessingParameterFolderDestination, QgsProcessingParameterString,
                       QgsProject, QgsRasterLayer)


def python_do_qgis():
    """O Python que acompanha o QGIS; dentro do QGIS do Windows, sys.executable é o próprio programa."""
    nomes = ("python3.exe", "python.exe") if os.name == "nt" else (f"python3.{sys.version_info[1]}", "python3")
    if os.path.basename(sys.executable).lower().startswith("python"):
        return sys.executable
    pastas = [sys.exec_prefix, sys.base_exec_prefix] if os.name == "nt" else \
        [os.path.join(sys.exec_prefix, "bin"), os.path.dirname(sys.executable), "/usr/bin"]
    for p in pastas:
        for n in nomes:
            if os.path.exists(os.path.join(p, n)):
                return os.path.join(p, n)
    raise QgsProcessingException("Não encontrei o Python do QGIS.")


RESOLUCOES = (300, 400, 500)


class EditarCarta(QgsProcessingAlgorithm):
    ENTRADA, ZIP, NOME, DADOS, DPI, TIF, PDF, REDESENHAR, CARREGAR, SAIDA, RELATORIO = (
        "ENTRADA", "ZIP", "NOME", "DADOS", "DPI", "TIF", "PDF", "REDESENHAR", "CARREGAR", "SAIDA", "RELATORIO")

    def name(self):
        return "editar"

    def displayName(self):
        return "Editar carta topográfica (vetores para GeoTIFF e PDF)"

    def createInstance(self):
        return EditarCarta()

    def shortHelpString(self):
        return ("Recebe os vetores EDGV 3.0 de uma folha 1:25.000 e entrega a carta pronta em GeoTIFF e PDF, "
                "com simbologia, nomes, moldura e legenda da ET-RDG.\n\n"
                "Entrada: a pasta com os shapefiles da folha ou o .zip do BDGEx. Os dados de entrada nunca são alterados. "
                "O enquadramento (INOM) é calculado pela posição dos vetores.\n\n"
                "Dados da folha: arquivo JSON com nome, fases de produção e informações técnicas. "
                "Há um modelo em exemplos/folha_modelo.json, na pasta do plugin.\n\n"
                "Ajuste à mão: a pasta de saída recebe um GeoPackage com os nomes já posicionados nos atributos oficiais "
                "de edição. Mova o que quiser no QGIS e rode de novo com a opção de redesenhar.\n\n"
                "Leva cerca de 1 a 2 minutos por folha e usa até 5 GB de memória. O resultado é um rascunho: revise antes de publicar.")

    def initAlgorithm(self, config=None):
        pasta = getattr(QgsProcessingParameterFile, "Behavior", QgsProcessingParameterFile).Folder
        self.addParameter(QgsProcessingParameterFile(self.ENTRADA, "Pasta com os shapefiles da folha", behavior=pasta, optional=True))
        self.addParameter(QgsProcessingParameterFile(self.ZIP, "Ou o .zip do BDGEx", extension="zip", optional=True))
        self.addParameter(QgsProcessingParameterString(self.NOME, "Nome da carta (vazio = o do JSON ou o INOM)", optional=True))
        self.addParameter(QgsProcessingParameterFile(self.DADOS, "Dados da folha (JSON)", extension="json", optional=True))
        self.addParameter(QgsProcessingParameterEnum(self.DPI, "Resolução de saída", [f"{d} dpi" for d in RESOLUCOES],
                                                     defaultValue=RESOLUCOES.index(400)))
        self.addParameter(QgsProcessingParameterBoolean(self.TIF, "Gerar GeoTIFF", defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(self.PDF, "Gerar PDF", defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(self.REDESENHAR, "Só redesenhar o GeoPackage já editado da pasta de saída",
                                                        defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(self.CARREGAR, "Abrir a carta no projeto", defaultValue=True))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SAIDA, "Pasta de saída"))
        self.addOutput(QgsProcessingOutputFile(self.RELATORIO, "Relatório"))

    def processAlgorithm(self, parameters, context, feedback):
        def txt(n):
            return self.parameterAsString(parameters, n, context)

        def sim(n):
            return self.parameterAsBool(parameters, n, context)

        entrada = txt(self.ENTRADA) or txt(self.ZIP)
        if not entrada:
            raise QgsProcessingException("Informe a pasta dos shapefiles ou o .zip da folha.")
        if not sim(self.TIF) and not sim(self.PDF):
            raise QgsProcessingException("Escolha ao menos um formato: GeoTIFF ou PDF.")
        saida = txt(self.SAIDA)
        cmd = [python_do_qgis(), "-u", "-W", "ignore", os.path.join(os.path.dirname(__file__), "editar_carta.py"), entrada, saida]
        for opcao, valor in (("--nome", txt(self.NOME)), ("--dados", txt(self.DADOS))):
            if valor:
                cmd += [opcao, valor]
        cmd += ["--dpi", str(RESOLUCOES[self.parameterAsEnum(parameters, self.DPI, context)])]
        cmd += [] if sim(self.PDF) else ["--so-tif"]
        cmd += [] if sim(self.TIF) else ["--so-pdf"]
        cmd += ["--redesenhar"] if sim(self.REDESENHAR) else []
        amb = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        extra = {"creationflags": 0x08000000} if os.name == "nt" else {}  # sem janela preta no Windows
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", env=amb, **extra)
        linhas = queue.Queue()
        threading.Thread(target=lambda: [linhas.put(x) for x in proc.stdout] + [linhas.put(None)], daemon=True).start()
        arquivos, ultimas = [], []
        while True:
            if feedback.isCanceled():
                proc.kill()
                return {}
            try:
                linha = linhas.get(timeout=0.5)
            except queue.Empty:
                continue
            if linha is None:
                break
            linha = linha.rstrip()
            ultimas = (ultimas + [linha])[-15:]
            m = re.match(r"\[\s*(\d+)%\] (.*)", linha)
            if m:
                feedback.setProgress(int(m.group(1)))
                feedback.setProgressText(m.group(2))
            elif linha.startswith("SAIDA: "):
                arquivos.append(linha[7:])
            elif linha.startswith("AVISO") or "FALHA" in linha:
                feedback.reportError(linha)
            elif linha.startswith("  "):
                feedback.pushInfo(linha)
        if proc.wait() != 0 or not arquivos:
            raise QgsProcessingException("O editor parou antes de terminar:\n" + "\n".join(ultimas))
        self._abrir = [a for a in arquivos if a.endswith(".tif")] if sim(self.CARREGAR) else []
        base = os.path.splitext(arquivos[0])[0]
        return {self.SAIDA: saida, self.RELATORIO: base + "_relatorio.md"}

    def postProcessAlgorithm(self, context, feedback):
        for a in getattr(self, "_abrir", []):
            lyr = QgsRasterLayer(a, os.path.splitext(os.path.basename(a))[0])
            if lyr.isValid():
                (context.project() or QgsProject.instance()).addMapLayer(lyr)
        return {}
