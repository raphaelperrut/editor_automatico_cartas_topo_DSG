"""Gera em dist/ o zip do plugin do QGIS e o zip do agente (instruções e motor juntos).

Uso: python empacotar.py
Só depende da biblioteca padrão do Python.
"""
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PLUGIN = RAIZ / "plugin" / "editor_dsg"
AGENTE = RAIZ / "agente" / "editor-cartas-dsg"
DIST = RAIZ / "dist"


def adiciona(z, pasta, destino):
    for arq in sorted(pasta.rglob("*")):
        if arq.is_file() and "__pycache__" not in arq.parts:
            z.write(arq, f"{destino}/{arq.relative_to(pasta).as_posix()}")


def main():
    DIST.mkdir(exist_ok=True)
    pacotes = {
        "editor_dsg.zip": [(PLUGIN, "editor_dsg")],
        "agente_editor-cartas-dsg.zip": [(AGENTE, "editor-cartas-dsg"),
                                         (PLUGIN, "editor-cartas-dsg/editor_dsg")],
    }
    for nome, pastas in pacotes.items():
        with zipfile.ZipFile(DIST / nome, "w", zipfile.ZIP_DEFLATED) as z:
            for pasta, destino in pastas:
                adiciona(z, pasta, destino)
        print(DIST / nome)


if __name__ == "__main__":
    main()
