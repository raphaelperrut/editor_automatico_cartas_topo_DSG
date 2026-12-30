# -*- coding: utf-8 -*-
"""Equidistância: a que está nos vetores, a que a carta desenha e a que sai na margem têm de ser coerentes.

O estilo oficial desenha só as curvas múltiplas da equidistância da carta, e mestra é a múltipla de cinco vezes ela.
Só usa GDAL.
"""
from collections import Counter

from osgeo import ogr

PADRAO = {25: 10, 50: 20, 100: 40, 250: 100}
MESTRA, NORMAL, AUXILIAR = 1, 2, 3


def cotas(gpkg):
    """Cotas distintas das curvas, sem as auxiliares."""
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("elemnat_curva_nivel_l")
    return sorted({float(f["cota"]) for f in lyr if f["cota"] is not None and f["indice"] != AUXILIAR})


def nos_vetores(valores):
    """Intervalo mais comum entre cotas seguidas; None se não der para saber."""
    if len(valores) < 3:
        return None
    vaos = Counter(round(b - a, 3) for a, b in zip(valores, valores[1:]))
    v = min(vaos, key=lambda k: (-vaos[k], k))
    return int(v) if v >= 1 and v == int(v) else None


def definir(valores, escala, pedida=None):
    """(equidistância da carta, [avisos]). ValueError se a pedida não puder ser desenhada com as curvas que existem."""
    padrao, achada, avisos = PADRAO[escala], nos_vetores(valores), []
    if pedida is not None:
        pedida = int(pedida)
        if pedida <= 0:
            raise ValueError("a equidistância tem de ser maior que zero")
        if achada and pedida % achada:
            raise ValueError(f"foi pedida a equidistância de {pedida} m, mas as curvas dos vetores são de {achada} em {achada} m")
    if achada is None:
        if valores:
            avisos.append(f"não deu para conferir a equidistância pelas curvas; a carta sai com {pedida or padrao} m. Confira a margem")
        return pedida or padrao, avisos
    # curvas mais finas que o padrão da escala: a carta usa o padrão. Mais espaçadas, ou de outro passo: vale o que existe
    eq = pedida or (padrao if padrao % achada == 0 else achada)
    if eq != padrao:
        avisos.append(f"equidistância de {eq} m, diferente da padrão da escala ({padrao} m)")
    fora = [c for c in valores if c % eq]
    if fora:
        avisos.append(f"{len(fora)} das {len(valores)} cotas não são desenhadas: as curvas dos vetores são de {achada} m e a carta sai com "
                      f"{eq} m. Para mudar, use o campo da equidistância (ou --equidistancia, ou equidistancia_personalizada no JSON)")
    return eq, avisos


def acertar_mestras(gpkg, eq):
    """Mestra é a cota múltipla de 5 x a equidistância da carta. Sem isso, curva que não é desenhada pode receber cota."""
    ds = ogr.Open(gpkg, 1)
    lyr = ds.GetLayerByName("elemnat_curva_nivel_l")
    mud = {}
    for f in lyr:
        if f["cota"] is not None and f["indice"] != AUXILIAR:
            novo = NORMAL if f["cota"] % (5 * eq) else MESTRA
            if f["indice"] != novo:
                mud[f.GetFID()] = novo
    ds.StartTransaction()
    for fid, v in mud.items():
        f = lyr.GetFeature(fid)
        f["indice"] = v
        lyr.SetFeature(f)
    ds.CommitTransaction()
    return len(mud)
