# -*- coding: utf-8 -*-
"""O que um nome não pode cobrir, lido do desenho da própria carta.

Cada grupo de camadas é desenhado sozinho, sem textos; o que aparece vira uma máscara. Assim o teste vale para o símbolo
como ele sai na carta, e não para a geometria do vetor.
"""
import json
import os

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
SIMBOLOS = ("constr_edificacao_a", "constr_edificacao_p", "constr_deposito_a", "constr_deposito_p", "constr_extracao_mineral_p",
            "constr_ocupacao_solo_p", "constr_ocupacao_solo_l", "infra_elemento_energia_a", "infra_elemento_energia_p",
            "infra_elemento_infraestrutura_a", "infra_elemento_infraestrutura_p", "infra_elemento_infraestrutura_l",
            "infra_elemento_viario_l", "infra_elemento_viario_p", "infra_pista_pouso_a", "infra_pista_pouso_l", "infra_pista_pouso_p",
            "infra_barragem_a", "infra_barragem_l", "infra_ferrovia_l", "elemnat_ponto_cotado_p", "elemnat_elemento_hidrografico_p",
            "elemnat_sumidouro_vertedouro_p", "edicao_simb_area_p", "edicao_simb_torre_energia_p", "edicao_identificador_trecho_rod_p",
            "edicao_simb_direcao_corrente_p", "infra_alteracao_fisiografica_antropica_l")
GRUPOS = {
    "simbolo": SIMBOLOS,
    "rio": ("cobter_massa_dagua_a", "elemnat_trecho_drenagem_l", "elemnat_elemento_hidrografico_a"),
    "grade": ("edicao_grid_edicao_l",),
    "energia_l": ("infra_elemento_energia_l",),
    "traco": ("edicao_limite_especial_l", "llp_limite_legal_l", "infra_via_deslocamento_l"),
}


def limites(escala):
    """Deslocamento máximo de nomes e símbolos, em mm na carta, para a escala."""
    d = json.load(open(os.path.join(AQUI, "limites.json"), encoding="utf-8"))
    return {**{k: v for k, v in d.items() if not k.isdigit() and not k.startswith("_")}, **d[str(escala)]}


def mascaras(comp, desenhar):
    """{grupo: matriz de 0 e 1}. `desenhar()` devolve a imagem RGB da folha no estado atual."""
    from qgis.core import QgsLayoutItemMap

    alvo = {c.id() for c in comp._obra.camadas_carta}
    mapa = max((i for i in comp.items() if isinstance(i, QgsLayoutItemMap)),
               key=lambda m: len(alvo & {c.id() for c in m.layers()}))
    todas, manter = mapa.layers(), mapa.keepLayerSet()
    mapa.setKeepLayerSet(True)
    por_nome = {}
    for c in todas:
        por_nome.setdefault(c.name(), []).append(c)
    try:
        neutra = por_nome.get("aux_moldura_a") or todas[-1:]
        mapa.setLayers(neutra)
        base = desenhar().astype(np.int16)
        out = {}
        for grupo, nomes in GRUPOS.items():
            usar = [c for c in todas if c.name() in nomes]
            if not usar:
                out[grupo] = np.zeros(base.shape[:2], np.uint8)
                continue
            mapa.setLayers(usar + [c for c in neutra if c not in usar])
            out[grupo] = (np.abs(desenhar().astype(np.int16) - base).max(2) > 40).astype(np.uint8)
    finally:
        mapa.setLayers(todas)
        mapa.setKeepLayerSet(manter)
    return out
