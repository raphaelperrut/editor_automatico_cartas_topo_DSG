# -*- coding: utf-8 -*-
"""Editor automático de cartas topográficas: vetores EDGV 3.0 -> GeoTIFF e PDF.

Uso:
  python3 editar_carta.py ENTRADA SAIDA [--dados folha.json] [--inom SC-22-Z-B-III-1-NE] [--nome "Nome da carta"]
                          [--municipio Palmas] [--uf Tocantins] [--so-pdf | --so-tif] [--dpi 300|400|500]

ENTRADA  pasta com os shapefiles de UMA folha, ou o .zip do BDGEx
SAIDA    pasta onde ficam <INOM>.tif, <INOM>.pdf, <INOM>.gpkg (vetores já editados) e <INOM>_relatorio.md

O GeoPackage traz os nomes e símbolos nos atributos oficiais de edição. Depois de mexer nele no QGIS,
rode de novo com --redesenhar para gerar a carta sem refazer a edição.
"""
import argparse
import glob
import json
import os
import re
import sys
import tempfile
import time
import warnings
import zipfile

warnings.simplefilter("ignore")
AQUI = os.path.dirname(os.path.abspath(__file__))
TERCEIROS = os.path.join(AQUI, "terceiros")
sys.path.insert(0, os.path.join(AQUI, "motor"))

UFS = dict(AC="Acre", AL="Alagoas", AM="Amazonas", AP="Amapá", BA="Bahia", CE="Ceará", DF="Distrito Federal", ES="Espírito Santo",
           GO="Goiás", MA="Maranhão", MG="Minas Gerais", MS="Mato Grosso do Sul", MT="Mato Grosso", PA="Pará", PB="Paraíba",
           PE="Pernambuco", PI="Piauí", PR="Paraná", RJ="Rio de Janeiro", RN="Rio Grande do Norte", RO="Rondônia", RR="Roraima",
           RS="Rio Grande do Sul", SC="Santa Catarina", SE="Sergipe", SP="São Paulo", TO="Tocantins")

# sem o JSON da folha, a margem diz que o dado não foi informado, em vez de declarar uma precisão que ninguém mediu
PADRAO = {
    "edicao_produto": "1-DSG", "licenca_produto": "CC-BY-SA 4.0",
    "fases": [{"nome": "Edição", "executantes": [{"nome": "Não informado", "ano": time.strftime("%m/%Y")}]}],
    "info_tecnica": {"data_criacao": time.strftime("%m/%Y"), "datum_vertical": "Não informado",
                     "pec_planimetrico": "Não informado", "pec_altimetrico": "Não informado", "origem_dados_altimetricos": "Não informado",
                     "dados_terceiros": []},
}


def inom_do_ponto(lon, lat):
    """INOM da folha 1:25.000 que contém o ponto."""
    zona = int((lon + 180) // 6) + 1
    hem = "N" if lat >= 0 else "S"
    faixa = int(abs(lat) // 4)
    x = (lon + 180) % 6
    y = lat % 4  # a partir do sul da folha ao milionésimo
    partes = [hem + "ABCDEFGHIJKLMNOPQRSTUV"[faixa], str(zona)]
    larg, alt = 6.0, 4.0
    for nomes, cols, lins in ((("V", "X", "Y", "Z"), 2, 2), (("A", "B", "C", "D"), 2, 2),
                              (("I", "II", "III", "IV", "V", "VI"), 3, 2), (("1", "2", "3", "4"), 2, 2),
                              (("NO", "NE", "SO", "SE"), 2, 2)):
        larg, alt = larg / cols, alt / lins
        c, r = min(int(x // larg), cols - 1), min(int(y // alt), lins - 1)
        partes.append(nomes[(lins - 1 - r) * cols + c])
        x, y = x - c * larg, y - r * alt
    return "-".join(partes)


def achar_pasta(entrada, temp):
    """Pasta que contém os .shp, descompactando o zip se for o caso."""
    if entrada.lower().endswith(".zip"):
        with zipfile.ZipFile(entrada) as z:
            z.extractall(temp)
        entrada = temp
    pastas = sorted({os.path.dirname(p) for p in glob.glob(os.path.join(glob.escape(entrada), "**", "*.[sS][hH][pP]"), recursive=True)})
    if not pastas:
        raise SystemExit(f"ERRO: nenhum shapefile em {entrada}")
    if len(pastas) > 1:
        raise SystemExit("ERRO: a entrada tem mais de uma folha; indique uma por vez: " + "; ".join(pastas))
    return pastas[0]


def centro(pasta):
    """Centro das curvas de nível ou, na falta delas, de todas as camadas, em SIRGAS 2000."""
    from osgeo import ogr, osr

    arqs = glob.glob(os.path.join(glob.escape(pasta), "*.[sS][hH][pP]"))
    arqs = [a for a in arqs if "Curva_Nivel" in a] or [a for a in arqs if "Unidade_Federacao" not in a and "Municipio" not in a]
    xs, ys, geo = [], [], osr.SpatialReference()
    geo.ImportFromEPSG(4674)
    geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    for a in arqs:
        ds = ogr.Open(a)
        lyr = ds.GetLayer() if ds else None
        if lyr is None or not lyr.GetFeatureCount():
            continue
        x0, x1, y0, y1 = lyr.GetExtent()
        src = lyr.GetSpatialRef()
        p = ogr.CreateGeometryFromWkt(f"POINT ({(x0 + x1) / 2} {(y0 + y1) / 2})")
        if src is not None and not src.IsGeographic():
            src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            p.Transform(osr.CoordinateTransformation(src, geo))
        xs.append(p.GetX())
        ys.append(p.GetY())
    if not xs:
        raise SystemExit("ERRO: os shapefiles estão vazios")
    return sorted(xs)[len(xs) // 2], sorted(ys)[len(ys) // 2]


def municipio_do_ponto(lon, lat):
    from osgeo import ogr

    base = os.path.join(TERCEIROS, "ferramentas_edicao", "modules", "mapBuilder", "resources", "limits")
    for arq in sorted(glob.glob(os.path.join(base, "*", "Municipios_*.shp")), reverse=True):
        ds = ogr.Open(arq)
        lyr = ds.GetLayer()
        p = ogr.CreateGeometryFromWkt(f"POINT ({lon} {lat})")
        lyr.SetSpatialFilter(p)
        for f in lyr:
            if f.GetGeometryRef().Contains(p):
                return f["NOME"], UFS.get(f["SIGLA_UF"])
    return None, None


def conferir_ambiente():
    falta = []
    for m, dica in (("qgis.core", "rode com o Python do QGIS"), ("numpy", ""), ("scipy", ""), ("PIL", "pacote Pillow")):
        try:
            __import__(m)
        except ImportError as e:
            falta.append(f"{m} ({dica or e})")
    if falta:
        raise SystemExit("ERRO: faltam no Python do QGIS: " + ", ".join(falta))


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Editor automático de cartas topográficas (EDGV 3.0 para GeoTIFF e PDF)")
    p.add_argument("entrada")
    p.add_argument("saida")
    p.add_argument("--dados", help="JSON com nome, fases de produção e informações técnicas (veja exemplos/folha_modelo.json)")
    p.add_argument("--inom")
    p.add_argument("--nome")
    p.add_argument("--municipio")
    p.add_argument("--uf")
    p.add_argument("--dpi", type=int, choices=(300, 400, 500), default=400, help="resolução de saída (padrão: 400)")
    p.add_argument("--so-pdf", action="store_true")
    p.add_argument("--so-tif", action="store_true")
    p.add_argument("--redesenhar", action="store_true", help="usa o GeoPackage já editado que está na pasta de saída")
    a = p.parse_args()
    if a.so_pdf and a.so_tif:
        p.error("use só um entre --so-pdf e --so-tif")
    conferir_ambiente()
    inicio = time.time()

    def etapa(pct, txt):
        print(f"[{pct:3d}%] {txt}", flush=True)

    dados = json.loads(json.dumps(PADRAO))
    if a.dados:
        dados.update(json.load(open(a.dados, encoding="utf-8")))
    temp = tempfile.mkdtemp(prefix="editor_dsg_")
    os.makedirs(a.saida, exist_ok=True)
    etapa(2, "lendo a entrada")
    pasta = achar_pasta(os.path.abspath(a.entrada), os.path.join(temp, "zip"))
    lon, lat = centro(pasta)
    calculado = inom_do_ponto(lon, lat)
    inom = a.inom or dados.get("inom") or calculado
    if inom != calculado and inom.count("-") == 6:
        print(f"AVISO: os vetores estão na folha {calculado}, mas foi pedida a {inom}", flush=True)
    dados["inom"] = inom
    dados["nome"] = a.nome or dados.get("nome") or inom
    mun, uf = a.municipio or dados.get("municipio"), a.uf or dados.get("uf")
    if not mun:
        mun, uf_achada = municipio_do_ponto(lon, lat)
        uf = uf or uf_achada
    base = os.path.join(os.path.abspath(a.saida), inom)
    gpkg = base + ".gpkg"

    import ambiente

    ambiente.iniciar(TERCEIROS)
    import converter_edgv
    import montar
    import preparar
    import rotular
    from ferramentas_edicao.controllers.mapBuilderControllerUtils import MapBuildControllerUtils
    from ferramentas_edicao.modules.mapBuilder.factories.gridFactory.gridFactory import GridFactory

    epsg = int(MapBuildControllerUtils().getEpsg(inom[0], int(inom[3:5])))
    escala = int(GridFactory().getScale(inom))
    if escala != 25:
        print(f"AVISO: escala 1:{escala}.000 é experimental; as regras foram aprendidas só em 1:25.000", flush=True)
    conv, passos, nomes = {}, [], {}
    if a.redesenhar:
        if not os.path.exists(gpkg):
            raise SystemExit(f"ERRO: não há {gpkg} para redesenhar")
    else:
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(gpkg + ext):
                os.remove(gpkg + ext)
        etapa(5, f"{inom} ({dados['nome']}): convertendo EDGV 3.0 para EDGV Topo 1.4")
        conv = converter_edgv.converter(pasta, gpkg, epsg, TERCEIROS)
        if not conv.get("gravadas"):
            raise SystemExit("ERRO: nenhuma feição EDGV 3.0 reconhecida; confira se a pasta é a dos vetores da folha")
        etapa(10, "aplicando os algoritmos oficiais de edição")
        _, passos = preparar.executar(gpkg, inom, epsg, escala, lambda t: print(t, flush=True))
    etapa(35, "montando a folha")
    comp = montar.montar(gpkg, dados, TERCEIROS, temp)
    if not a.redesenhar:
        etapa(50, "escolhendo e posicionando os nomes")
        banco = preparar.Banco(gpkg)
        nomes = rotular.rotular(comp, banco, preparar.moldura_da_folha(inom, epsg)[3], temp, mun, uf, escala,
                                lambda t: print(t, flush=True))
    etapa(70, "desenhando a carta")
    saidas = montar.exportar(comp, base, a.dpi, pdf=not a.so_tif, tif=not a.so_pdf)
    fechar(gpkg)
    if nomes:
        with open(base + "_nomes.json", "w", encoding="utf-8") as arq:
            json.dump(nomes, arq, ensure_ascii=False, indent=1, default=float)
    relatorio(base, dados, conv, passos, nomes, saidas, a.dpi, time.time() - inicio)
    falhas = [s["passo"] for s in passos if not s["ok"]]
    etapa(100, f"pronto em {time.time() - inicio:.0f} s" + (f"; passos com falha: {', '.join(falhas)}" if falhas else ""))
    for v in saidas.values():
        print("SAIDA:", v, flush=True)
    import shutil

    shutil.rmtree(temp, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)  # o encerramento do QGIS sem interface pode travar depois de tudo gravado


def fechar(gpkg):
    """Junta ao .gpkg o que o SQLite ainda guarda em -wal, para o arquivo poder ser copiado sozinho."""
    import sqlite3
    from qgis.core import QgsProject

    QgsProject.instance().clear()
    con = sqlite3.connect(gpkg, timeout=10)
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.OperationalError:
        pass  # alguma camada ainda aberta: o conteúdo já foi juntado pelo checkpoint
    con.close()


def relatorio(base, dados, conv, passos, nomes, saidas, dpi, s):
    L = [f"# {dados['inom']} - {dados['nome']}", "", f"Gerada em {s:.0f} s, a {dpi} dpi. Rascunho automático: revisar antes de publicar.", "",
         "## Arquivos", ""] + [f"- {os.path.basename(v)}" for v in saidas.values()] + [f"- {os.path.basename(base)}.gpkg (edição em vetor)", ""]
    if conv:
        L += ["## Conversão", "", f"- Feições gravadas: {conv.get('gravadas')}"]
        for chave, titulo in (("sem_classe", "Classes sem correspondência na EDGV Topo 1.4"),
                              ("valor_nao_numerico", "Valores fora do domínio, gravados como 9999")):
            if conv.get(chave):
                L += [f"- {titulo}: {json.dumps(conv[chave], ensure_ascii=False)}"]
        L.append("")
    if passos:
        ruins = [p for p in passos if not p["ok"]]
        L += ["## Algoritmos de edição", "", f"- {len(passos) - len(ruins)} de {len(passos)} passos concluídos"]
        L += [f"- FALHA em {p['passo']}: {p['erro']}" for p in ruins] + [""]
    if nomes:
        L += ["## Nomes", "", f"- Colocados: {len(nomes.get('colocados', []))}"]
        for chave, titulo in (("sem_lugar", "Sem lugar livre (colocar à mão)"), ("omitidos", "Omitidos pela seleção (conferir)")):
            itens = nomes.get(chave) or []
            L += ["", f"### {titulo}: {len(itens)}", ""] + [f"- {i.get('nome', i) if isinstance(i, dict) else i}" for i in itens]
    open(base + "_relatorio.md", "w", encoding="utf-8").write("\n".join(L) + "\n")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback

        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
