# -*- coding: utf-8 -*-
"""Leitura da entrada, seja pasta de shapefiles ou GeoPackage, sempre como camadas com o nome da classe."""
import glob
import os


def camadas(fonte):
    """Gera (classe, camada, fonte de dados). A fonte de dados vem junto para continuar viva durante a leitura."""
    from osgeo import ogr

    if os.path.isdir(fonte):
        for shp in sorted(glob.glob(os.path.join(glob.escape(fonte), "*.[sS][hH][pP]"))):
            ds = ogr.Open(shp)
            if ds is not None:
                yield os.path.splitext(os.path.basename(shp))[0], ds.GetLayer(0), ds
    else:
        ds = ogr.Open(fonte)
        if ds is None:
            raise SystemExit(f"ERRO: não consegui abrir {fonte}")
        for i in range(ds.GetLayerCount()):
            yield ds.GetLayer(i).GetName(), ds.GetLayer(i), ds
