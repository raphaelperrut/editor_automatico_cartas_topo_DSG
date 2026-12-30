"""Algoritmo do Processing. O motor roda em outro processo, para não mexer no projeto aberto."""
import os
import queue
import re
import subprocess
import sys
import threading

from qgis.core import (QgsApplication, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingOutputFile, QgsProcessingParameterBoolean, QgsProcessingParameterEnum,
                       QgsProcessingParameterFile, QgsProcessingParameterFolderDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterString,
                       QgsProject, QgsProjUtils, QgsRasterLayer)

from . import padroes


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


def ambiente_do_qgis():
    """Variáveis com que o Python de fora acha o mesmo QGIS que está aberto.

    No Windows, só o programa QGIS sabe onde está o módulo `qgis`: o python.exe que o acompanha não acha sozinho.
    Dado o caminho do módulo, `qgis/__init__.py` cuida das DLLs e do resto. Os plugins do usuário ficam de fora,
    para não trocar as versões que o editor traz.
    """
    import qgis

    amb = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    do_usuario = os.path.normcase(os.path.abspath(QgsApplication.qgisSettingsDirPath() or os.path.expanduser("~/.qgis")))
    pastas = [os.path.dirname(os.path.dirname(os.path.abspath(qgis.__file__)))]
    for p in sys.path:
        if p and os.path.isdir(p) and p not in pastas and not os.path.normcase(os.path.abspath(p)).startswith(do_usuario) \
                and os.path.basename(os.path.normpath(p)) != "plugins":
            pastas.append(os.path.abspath(p))
    amb["PYTHONPATH"] = os.pathsep.join(pastas)
    # outros programas, como o PostGIS, deixam no Windows um PROJ_LIB de outra versão
    proj = next((p for p in QgsProjUtils.searchPaths() if os.path.exists(os.path.join(p, "proj.db"))), None)
    if proj:
        amb["PROJ_DATA"] = amb["PROJ_LIB"] = proj
    if os.name != "nt":
        amb["QGIS_PREFIX_PATH"] = QgsApplication.prefixPath()
    return amb


RESOLUCOES = (300, 400, 500)
FASES = (("IMAGEAMENTO", "Imageamento"), ("PDI", "Processamento Digital de Imagens"), ("AQUISICAO", "Aquisição Vetorial"),
         ("REAMBULACAO", "Reambulação"), ("VALIDACAO", "Validação"), ("EDICAO", "Edição"))
ESCALAS = (None, 25, 50, 100)


class EditarCarta(QgsProcessingAlgorithm):
    ENTRADA, ZIP, NOME, DADOS, ESCALA, DPI, TIF, PDF, REDESENHAR, CARREGAR, SAIDA, RELATORIO = (
        "ENTRADA", "ZIP", "NOME", "DADOS", "ESCALA", "DPI", "TIF", "PDF", "REDESENHAR", "CARREGAR", "SAIDA", "RELATORIO")
    CORRECOES, APROVADA, EQUIDISTANCIA = "CORRECOES", "APROVADA", "EQUIDISTANCIA"

    def name(self):
        return "editar"

    def displayName(self):
        return "Editar carta topográfica (vetores para GeoTIFF e PDF)"

    def createInstance(self):
        return EditarCarta()

    def shortHelpString(self):
        return ("Recebe os vetores EDGV 3.0 de uma folha (1:25.000, 1:50.000 ou 1:100.000) e entrega a carta pronta em GeoTIFF e PDF, "
                "com simbologia, nomes, moldura e legenda da ET-RDG.\n\n"
                "Entrada: a pasta com os shapefiles da folha, o .zip do BDGEx ou a saída do Generalizador de Cartas DSG "
                "(pasta ou GeoPackage). Os dados de entrada nunca são alterados. "
                "A escala e o enquadramento (INOM) são calculados pelos vetores.\n\n"
                "Rodapé: escreva em cada fase da produção quem a executou e quando, como em 1º CGEO;03/2024. "
                "Para mais de um executante, separe com +. A fase vazia sai como 'Não informado'.\n\n"
                "Nome da carta: sem preencher, a carta leva o MI da folha.\n\n"
                "Informações técnicas: datas de criação e de edição, PEC planimétrico e altimétrico, especificação técnica e origem dos "
                "dados altimétricos. Os campos já vêm com o texto padrão; troque o que for diferente nesta folha. O editor não mede o PEC.\n\n"
                "Dados da folha (opcional): arquivo JSON com nome, fases de produção e informações técnicas. "
                "Há um modelo em exemplos/folha_modelo.json, na pasta do plugin.\n\n"
                "Ajuste à mão: a pasta de saída recebe um GeoPackage com os nomes já posicionados nos atributos oficiais "
                "de edição. Mova o que quiser no QGIS e rode de novo com a opção de redesenhar; o nome e o rodapé da carta são mantidos.\n\n"
                "Carta reprovada: um agente de IA pode corrigir só o que foi apontado e redesenhar a carta (veja o LEIA-ME). As correções ficam "
                "guardadas ao lado da carta e voltam se ela for editada de novo.\n\n"
                "Rascunho e versão final: toda carta sai com a marca RASCUNHO na margem direita. Depois de revisar e aprovar, rode de novo na "
                "mesma pasta com 'Só redesenhar' e 'Carta revisada e aprovada': a edição é a mesma e a marca sai. Quem corrigir a carta depois "
                "disso volta a receber um rascunho.\n\n"
                "Leva cerca de 1 a 2 minutos por folha e usa até 5 GB de memória. O resultado é um rascunho: revise antes de publicar.")

    def initAlgorithm(self, config=None):
        pasta = getattr(QgsProcessingParameterFile, "Behavior", QgsProcessingParameterFile).Folder
        self.addParameter(QgsProcessingParameterFile(self.ENTRADA, "Pasta com os vetores da folha (shapefiles ou um GeoPackage)",
                                                     behavior=pasta, optional=True))
        self.addParameter(QgsProcessingParameterFile(self.ZIP, "Ou um arquivo: .zip do BDGEx ou .gpkg do generalizador", optional=True,
                                                     fileFilter="Vetores da folha (*.zip *.gpkg)"))
        self.addParameter(QgsProcessingParameterString(self.NOME, "Nome da carta (vazio = MI da folha, como 1644-1)", optional=True))
        for chave, fase in FASES:
            q = QgsProcessingParameterString(chave, f"Fases da produção: {fase} (executante;MM/AAAA)", optional=True)
            q.setHelp("Exemplo: 1º CGEO;03/2024. Para mais de um executante, separe com +: 1º CGEO;03/2024 + DSG;05/2024. "
                      "Vazio sai como 'Não informado'.")
            self.addParameter(q)
        for chave, _, campo, titulo, _ in padroes.INFO:
            data = chave in padroes.FORMATO_DATA
            self.addParameter(QgsProcessingParameterString(campo, f"Informações técnicas: {titulo}",
                                                           defaultValue=None if data else padroes.padrao(chave), optional=True))
        self.addParameter(QgsProcessingParameterNumber(self.EQUIDISTANCIA, "Informações técnicas: equidistância das curvas, em metros "
                                                       "(vazio = a da escala, conferida com os vetores)", optional=True, minValue=1))
        self.addParameter(QgsProcessingParameterFile(self.DADOS, "Dados da folha em JSON (opcional; os campos acima valem mais)", extension="json", optional=True))
        self.addParameter(QgsProcessingParameterEnum(self.ESCALA, "Escala da carta", [
            "Automática (pelos vetores)" if e is None else f"1:{e}.000" for e in ESCALAS], defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(self.DPI, "Resolução de saída", [f"{d} dpi" for d in RESOLUCOES],
                                                     defaultValue=RESOLUCOES.index(400)))
        self.addParameter(QgsProcessingParameterBoolean(self.TIF, "Gerar GeoTIFF", defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(self.PDF, "Gerar PDF", defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(self.REDESENHAR, "Só redesenhar o GeoPackage já editado da pasta de saída",
                                                        defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(self.CORRECOES, "Reaplicar as correções guardadas desta carta, se houver", defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(self.APROVADA, "Carta revisada e aprovada: gerar a versão final, sem a marca de rascunho "
                                                        "(só junto com a opção de redesenhar)", defaultValue=False))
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
            raise QgsProcessingException("Informe a pasta dos vetores, o .zip ou o .gpkg da folha.")
        if not sim(self.TIF) and not sim(self.PDF):
            raise QgsProcessingException("Escolha ao menos um formato: GeoTIFF ou PDF.")
        if sim(self.APROVADA) and not sim(self.REDESENHAR):
            raise QgsProcessingException("A versão final, sem a marca de rascunho, só sai de uma carta já editada e revisada. Marque também "
                                         "'Só redesenhar' ou desmarque 'Carta revisada e aprovada'.")
        saida = txt(self.SAIDA)
        cmd = [python_do_qgis(), "-u", "-X", "utf8", "-W", "ignore", os.path.join(os.path.dirname(__file__), "editar_carta.py"), entrada, saida]
        for opcao, valor in (("--nome", txt(self.NOME)), ("--dados", txt(self.DADOS))):
            if valor:
                cmd += [opcao, valor]
        for chave, fase in FASES:
            if txt(chave).strip():
                cmd += ["--fase", f"{fase}={txt(chave).strip()}"]
        for chave, opcao, campo, _, _ in padroes.INFO:
            valor = txt(campo).strip()
            # o texto padrão da tela não é passado, para não valer mais que o JSON da folha
            if valor and (chave in padroes.FORMATO_DATA or valor != padroes.padrao(chave)):
                cmd += [f"{opcao}={valor}"]
        escala = ESCALAS[self.parameterAsEnum(parameters, self.ESCALA, context)]
        cmd += ["--escala", str(escala)] if escala else []
        cmd += ["--dpi", str(RESOLUCOES[self.parameterAsEnum(parameters, self.DPI, context)])]
        cmd += [] if sim(self.PDF) else ["--so-tif"]
        cmd += [] if sim(self.TIF) else ["--so-pdf"]
        cmd += ["--redesenhar"] if sim(self.REDESENHAR) else []
        cmd += ["--aprovada"] if sim(self.APROVADA) else []
        if parameters.get(self.EQUIDISTANCIA) not in (None, ""):
            cmd += ["--equidistancia", str(self.parameterAsInt(parameters, self.EQUIDISTANCIA, context))]
        cmd += [] if sim(self.CORRECOES) else ["--sem-correcoes"]
        extra = {"creationflags": 0x08000000} if os.name == "nt" else {}  # sem janela preta no Windows
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", env=ambiente_do_qgis(), **extra)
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
            elif linha.startswith("RELATORIO: "):
                relatorio = linha[11:]
            elif linha.startswith("AVISO") or "FALHA" in linha:
                feedback.reportError(linha)
            elif linha.startswith("  "):
                feedback.pushInfo(linha)
        if proc.wait() != 0 or not arquivos:
            raise QgsProcessingException("O editor parou antes de terminar:\n" + "\n".join(ultimas))
        self._abrir = [a for a in arquivos if a.endswith(".tif")] if sim(self.CARREGAR) else []
        return {self.SAIDA: saida, self.RELATORIO: relatorio}

    def postProcessAlgorithm(self, context, feedback):
        for a in getattr(self, "_abrir", []):
            lyr = QgsRasterLayer(a, os.path.splitext(os.path.basename(a))[0])
            if lyr.isValid():
                (context.project() or QgsProject.instance()).addMapLayer(lyr)
        return {}
