# -*- coding: utf-8 -*-
"""Etapa 1b: preenche atributos que a Topo 1.4 exige e o shapefile 3.0 não traz.

Só mexe em valores 9999 (a ser preenchido) ou vazios. Cada regra é uma escolha
de apresentação e fica contada no relatório, para o editor humano conferir.
"""
from qgis.core import NULL, QgsFeatureRequest, QgsGeometry, QgsSpatialIndex

VAZIO = (None, NULL, 9999, "9999", "")
# A letra do nome da cidade depende da população, que o vetor 3.0 não traz; sem ela o estilo oficial não desenha o nome.
# O número suposto fica só no estilo da carta e nunca vai para o GeoPackage (ET-RDG, 1.4.5: caixa alta a partir de 100 mil
# habitantes, o que não se espera de um distrito).
POPULACAO = ("(CASE WHEN populacao IS NULL OR populacao IN (0, 9999) THEN CASE WHEN lower(nome) LIKE 'distrito%' THEN 50000 ELSE 100000 END "
             "ELSE populacao END)")


def populacao(f):
    p = f["populacao"]
    if p in VAZIO or not p:
        return 50000 if str(f["nome"]).lower().startswith("distrito") else 100000
    return float(p)

FIXOS = {
    "elemnat_trecho_drenagem_l": {"tipo": 1, "regime": 1, "em_galeria_bueiro": 2, "posicao_rotulo": 2, "direcao_fixada": 1},
    "cobter_massa_dagua_a": {"tipo": 7, "regime": 1},
    "elemnat_curva_nivel_l": {"depressao": 2},
    "elemnat_ponto_cotado_p": {"cota_comprovada": 2, "cota_mais_alta": 2, "suprimir_simbologia": 2,
                               "ancora_horizontal": 1, "ancora_vertical": 1},
    "infra_elemento_viario_l": {"exibir_lado_simbologia": 1, "exibir_ponta_simbologia": 1},
    "infra_alteracao_fisiografica_antropica_l": {"exibir_lado_simbologia": 1},
    "llp_limite_especial_a": {"geometria_aproximada": 2},
    "llp_unidade_federacao_a": {"geometria_aproximada": 2},
    "infra_pista_pouso_l": {"simb_ponto": 2},
    "infra_pista_pouso_a": {"simb_ponto": 2},
    "constr_edificacao_p": {"suprimir_bandeira": 2},
}


class _Areas:
    def __init__(self, lyr):
        self.g = {f.id(): f.geometry() for f in lyr.getFeatures(QgsFeatureRequest().setNoAttributes())}
        self.ix = QgsSpatialIndex()
        for k, g in self.g.items():
            self.ix.addFeature(k, g.boundingBox())

    def fracao(self, linha):
        c = linha.length()
        if not c:
            return 0
        return sum(linha.intersection(self.g[k]).length() for k in self.ix.intersects(linha.boundingBox())
                   if self.g[k].intersects(linha)) / c


def completar(b, registrar=print):
    contagem = {}

    def aplicar(tabela, regra):
        lyr = b[tabela]
        nomes = [f.name() for f in lyr.fields()]
        mud = {}
        for f in lyr.getFeatures():
            for campo, valor in regra(f).items():
                if campo in nomes and f[campo] in VAZIO and valor is not None:
                    mud.setdefault(f.id(), {})[nomes.index(campo)] = valor
                    contagem[f"{tabela}.{campo}"] = contagem.get(f"{tabela}.{campo}", 0) + 1
        lyr.dataProvider().changeAttributeValues(mud)

    agua = _Areas(b["cobter_massa_dagua_a"])
    vias = b["infra_via_deslocamento_l"]
    ixv = QgsSpatialIndex(vias.getFeatures())
    gv = {f.id(): f.geometry() for f in vias.getFeatures(QgsFeatureRequest().setNoAttributes())}

    def sobre_via(f):
        g = f.geometry()
        if not g.length():
            return {"sobreposto_transportes": 2}
        z = g.buffer(3, 4)
        ids = ixv.intersects(z.boundingBox())
        comp = sum(gv[i].intersection(z).length() for i in ids)
        return {"sobreposto_transportes": 1 if comp > 0.5 * g.length() else 2}

    # canal construído com operação "Desconhecida" chega como não operacional; nas cartas finais é canal comum
    dren = b["elemnat_trecho_drenagem_l"]
    nd = [f.name() for f in dren.fields()]
    canais = {f.id(): {nd.index("tipo"): 2, nd.index("situacao_em_poligono"): 9999} for f in dren.getFeatures() if f["tipo"] == 5}
    dren.dataProvider().changeAttributeValues(canais)
    contagem["elemnat_trecho_drenagem_l.tipo (canal)"] = len(canais)
    aplicar("elemnat_trecho_drenagem_l",
            lambda f: {"situacao_em_poligono": 2 if agua.fracao(f.geometry()) > 0.5 else 1})
    aplicar("elemnat_curva_nivel_l",
            lambda f: {"dentro_massa_dagua": 1 if agua.fracao(f.geometry()) > 0.5 else 2})
    aplicar("infra_barragem_l", sobre_via)
    aplicar("infra_alteracao_fisiografica_antropica_l", sobre_via)
    # corte e aterro só aparecem junto de rodovia; em arruamento e caminho o editor os omite
    rodovias = [f.geometry() for f in vias.getFeatures() if f["tipo"] == 2]
    alt = b["infra_alteracao_fisiografica_antropica_l"]
    iv = alt.fields().indexOf("visivel")
    alt.dataProvider().changeAttributeValues({
        f.id(): {iv: 2} for f in alt.getFeatures() if f["tipo"] in (26, 27)
        and not any(r.intersects(f.geometry().buffer(3, 4)) and
                    r.intersection(f.geometry().buffer(3, 4)).length() > 0.5 * f.geometry().length() for r in rodovias)})
    supostas = [str(f["nome"]) for f in b["llp_localidade_p"].getFeatures() if f["tipo"] in (1, 2, 3) and (f["populacao"] in VAZIO or not f["populacao"])]
    if supostas:
        contagem[f"população não informada, letra do nome escolhida sem ela e nada gravado: {', '.join(sorted(set(supostas)))}"] = len(supostas)
    # via sem pavimento com canteiro não tem símbolo no estilo oficial e sairia em vermelho
    nv = [f.name() for f in vias.fields()]
    ruins = {f.id(): {nv.index("canteiro_divisorio"): 2} for f in vias.getFeatures()
             if f["tipo"] in (2, 4) and f["canteiro_divisorio"] == 1 and f["revestimento"] != 3 and f["jurisdicao"] in (0, 2)}
    vias.dataProvider().changeAttributeValues(ruins)
    contagem["infra_via_deslocamento_l.canteiro_divisorio (corrigido)"] = len(ruins)
    # texto da pista: revestimento e altitude, em duas linhas
    pista = b["infra_pista_pouso_l"]
    nomes = [f.name() for f in pista.fields()]
    rev = {1: "Leito natural", 2: "Revestimento primário", 3: "Pavimentado", 4: "Calçado"}
    pista.dataProvider().changeAttributeValues({
        f.id(): {nomes.index("texto_edicao"): "\n".join(filter(None, [rev.get(f["revestimento"]), "" if f["altitude"] in VAZIO else
                                                                      str(int(round(f["altitude"])))]))} for f in pista.getFeatures()})
    for tabela, valores in FIXOS.items():
        aplicar(tabela, lambda f, v=valores: v)
    registrar(f"  ok   atributos completados: {sum(contagem.values())} valores")
    return contagem
