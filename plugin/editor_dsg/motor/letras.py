# -*- coding: utf-8 -*-
"""Confere se o QGIS desenha cada nome com a letra que o motor usou para medir o espaço dele.

No Windows, o QGIS pode não achar "Noto Sans / Condensed Light" e usar a Light comum, 24% mais larga, sem avisar: o nome
passa do lugar reservado e encosta no vizinho. Aqui a largura desenhada é comparada com a do arquivo da fonte. Se não
bater, tenta-se a mesma fonte pelos outros nomes que ela pode ter no sistema; em último caso, a letra é estreitada.
"""
import os

import ambiente

AMOSTRA = "Faz Santa Paz, Chac Orla Dourada, SETOR IPANEMA"
TOLERANCIA = 0.02


def _do_arquivo(estilo):
    from PIL import ImageFont

    arq = os.path.join(ambiente.pasta_fontes, f"NotoSans-{estilo.replace(' ', '')}.ttf")
    return ImageFont.truetype(arq, 200).getlength(AMOSTRA) / 200 if os.path.exists(arq) else None


def largura(familia, estilo):
    """Largura da amostra, em corpos, como o QGIS a desenha nessa fonte, sem caixa alta nem espaçamento do rótulo."""
    from qgis.core import QgsRenderContext, QgsTextFormat, QgsTextRenderer, QgsUnitTypes

    f = _trocar(QgsTextFormat(), familia, estilo)
    f.setSize(200)
    f.setSizeUnit(QgsUnitTypes.RenderPixels)
    return QgsTextRenderer.textWidth(QgsRenderContext(), f, [AMOSTRA]) / 200


def _candidatas(familia, estilo):
    """(família, estilo) com que a mesma fonte pode estar registrada."""
    de_arquivo = ambiente.familias.get(f"NotoSans-{estilo.replace(' ', '')}.ttf", [])
    peso = " ".join(p for p in estilo.split() if p != "Condensed") or "Regular"
    for fam in [familia, *de_arquivo, f"{familia} {estilo}", f"{familia} Condensed", f"{familia} Cond", f"{familia} Condensed Light"]:
        for est in (estilo, peso, "Regular", ""):
            yield fam, est


def _trocar(formato, familia, estilo):
    from qgis.core import QgsTextFormat

    f = QgsTextFormat(formato)
    letra = f.font()
    letra.setFamily(familia)
    letra.setStyleName(estilo)
    f.setFont(letra)
    f.setNamedStyle(estilo)
    return f


def acertar(camadas):
    """Corrige os rótulos das camadas. Devolve {estilo: o que foi feito}."""
    feito, conhecidos = {}, {}
    for c in camadas:
        if c.labeling() is None:
            continue
        novo, mudou = c.labeling().clone(), False
        for p in novo.subProviders():
            s = novo.settings(p)
            formato = s.format()
            familia, estilo = formato.font().family(), formato.namedStyle()
            chave = (familia, estilo)
            if chave not in conhecidos:
                conhecidos[chave] = _resolver(familia, estilo)
                if conhecidos[chave]:
                    feito[estilo] = conhecidos[chave]
            if not conhecidos[chave]:
                continue
            fam, est, estica = conhecidos[chave]
            formato = _trocar(formato, fam, est)
            if estica != 100:
                formato.setStretchFactor(estica)
            s.setFormat(formato)
            novo.setSettings(s, p)
            mudou = True
        if mudou:
            c.setLabeling(novo)
    return feito


def _resolver(familia, pedido):
    """None quando a letra já está certa; senão (família, estilo, estreitamento em %)."""
    estilo = pedido
    if familia in ("Noto Sans Cond", "Noto Sans Condensed"):  # um dos estilos oficiais escreve assim a Noto Sans Condensed
        estilo = f"Condensed {estilo}".replace(" Regular", "")
    certa = _do_arquivo(estilo)
    if certa is None or not familia.startswith("Noto Sans"):
        return None
    atual = largura(familia, pedido)
    if abs(atual / certa - 1) <= TOLERANCIA:
        return None
    for fam, est in _candidatas("Noto Sans", estilo):
        if abs(largura(fam, est) / certa - 1) <= TOLERANCIA:
            return fam, est, 100
    return familia, pedido, round(100 * certa / atual)
