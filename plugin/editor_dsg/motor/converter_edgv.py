# -*- coding: utf-8 -*-
"""Etapa 1: vetores EDGV 3.0 (shapefiles do BDGEx ou GeoPackage do generalizador) -> GeoPackage EDGV Topo 1.4, em UTM.

Usa os mapeamentos oficiais do repositório dsgoficial/modelagens, na ordem
shapefile 3.0 -> 3.0 -> Topo 1.4. Não precisa de PostgreSQL.
"""
import importlib.util
import json
import os
import re
import uuid

from osgeo import ogr, osr

import obras_ponto
from fontes import camadas as ler_camadas

ogr.UseExceptions()

GEOM = {"POINT": ogr.wkbMultiPoint, "LINESTRING": ogr.wkbMultiLineString, "POLYGON": ogr.wkbMultiPolygon}
SUFIXO = {"p": "POINT", "l": "LINESTRING", "a": "POLYGON"}


def _conversor(terceiros):
    caminho = os.path.join(terceiros, "modelagens", "conversao_modelagens", "conversor", "converter.py")
    spec = importlib.util.spec_from_file_location("conversor_edgv", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.FeatureConverter


# Valores por extenso que o mapeamento oficial não reconhece: (classe de destino, atributo) -> coluna e tradução
EXTENSO = {
    ("cobter_massa_dagua_a", "tipo"): ("TIPOMASSA", {"Rio": 1, "Lago ou lagoa": 7, "Represa/açude": 11, "Canal": 2,
                                                     "Meandro abandonado": 6, "Laguna": 9, "Oceano": 3, "Baía": 4, "Enseada": 5}),
    ("cobter_massa_dagua_a", "regime"): ("REGIME", {"Permanente": 1, "Temporário": 3, "Seco": 5, "Desconhecido": 1}),
    ("elemnat_trecho_drenagem_l", "regime"): ("REGIME", {"Permanente": 1, "Temporário": 3, "Seco": 5, "Desconhecido": 1}),
    ("llp_localidade_p", "tipo"): ("TIPOLOCALI", {"Capital": 2}),
}


def tipo_de_saude(nome):
    """O 3.0 em shapefile perde o ramo da edificação de saúde; sem ele a cruz não é desenhada."""
    n = (nome or "").lower()
    if "hospital" in n or "maternidade" in n:
        return 2025
    if re.search(r"pronto|urg[eê]ncia|emerg[eê]ncia", n):
        return 2027
    if re.search(r"laborat|hemocentro|verifica[cç][aã]o de [oó]bito", n):
        return 2029
    return 2030 if re.search(r"distrito sanit|vigil[aâ]ncia|central de|regula[cç][aã]o", n) else 2028


def ler_ddl(terceiros):
    """Lê tabelas e colunas da Topo 1.4 a partir do SQL oficial."""
    sql = open(
        os.path.join(terceiros, "modelagens", "edgv_300_topo", "1_4", "edgv_300_topo_14.sql"), encoding="utf-8"
    ).read()
    padroes = dict(
        ((t, c), v)
        for t, c, v in re.findall(r"ALTER TABLE edgv\.(\w+)\s+ALTER COLUMN (\w+) SET DEFAULT ([^;]+);", sql)
    )
    tabelas = {}
    for nome, corpo in re.findall(r"CREATE TABLE edgv\.(\w+)\((.*?)\n\);", sql, re.S):
        cols = []
        for linha in corpo.splitlines():
            m = re.match(r"\s*(\w+) (varchar|smallint|integer|real|boolean|date|timestamp|uuid|text)", linha)
            if m and m.group(1) not in ("id", "CONSTRAINT"):
                padrao = padroes.get((nome, m.group(1)))
                cols.append((m.group(1), m.group(2), padrao, "NOT NULL" in linha))
        tabelas[nome] = cols
    return tabelas


def converter(entrada, saida_gpkg, epsg, terceiros, escala=25):
    FC = _conversor(terceiros)
    base = os.path.join(terceiros, "modelagens", "conversao_modelagens", "arquivos_mapeamento")
    etapas = [
        FC(json.load(open(os.path.join(base, "conversao_pg-edgv-300_shp-edgv-300.json"), encoding="utf-8")), "B=>A"),
        FC(json.load(open(os.path.join(base, "conversao_pg-edgv-300_pg-edgv-300topo14.json"), encoding="utf-8")), "A=>B"),
    ]
    tabelas = ler_ddl(terceiros)
    if os.path.exists(saida_gpkg):
        os.remove(saida_gpkg)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(saida_gpkg)
    srs_o, srs_d = osr.SpatialReference(), osr.SpatialReference()
    srs_o.ImportFromEPSG(4674), srs_d.ImportFromEPSG(int(epsg))
    srs_o.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    srs_d.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(srs_o, srs_d)
    tipos = {"varchar": ogr.OFTString, "text": ogr.OFTString, "uuid": ogr.OFTString, "smallint": ogr.OFTInteger,
             "integer": ogr.OFTInteger, "real": ogr.OFTReal, "boolean": ogr.OFTInteger, "date": ogr.OFTString,
             "timestamp": ogr.OFTString}
    camadas = {}
    ds.StartTransaction()
    for nome, cols in tabelas.items():
        lyr = ds.CreateLayer(nome, srs_d, GEOM[SUFIXO.get(nome[-1], "POINT")], ["GEOMETRY_NAME=geom", "FID=fid"])
        lyr.CreateField(ogr.FieldDefn("id", ogr.OFTString))
        for c, t, _, _ in cols:
            lyr.CreateField(ogr.FieldDefn(c, tipos[t]))
        camadas[nome] = (lyr, cols)
    rel = {"lidas": 0, "gravadas": 0, "sem_classe": {}, "por_classe": {}}
    pendentes = []  # obras em ponto: esperam as vias, que podem vir depois na entrada
    for classe, lo, _ in ler_camadas(entrada):
        if classe.lower() == "aux_moldura_a":  # enquadramento gravado pelo generalizador
            continue
        campos = [lo.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lo.GetLayerDefn().GetFieldCount())]
        for f in lo:
            rel["lidas"] += 1
            g = f.GetGeometryRef()
            if g is None or g.IsEmpty():
                rel["sem_classe"][classe + " (sem geometria)"] = rel["sem_classe"].get(classe + " (sem geometria)", 0) + 1
                continue
            tg = {1: "POINT", 4: "POINT", 2: "LINESTRING", 5: "LINESTRING", 3: "POLYGON", 6: "POLYGON"}[
                ogr.GT_Flatten(g.GetGeometryType())]
            d = {c: f.GetField(c) for c in campos}
            bruto = {c.upper(): v for c, v in d.items()}
            em_ponto = obras_ponto.PONTOS.get(classe)
            d["feature_type"] = classe[:-2] + "_L" if em_ponto else classe
            for k, etapa in enumerate(etapas):
                fd = etapa.build_feature_dict({a: b for a, b in d.items() if a != "$GEOM_TYPE"}, "LINESTRING" if em_ponto else tg)
                d = etapa.convert_feature(fd)
                if d.get("CLASS_NOT_FOUND"):
                    break
                for lixo in ("feature_type_original", "feature_type_sem_schema", "feature_type_sem_afixo", "AGGREGATE_GEOM"):
                    d.pop(lixo, None)
            nome = em_ponto or d["feature_type"].split(".")[-1]
            obra = nome in obras_ponto.LINHAS
            nome = obras_ponto.LINHAS.get(nome, nome)
            if d.get("CLASS_NOT_FOUND") or nome not in camadas:
                rel["sem_classe"][f"{classe} -> {nome}"] = rel["sem_classe"].get(f"{classe} -> {nome}", 0) + 1
                continue
            lyr, cols = camadas[nome]
            if classe.startswith("EDF_Edif_Saude") and str(d.get("tipo") or 0) in ("0", "9999"):
                d["tipo"] = tipo_de_saude(bruto.get("NOME"))
            nf = ogr.Feature(lyr.GetLayerDefn())
            nf["id"] = str(uuid.uuid4())
            for c, t, padrao, _ in cols:
                v = d.get(c)
                if (nome, c) in EXTENSO and str(v) not in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"):
                    coluna, trad = EXTENSO[(nome, c)]
                    v = trad.get(bruto.get(coluna)) or trad.get(v) or v
                if (v is None or v == "") and padrao is not None:
                    v = padrao.strip("'")
                if v is None or v == "":
                    continue
                if t in ("smallint", "integer", "real"):
                    try:
                        v = float(str(v).replace(",", "."))
                        v = v if t == "real" else int(round(v))
                    except ValueError:
                        rel.setdefault("valor_nao_numerico", {}).setdefault(f"{nome}.{c}", {})
                        dic = rel["valor_nao_numerico"][f"{nome}.{c}"]
                        dic[str(v)] = dic.get(str(v), 0) + 1
                        v = 9999
                nf[c] = v
            g = g.Clone()
            g.FlattenTo2D()
            g.Transform(tr)
            if obra:
                c = g.Centroid()
                pendentes.append((classe, nome, nf, c.GetX(), c.GetY()))
                continue
            nf.SetGeometry(ogr.ForceTo(g, GEOM[tg]))
            lyr.CreateFeature(nf)
            rel["gravadas"] += 1
            rel["por_classe"].setdefault(f"{classe} -> {nome}", 0)
            rel["por_classe"][f"{classe} -> {nome}"] += 1
    rel["obras_em_ponto"] = obras_ponto.linhas(pendentes, camadas, escala)
    for classe, n in rel["obras_em_ponto"].get("desenhadas", {}).items():
        rel["gravadas"] += n
        rel["por_classe"][f"{classe} -> linha curta"] = n
    pendentes = camadas = None
    ds.CommitTransaction()
    ds = None
    return rel


if __name__ == "__main__":
    import sys

    r = converter(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])
    print(json.dumps(r, ensure_ascii=False, indent=1))
