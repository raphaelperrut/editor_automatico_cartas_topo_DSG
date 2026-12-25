# -*- coding: utf-8 -*-
"""Deixa o código de terceiros, escrito para PyQt5, rodar no QGIS 4 (Qt 6) sem ser alterado.

Faz três coisas: atende `import PyQt5` com o Qt que acompanha o QGIS; devolve às classes do Qt os
valores de enumeração na forma curta (Qt.AlignLeft em vez de Qt.AlignmentFlag.AlignLeft); e repõe
nomes que mudaram de módulo ou deixaram de existir.
"""
import builtins
import enum
import importlib

MODULOS = ("QtCore", "QtGui", "QtWidgets", "QtXml", "QtNetwork", "QtPrintSupport", "QtSvg")


def _forma_curta(classe):
    """Copia para a classe os membros das enumerações declaradas dentro dela."""
    for nome in list(vars(classe)):
        interno = vars(classe).get(nome)
        if isinstance(interno, type) and issubclass(interno, enum.Enum):
            for membro, valor in interno.__members__.items():
                if not hasattr(classe, membro):
                    try:
                        setattr(classe, membro, valor)
                    except (AttributeError, TypeError):
                        pass


def _redirecionar_pyqt5():
    """O QGIS 4 recusa `import PyQt5` dentro de qgis.utils; aqui o pedido vira qgis.PyQt antes de chegar lá."""
    import qgis.utils  # noqa: F401  (instala a recusa; o desvio precisa vir depois)

    anterior = builtins.__import__

    def importar(name, globals=None, locals=None, fromlist=(), level=0):
        if level == 0 and fromlist and (name == "PyQt5" or name.startswith("PyQt5.")):
            name = "qgis.PyQt" + name[5:]
        return anterior(name, globals, locals, fromlist, level)

    builtins.__import__ = importar


def preparar():
    from qgis.PyQt.QtCore import QT_VERSION

    if QT_VERSION < 0x060000:
        return False
    pacote = importlib.import_module("qgis.PyQt")
    carregados = {}
    for nome in MODULOS:
        try:
            carregados[nome] = importlib.import_module("qgis.PyQt." + nome)
        except ImportError:
            continue  # módulo opcional, ausente em algumas instalações
    for mod in carregados.values():
        for classe in list(vars(mod).values()):
            if isinstance(classe, type):
                _forma_curta(classe)
    gui, widgets = carregados["QtGui"], carregados["QtWidgets"]
    for nome in ("QAction", "QActionGroup", "QShortcut"):  # foram do QtWidgets para o QtGui
        if not hasattr(widgets, nome):
            setattr(widgets, nome, getattr(gui, nome))
    for nome, mod in carregados.items():
        if not hasattr(pacote, nome):
            setattr(pacote, nome, mod)
    _redirecionar_pyqt5()
    return True
