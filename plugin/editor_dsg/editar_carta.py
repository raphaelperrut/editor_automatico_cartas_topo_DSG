# -*- coding: utf-8 -*-
"""Editor automático de cartas topográficas: vetores EDGV 3.0 -> GeoTIFF e PDF.

Uso:
  python3 editar_carta.py ENTRADA SAIDA [--dados folha.json] [--inom SC-22-Z-B-III-1-NE] [--nome "Nome da carta"]
                          [--municipio Palmas] [--uf Tocantins] [--so-pdf | --so-tif] [--dpi 300|400|500]
                          [--escala 25|50|100] [--fase "Imageamento=1º CGEO;03/2024"] ...
                          [--data-criacao MM/AAAA] [--data-edicao DD/MM/AAAA] [--pec-planimetrico A] [--pec-altimetrico A]
                          [--especificacao "..."] [--origem-altimetrica "..."] [--equidistancia METROS]

ENTRADA  pasta com os shapefiles de UMA folha, o .zip do BDGEx ou o .gpkg do generalizador
SAIDA    pasta onde ficam o TIFF e o PDF, com o nome do BDGEx (SCN_Carta_Topografica_Matricial-<NOME>-<INOM>-<ESCALA>),
         <INOM>.gpkg (vetores já editados) e <INOM>_relatorio.md

O GeoPackage traz os nomes e símbolos nos atributos oficiais de edição. Depois de mexer nele no QGIS,
rode de novo com --redesenhar para gerar a carta sem refazer a edição.

Toda carta sai com a marca RASCUNHO na margem. Depois de revisar e aprovar, --redesenhar --aprovada gera a versão final, sem ela.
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
sys.path.insert(0, AQUI)

import padroes  # noqa: E402

UFS = dict(AC="Acre", AL="Alagoas", AM="Amazonas", AP="Amapá", BA="Bahia", CE="Ceará", DF="Distrito Federal", ES="Espírito Santo",
           GO="Goiás", MA="Maranhão", MG="Minas Gerais", MS="Mato Grosso do Sul", MT="Mato Grosso", PA="Pará", PB="Paraíba",
           PE="Pernambuco", PI="Piauí", PR="Paraná", RJ="Rio de Janeiro", RN="Rio Grande do Norte", RO="Rondônia", RR="Roraima",
           RS="Rio Grande do Sul", SC="Santa Catarina", SE="Sergipe", SP="São Paulo", TO="Tocantins")

# as seis fases da tabela do rodapé, na ordem em que saem na carta
FASES = ("Imageamento", "Processamento Digital de Imagens", "Aquisição Vetorial", "Reambulação", "Validação", "Edição")
NAO_INFORMADO = "Não informado"

# os demais itens das informações técnicas (datas, PEC, especificação, origem da altimetria) estão em padroes.py
PADRAO = {
    "edicao_produto": "1-DSG", "licenca_produto": "CC-BY-SA 4.0",
    "fases": [],
    "info_tecnica": {"datum_vertical": NAO_INFORMADO, "dados_terceiros": []},
}


CORTES = ((("V", "X", "Y", "Z"), 2, 2), (("A", "B", "C", "D"), 2, 2), (("I", "II", "III", "IV", "V", "VI"), 3, 2),
          (("1", "2", "3", "4"), 2, 2), (("NO", "NE", "SO", "SE"), 2, 2))
NIVEIS = {25: 5, 50: 4, 100: 3, 250: 2}  # quantos cortes da folha ao milionésimo levam a cada escala


def folha_do_ponto(lon, lat, escala=25):
    """INOM da folha que contém o ponto, na escala dada, e a caixa dela (oeste, sul, leste, norte)."""
    zona = int((lon + 180) // 6) + 1
    hem = "N" if lat >= 0 else "S"
    faixa = int(abs(lat) // 4)
    x = (lon + 180) % 6
    y = lat % 4  # a partir do sul da folha ao milionésimo
    x0, y0 = lon - x, lat - y
    partes = [hem + "ABCDEFGHIJKLMNOPQRSTUV"[faixa], str(zona)]
    larg, alt = 6.0, 4.0
    for nomes, cols, lins in CORTES[:NIVEIS[escala]]:
        larg, alt = larg / cols, alt / lins
        c, r = min(int(x // larg), cols - 1), min(int(y // alt), lins - 1)
        partes.append(nomes[(lins - 1 - r) * cols + c])
        x, y = x - c * larg, y - r * alt
        x0, y0 = x0 + c * larg, y0 + r * alt
    return "-".join(partes), (x0, y0, x0 + larg, y0 + alt)


def achar_entrada(entrada, temp):
    """Pasta que contém os .shp, ou o .gpkg. Descompacta o zip se for o caso."""
    if not os.path.exists(entrada):
        raise SystemExit(f"ERRO: a entrada não existe: {entrada}")
    if entrada.lower().endswith(".gpkg"):
        return entrada
    if entrada.lower().endswith(".zip"):
        with zipfile.ZipFile(entrada) as z:
            z.extractall(temp)
        entrada = temp
    pastas = sorted({os.path.dirname(p) for p in glob.glob(os.path.join(glob.escape(entrada), "**", "*.[sS][hH][pP]"), recursive=True)})
    if len(pastas) > 1:
        raise SystemExit("ERRO: a entrada tem mais de uma folha; indique uma por vez: " + "; ".join(pastas))
    if pastas:
        return pastas[0]
    pacotes = sorted(glob.glob(os.path.join(glob.escape(entrada), "*.[gG][pP][kK][gG]")))
    if len(pacotes) == 1:
        return pacotes[0]
    if pacotes:
        raise SystemExit("ERRO: a pasta tem mais de um GeoPackage; indique o arquivo da folha: " + "; ".join(pacotes))
    raise SystemExit(f"ERRO: nenhum shapefile ou GeoPackage em {entrada}")


def enquadrar(fonte, escala=None):
    """INOM, escala e centro da folha.

    Vale primeiro a camada aux_moldura_a, que o generalizador grava com o INOM. Sem ela, a extensão das curvas de
    nível (ou, na falta delas, das demais camadas) diz a menor folha em que os vetores cabem.
    """
    from osgeo import ogr, osr

    from fontes import camadas

    geo = osr.SpatialReference()
    geo.ImportFromEPSG(4674)
    geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    curvas, outras = [], []
    for nome, lyr, _ in camadas(fonte):
        if not lyr.GetFeatureCount():
            continue
        if nome.lower() == "aux_moldura_a":
            campos = {lyr.GetLayerDefn().GetFieldDefn(i).GetName().lower(): i for i in range(lyr.GetLayerDefn().GetFieldCount())}
            f = lyr.GetNextFeature()
            inom = f.GetField(campos["inom"]) if "inom" in campos else None
            nivel = {v: k for k, v in NIVEIS.items()}.get((inom or "").count("-") - 1)
            if nivel and (escala is None or escala == nivel):
                x0, x1, y0, y1 = f.GetGeometryRef().GetEnvelope()
                return inom, nivel, ((x0 + x1) / 2, (y0 + y1) / 2)
            continue
        if "Unidade_Federacao" in nome or "Municipio" in nome:
            continue
        x0, x1, y0, y1 = lyr.GetExtent()
        src = lyr.GetSpatialRef()
        cantos = [(x0, y0), (x1, y1)]
        if src is not None and not src.IsGeographic():
            src = src.Clone()
            src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            tr = osr.CoordinateTransformation(src, geo)
            cantos = [tr.TransformPoint(*c)[:2] for c in cantos]
        (curvas if "Curva_Nivel" in nome else outras).append((*cantos[0], *cantos[1]))
    caixas = curvas or outras
    if not caixas:
        raise SystemExit("ERRO: os vetores da entrada estão vazios")
    x0, y0, x1, y1 = min(c[0] for c in caixas), min(c[1] for c in caixas), max(c[2] for c in caixas), max(c[3] for c in caixas)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for e in (escala,) if escala else sorted(NIVEIS):
        inom, (a, b, c, d) = folha_do_ponto(cx, cy, e)
        sobra = 0.1 * (c - a)
        if escala or (x0 > a - sobra and x1 < c + sobra and y0 > b - sobra and y1 < d + sobra):
            return inom, e, ((a + c) / 2, (b + d) / 2)
    raise SystemExit("ERRO: os vetores não cabem em uma folha; indique uma folha por vez ou use --escala e --inom")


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


def _chave(texto):
    import unicodedata

    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", str(texto).lower()))


def executantes(texto):
    """'1º CGEO;03/2024 + DSG;05/2024' -> [{'nome': '1º CGEO', 'ano': '03/2024'}, ...]"""
    lista = []
    for parte in str(texto).split("+"):
        nome, _, data = parte.partition(";")
        if nome.strip() or data.strip():
            lista.append({"nome": nome.strip() or NAO_INFORMADO, "ano": data.strip() or "-"})
    return lista


def juntar_fases(do_json, informadas):
    """As seis fases, sempre todas e na ordem. Vale o que foi digitado; depois o JSON; o resto sai como não informado."""
    def valor(v, vazio):
        return vazio if v in (None, "", "Órgão executante", "MM/AAAA") else v  # textos de exemplo da folha_modelo.json

    achadas = {_chave(f["nome"]): [{"nome": valor(e.get("nome"), NAO_INFORMADO), "ano": valor(e.get("ano"), "-")}
                                   for e in f.get("executantes", [])]
               for f in do_json or []}
    nomes = {_chave(n): n for n in FASES}
    for item in informadas or []:
        nome, sinal, resto = item.partition("=")
        if not sinal or _chave(nome) not in nomes:
            raise SystemExit(f"ERRO: fase não reconhecida em --fase \"{item}\". Use uma destas: {', '.join(FASES)}, "
                             'no formato "Fase=Executante;MM/AAAA"')
        if executantes(resto):
            achadas[_chave(nome)] = executantes(resto)
    saida = [{"nome": n, "executantes": achadas.pop(c, None) or [{"nome": NAO_INFORMADO, "ano": "-"}]} for c, n in nomes.items()]
    # fase que só existe no JSON continua valendo, no fim da tabela
    extras = {_chave(f["nome"]): f["nome"] for f in do_json or []}
    return saida + [{"nome": extras[c], "executantes": e} for c, e in achadas.items() if e]


def juntar_info(do_json, digitados):
    """Informações técnicas: vale o que foi digitado, depois o JSON, depois o padrão. Devolve (dados, chaves no padrão)."""
    info = {**PADRAO["info_tecnica"], **{k: v for k, v in (do_json or {}).items() if v not in (None, "", "MM/AAAA", "DD/MM/AAAA")}}
    no_padrao = []
    for chave, opcao, _, _, _ in padroes.INFO:
        valor = (digitados.get(chave) or "").strip()
        if valor:
            info[chave] = valor
        elif chave not in info:
            info[chave] = padroes.padrao(chave)
            no_padrao.append(chave)
        if chave in padroes.FORMATO_DATA and not padroes.data_valida(str(info[chave])):
            raise SystemExit(f"ERRO: data não reconhecida em {opcao}: \"{info[chave]}\". Use MM/AAAA ou DD/MM/AAAA")
    return info, no_padrao


def nome_bdgex(nome, inom, escala):
    """Nome do TIFF e do PDF como no BDGEx: SCN_Carta_Topografica_Matricial-PALMAS-S-SC-22-Z-B-III-3-NE-25.000."""
    limpo = "".join(c for c in str(nome).upper() if c.isalnum() or c == "-").strip("-")
    return f"SCN_Carta_Topografica_Matricial-{limpo or inom}-{inom}-{escala}.000"


def conferir_saidas(arquivos):
    """No Windows, um arquivo aberto em outro programa não pode ser regravado: melhor avisar antes de trabalhar."""
    for arq in arquivos:
        if os.path.exists(arq):
            try:
                open(arq, "r+b").close()
            except OSError:
                raise SystemExit(f"ERRO: {arq} está aberto em outro programa. Feche-o (ou remova a carta do projeto) e rode de novo.")


def conferir_ambiente():
    falta = []
    for m, dica in (("qgis.core", "rode com o Python do QGIS"), ("numpy", ""), ("scipy", ""), ("PIL", "pacote Pillow")):
        try:
            __import__(m)
        except ImportError as e:
            falta.append(f"{m} ({'; '.join(filter(None, (dica, str(e))))})")
    if falta:
        raise SystemExit("ERRO: faltam no Python do QGIS: " + ", ".join(falta))


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Editor automático de cartas topográficas (EDGV 3.0 para GeoTIFF e PDF)")
    p.add_argument("entrada")
    p.add_argument("saida")
    p.add_argument("--dados", help="JSON com nome, fases de produção e informações técnicas (veja exemplos/folha_modelo.json)")
    p.add_argument("--escala", type=int, choices=(25, 50, 100), help="escala em milhares (padrão: calculada pelos vetores)")
    p.add_argument("--inom")
    p.add_argument("--nome", help="nome da carta (padrão: o do JSON ou, na falta dele, o MI)")
    p.add_argument("--fase", action="append", metavar="FASE=EXECUTANTE;MM/AAAA",
                   help="fase da produção para a tabela do rodapé; repita para cada fase e separe vários executantes com +")
    for chave, opcao, _, titulo, _ in padroes.INFO:
        p.add_argument(opcao, dest=chave, help=f"{titulo}" + ("" if chave in padroes.FORMATO_DATA else f" (padrão: {padroes.padrao(chave)})"))
    p.add_argument("--equidistancia", type=int, metavar="METROS", help="equidistância das curvas (padrão: a da escala, conferida com os vetores)")
    p.add_argument("--municipio")
    p.add_argument("--uf")
    p.add_argument("--dpi", type=int, choices=(300, 400, 500), default=400, help="resolução de saída (padrão: 400)")
    p.add_argument("--so-pdf", action="store_true")
    p.add_argument("--so-tif", action="store_true")
    p.add_argument("--redesenhar", action="store_true", help="usa o GeoPackage já editado que está na pasta de saída")
    p.add_argument("--aprovada", action="store_true",
                   help="com --redesenhar: a carta foi revisada e aprovada por um editor e sai sem a marca de rascunho")
    p.add_argument("--sem-correcoes", action="store_true", help="edita do zero, sem reaplicar as correções guardadas ao lado da carta")
    a = p.parse_args()
    if a.so_pdf and a.so_tif:
        p.error("use só um entre --so-pdf e --so-tif")
    if a.aprovada and not a.redesenhar:
        p.error("--aprovada só vale com --redesenhar: primeiro gere a carta, revise e só então exporte a versão final")
    conferir_ambiente()
    inicio = time.time()

    def etapa(pct, txt):
        print(f"[{pct:3d}%] {txt}", flush=True)

    dados = json.loads(json.dumps(PADRAO))
    if a.dados:
        dados.update(json.load(open(a.dados, encoding="utf-8")))
    dados["info_tecnica"], dados["info_no_padrao"] = juntar_info(dados.get("info_tecnica"), vars(a))
    temp = tempfile.mkdtemp(prefix="editor_dsg_")
    os.makedirs(a.saida, exist_ok=True)
    etapa(2, "lendo a entrada")
    entrada = achar_entrada(os.path.abspath(a.entrada), os.path.join(temp, "zip"))
    calculado, _, (lon, lat) = enquadrar(entrada, a.escala)
    inom = a.inom or dados.get("inom") or calculado
    if inom != calculado:
        print(f"AVISO: os vetores estão na folha {calculado}, mas foi pedida a {inom}", flush=True)
    dados["inom"] = inom
    guardada = os.path.join(os.path.abspath(a.saida), inom + "_folha.json")
    if a.redesenhar and not a.dados and os.path.exists(guardada):  # nome e rodapé da edição; o que foi digitado agora vale mais
        dados.update(json.load(open(guardada, encoding="utf-8")))
        dados["info_tecnica"], dados["info_no_padrao"] = juntar_info(dados.get("info_tecnica"), vars(a))
    dados["fases"] = juntar_fases(dados.get("fases"), a.fase)
    if sum(len(f["executantes"]) for f in dados["fases"]) > 8:
        print("AVISO: a tabela de fases da produção tem mais de 8 linhas e pode encostar na tabela de baixo", flush=True)
    # o que foi informado fica guardado ao lado da carta, para o redesenho sair com o mesmo rodapé
    ficha = {**dados, "info_tecnica": {k: v for k, v in dados["info_tecnica"].items() if k not in dados["info_no_padrao"]}}
    ficha.pop("info_no_padrao")
    mun, uf = a.municipio or dados.get("municipio"), a.uf or dados.get("uf")
    if not mun:
        mun, uf_achada = municipio_do_ponto(lon, lat)
        uf = uf or uf_achada
    uf = UFS.get(str(uf or "").strip().upper(), uf)  # aceita TO ou Tocantins: as siglas dos órgãos dependem do estado
    base = os.path.join(os.path.abspath(a.saida), inom)
    gpkg = base + ".gpkg"
    import ambiente

    ambiente.iniciar(TERCEIROS)
    import avisos
    import converter_edgv
    import montar
    import preparar
    import rotular
    from ferramentas_edicao.controllers.mapBuilderControllerUtils import MapBuildControllerUtils
    from ferramentas_edicao.modules.mapBuilder.factories.gridFactory.gridFactory import GridFactory

    # sem nome informado, a carta leva o MI (1644-1), e não o INOM (SC-22-Z-B-III-1)
    nome_json = dados.get("nome")
    mi = str(GridFactory().get_MI_MIR_from_inom(inom) or inom)
    dados["nome"] = a.nome or (nome_json if nome_json not in (None, "", "Nome da carta", inom) else None) or mi
    escala = int(GridFactory().getScale(inom))
    carta = os.path.join(os.path.abspath(a.saida), nome_bdgex(dados["nome"], inom, escala))
    conferir_saidas([carta + ".tif"] * (not a.so_pdf) + [carta + ".pdf"] * (not a.so_tif))
    epsg = int(MapBuildControllerUtils().getEpsg(inom[0], int(inom[3:5])))
    if escala != 25:
        print(f"  escala 1:{escala}.000: a posição dos nomes foi aprendida em cartas 1:25.000; confira com mais atenção", flush=True)
    conv, passos, nomes, completados = {}, [], {}, {}
    if a.redesenhar:
        if not os.path.exists(gpkg):
            raise SystemExit(f"ERRO: não há {gpkg} para redesenhar")
    else:
        for ext in ("-wal", "-shm", ""):
            if os.path.exists(gpkg + ext):
                try:
                    os.remove(gpkg + ext)
                except PermissionError:
                    raise SystemExit(f"ERRO: {gpkg} está aberto. Remova do projeto do QGIS as camadas dele ou escolha outra pasta de saída.")
        etapa(5, f"{inom} ({dados['nome']}): convertendo EDGV 3.0 para EDGV Topo 1.4")
        conv = converter_edgv.converter(entrada, gpkg, epsg, TERCEIROS, escala)
        if not conv.get("gravadas"):
            raise SystemExit("ERRO: nenhuma feição EDGV 3.0 reconhecida; confira se a entrada é a dos vetores da folha")
        for t in avisos.da_conversao(conv):
            print(f"AVISO: {t}", flush=True)
    acertar_equidistancia(gpkg, dados, ficha, escala, a.equidistancia, guardada if a.redesenhar else None)
    if not a.redesenhar:
        import curvas

        n = curvas.acertar_mestras(gpkg, dados["info_tecnica"]["equidistancia_personalizada"])
        print(f"  ok   curvas mestras: {n} trocas entre mestra e normal", flush=True)
        etapa(10, "aplicando os algoritmos oficiais de edição")
        oficial, passos = preparar.executar(gpkg, inom, epsg, escala, lambda t: print(t, flush=True))
        completados = oficial.completados
    guardadas = base + "_correcoes.json"
    if not a.redesenhar and os.path.exists(guardadas) and a.sem_correcoes:
        os.replace(guardadas, base + "_correcoes_anteriores.json")
        guardadas = ""
    etapa(35, "montando a folha")
    comp = montar.montar(gpkg, dados, TERCEIROS, temp)
    if not a.redesenhar:
        etapa(50, "escolhendo e posicionando os nomes")
        banco = preparar.Banco(gpkg)
        nomes = rotular.rotular(comp, banco, preparar.moldura_da_folha(inom, epsg)[3], temp, mun, uf, escala,
                                lambda t: print(t, flush=True))
        if guardadas and os.path.exists(guardadas):
            banco = None
            reaplicar(gpkg, escala, comp)
    vermelhas = avisos.do_simbolo(avisos.sem_simbolo(comp._obra.camadas_carta))
    for t in vermelhas:
        print(f"AVISO: {t}", flush=True)
    if not a.aprovada:
        montar.marcar_rascunho(comp)
    etapa(70, "desenhando a carta")
    saidas = montar.exportar(comp, carta, a.dpi, pdf=not a.so_tif, tif=not a.so_pdf)
    fechar(gpkg)
    with open(base + "_folha.json", "w", encoding="utf-8") as arq:
        json.dump({**ficha, "nome": dados["nome"], "mi": mi, "municipio": mun, "uf": uf, "dpi": a.dpi, "arquivo": os.path.basename(carta)},
                  arq, ensure_ascii=False, indent=1, default=str)
    if nomes:
        with open(base + "_nomes.json", "w", encoding="utf-8") as arq:
            json.dump(nomes, arq, ensure_ascii=False, indent=1, default=float)
    if a.redesenhar:
        anotar_redesenho(base, dados, saidas, a.dpi, time.time() - inicio, a.aprovada)
    else:
        relatorio(base, dados, conv, passos, nomes, saidas, a.dpi, time.time() - inicio, vermelhas, completados)
    falhas = [s["passo"] for s in passos if not s["ok"]]
    etapa(100, f"pronto em {time.time() - inicio:.0f} s" + (f"; passos com falha: {', '.join(falhas)}" if falhas else ""))
    print("RELATORIO:", base + "_relatorio.md", flush=True)
    for v in saidas.values():
        print("SAIDA:", v, flush=True)
    import shutil

    shutil.rmtree(temp, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)  # o encerramento do QGIS sem interface pode travar depois de tudo gravado


def acertar_equidistancia(gpkg, dados, ficha, escala, pedida, guardada):
    """Define a equidistância desenhada e impressa na margem, conferida com as curvas.

    `guardada`: ficha da carta que está sendo redesenhada. As curvas mestras são marcadas na edição, então o redesenho
    não pode mudar a equidistância, venha o pedido da linha de comando, do JSON ou do agente.
    """
    import curvas

    if pedida is None:
        pedida = dados["info_tecnica"].get("equidistancia_personalizada")
    try:
        pedida = int(pedida) if pedida not in (None, "") else None
    except (TypeError, ValueError):
        raise SystemExit(f"ERRO: equidistância não reconhecida: {pedida}. Use um número inteiro de metros")
    antes = None
    if guardada and os.path.exists(guardada):
        antes = json.load(open(guardada, encoding="utf-8")).get("equidistancia_da_edicao")
    if antes and pedida and pedida != int(antes):
        raise SystemExit(f"ERRO: a carta foi editada com equidistância de {antes} m; para mudar para {pedida} m, edite de novo a partir dos vetores")
    try:
        eq, textos = curvas.definir(curvas.cotas(gpkg), escala, antes or pedida)
    except ValueError as e:
        raise SystemExit(f"ERRO: {e}")
    dados["info_tecnica"]["equidistancia_personalizada"] = ficha["info_tecnica"]["equidistancia_personalizada"] = eq
    if antes or not guardada:
        ficha["equidistancia_da_edicao"] = eq
    dados["avisos_curvas"] = textos
    for t in textos:
        print(f"AVISO: curvas de nível: {t}", flush=True)


def reaplicar(gpkg, escala, comp):
    """Repete as correções que a pessoa já tinha pedido nesta carta."""
    import correcoes

    c = correcoes.Carta(gpkg, escala, gravar=True)
    try:
        feitas, perdidas, conferir = c.reaplicar()
    finally:
        c.fechar()
    print(f"  ok   correções guardadas: {feitas} reaplicadas", flush=True)
    for p in perdidas:
        print(f"AVISO: correções guardadas: a de número {p['id']} ({p['acao']}, {p['alvo']['nome'] or p['alvo']['classe']}) não achou mais a "
              "feição e não foi reaplicada", flush=True)
    for p in conferir:
        print(f"AVISO: correções guardadas: a de número {p['id']} ({p['alvo']['nome']}) agora encosta em outro nome; confira", flush=True)
    for cam in comp._obra.camadas_carta:
        cam.reload()


def anotar_redesenho(base, dados, saidas, dpi, s, aprovada=False):
    """O relatório da edição continua valendo; o redesenho só acrescenta as correções."""
    arq, marca = base + "_relatorio.md", "\n## Correções e redesenho\n"
    antigo = open(arq, encoding="utf-8").read().split(marca)[0] if os.path.exists(arq) else f"# {dados['inom']} - {dados['nome']}\n"
    L = [f"Redesenhada em {time.strftime('%d/%m/%Y %H:%M')}, em {s:.0f} s, a {dpi} dpi. Arquivos: "
         + ", ".join(os.path.basename(v) for v in saidas.values()) + ".",
         "Versão final: carta declarada revisada e aprovada, sem a marca de rascunho." if aprovada else "Rascunho, com a marca na margem.", ""]
    if os.path.exists(base + "_correcoes.json"):
        for c in json.load(open(base + "_correcoes.json", encoding="utf-8"))["correcoes"]:
            quem = c["alvo"]["nome"] or c["alvo"]["texto"] or f"{c['alvo']['classe']} {c['alvo']['fid']}"
            L.append(f"- {c['id']}. {c['acao'].replace('_', ' ')}: {quem}" + (f" (pedido: {c['pedido']})" if c.get("pedido") else ""))
    open(arq, "w", encoding="utf-8").write(antigo.rstrip("\n") + "\n" + marca + "\n" + "\n".join(L) + "\n")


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


def relatorio(base, dados, conv, passos, nomes, saidas, dpi, s, vermelhas=(), completados=None):
    L = [f"# {dados['inom']} - {dados['nome']}", "", f"Gerada em {s:.0f} s, a {dpi} dpi. Rascunho automático, com a marca RASCUNHO na margem. "
         "Depois de revisar e aprovar, redesenhe com a opção de carta aprovada para gerar a versão final.", "",
         "## Arquivos", ""] + [f"- {os.path.basename(v)}" for v in saidas.values()] + [f"- {os.path.basename(base)}.gpkg (edição em vetor)", ""]
    if dados.get("info_tecnica"):
        info, no_padrao = dados["info_tecnica"], dados.get("info_no_padrao", [])
        L += ["## Informações técnicas", ""]
        for chave, _, _, titulo, _ in padroes.INFO:
            L.append(f"- {titulo.split(' (')[0]}: {info[chave]}" + (" (padrão do editor, não informado para esta folha)" if chave in no_padrao else ""))
        L.append(f"- Equidistância das curvas: {info['equidistancia_personalizada']} m")
        L += [f"- Curvas de nível, conferir: {t}" for t in dados.get("avisos_curvas", [])]
        if any(c.startswith("pec_") for c in no_padrao):
            L.append("- O editor não mede o PEC: confirme a classe antes de publicar.")
        L.append("")
    if vermelhas:
        L += ["## Feições em vermelho na carta (corrigir o atributo no vetor de origem)", ""] + [f"- {t}" for t in vermelhas] + [""]
    if conv:
        import avisos

        L += ["## Conversão", "", f"- Feições gravadas: {conv.get('gravadas')}"]
        L += [f"- Atenção: {t}" for t in avisos.da_conversao(conv)]
        if conv.get("valor_nao_numerico"):
            L += [f"- Valores fora do domínio, gravados como 9999: {json.dumps(conv['valor_nao_numerico'], ensure_ascii=False)}"]
        obras = conv.get("obras_em_ponto") or {}
        if obras.get("desenhadas"):
            L += ["- Obras recebidas como ponto e desenhadas como linha curta, do tamanho do símbolo: "
                  + ", ".join(f"{n} {c}" for c, n in obras["desenhadas"].items())]
        if obras.get("juntas"):
            L += ["- Obras iguais a menos de 1 mm uma da outra, juntadas em uma só: " + ", ".join(f"{n} {c}" for c, n in obras["juntas"].items())]
        if obras.get("sob_ponte"):
            L += [f"- Bueiros omitidos por ficarem embaixo do símbolo de uma ponte, de um vau ou de uma barragem: {obras['sob_ponte']}"]
        L.append("")
    if passos:
        ruins = [p for p in passos if not p["ok"]]
        L += ["## Algoritmos de edição", "", f"- {len(passos) - len(ruins)} de {len(passos)} passos concluídos"]
        L += [f"- FALHA em {p['passo']}: {p['erro']}" for p in ruins] + [""]
    if completados and any(completados.values()):
        L += ["## Atributos completados pelo editor", "", "O vetor 3.0 não traz estes atributos, ou os traz vazios. São escolhas de apresentação, para conferir.", ""]
        L += [f"- {c}: {n}" for c, n in sorted(completados.items()) if n] + [""]
    if nomes:
        L += ["## Nomes", "", f"- Colocados: {len(nomes.get('colocados', []))}"]
        if nomes.get("sobreposicoes"):
            t = nomes["sobreposicoes"]
            L += [f"- Nomes sobre outro nome: {t['outro nome'] + t['texto_fixo']}; sobre edificação ou símbolo: {t['simbolo']}; sobre rio que não é o "
                  f"seu: {t['rio']}; sobre linha de energia: {t['energia_l']}; cruzando a grade por falta de lugar melhor: {t['grade']}"]
        if "repetidos" in nomes:
            g = nomes["grade"]
            sb = nomes["simbolos"]
            band = [m for m in sb["movidos"] if m["classe"] == "edicao_simb_area_p"]  # bandeira de prédio: muda de lado, a posição do prédio é a mesma
            sb = {**sb, "movidos": [m for m in sb["movidos"] if m not in band]}
            L += [f"- Símbolos que ficavam sobre outro: {len(sb['movidos'])} deslocados até {max([m['mm'] for m in sb['movidos']] or [0]):.1f} mm; "
                  f"{len(band)} bandeiras de escola, templo ou saúde trocadas de lado no próprio prédio; "
                  f"{sb['comuns']} edificações comuns, {sb['torres']} torres e {sb['repetidos']} repetições retiradas; {len(sb['omitidos'])} omitidos"]
            L += [f"  - {m['nome'] or m['classe'] + ' tipo ' + str(m['tipo'])}: andou {m['mm']:.1f} mm, em E {m['onde'][0]} N {m['onde'][1]}"
                  for m in sorted(sb["movidos"], key=lambda m: -m["mm"]) if m["mm"] >= 0.5]
            L += [f"  - Omitido, conferir: {o['nome'] or o['classe'] + ' tipo ' + str(o['tipo'])}, junto de {o['junto_de']}, em E {o['onde'][0]} N {o['onde'][1]}"
                  for o in sb["omitidos"]]
            L += [f"- Nomes de rio dentro da água: {', '.join(nomes['rios_na_agua']) or 'nenhum'}"]
            if nomes["rios_sem_espaco"]:
                L += [f"- Braços estreitos demais para o nome dentro da água: {', '.join(nomes['rios_sem_espaco'])}"]
            L += [f"- Repetições do nome da mesma feição eliminadas: {nomes['repetidos']}",
                  f"- Números da grade movidos sobre a própria linha: {g['movidos']}; edificações genéricas escondidas embaixo deles: "
                  f"{g['genericas_escondidas']}; números que ainda tocam um símbolo: {g['tocam_simbolo']}"]
        for chave, titulo in (("sem_lugar", "Sem lugar livre, omitidos para não sobrepor (colocar à mão se for importante)"), ("omitidos", "Omitidos pela seleção (conferir)")):
            itens = nomes.get(chave) or []
            L += ["", f"### {titulo}: {len(itens)}", ""] + [f"- {i.get('nome', i) if isinstance(i, dict) else i}" for i in itens]
    open(base + "_relatorio.md", "w", encoding="utf-8").write("\n".join(L) + "\n")


if __name__ == "__main__":
    if not sys.flags.utf8_mode:  # os plugins de terceiros abrem arquivos sem dizer a codificação
        import subprocess

        sys.exit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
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
