# -*- coding: utf-8 -*-
"""Texto que vai para a carta a partir do nome completo da feição.

As trocas saíram da comparação entre o nome nos vetores e o texto impresso nas
folhas de treino (560 pares). O arquivo regras_rotulo.json pode ser editado:
siglas de órgãos estaduais ficam em "siglas_por_uf" e só valem nas folhas daquele estado.
"""
import json
import os
import re

REGRAS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "regras_rotulo.json"), encoding="utf-8"))
_TROCAS = [(re.compile(a, re.I), b) for a, b in REGRAS["trocas"]]
_compilar = lambda pares: [(re.compile(r"^(?:" + a + r")$", re.I), b) for a, b in pares]  # noqa: E731
_SIGLAS = _compilar(REGRAS["siglas"])
_SIGLAS_UF = {uf: _compilar(pares) for uf, pares in REGRAS["siglas_por_uf"].items()}
_MIUDAS = {"de", "da", "do", "das", "dos", "e", "em", "à", "às", "a", "o", "as", "os", "ao", "aos", "na", "no", "nas", "nos", "para", "com", "por"}

# ficam como vieram: "Deus é Amor", "Boa Vista ou Pedra Redonda"
_NEUTRAS = {"é", "ou", "que", "não", "á", "sem", "sob", "sobre", "pelo", "pela", "entre"}


def caixa(palavras):
    """Nome próprio com inicial maiúscula ("Chac orla Dourada" sai "Chac Orla Dourada") e palavra de ligação minúscula."""
    saida = []
    for i, p in enumerate(palavras):
        if i and p.lower() in _MIUDAS and len(p) < 5:
            # letra isolada em maiúscula é parte do nome ("Quadra A"), não ligação
            p = p if len(p) == 1 and p.isupper() else p.lower()
        elif p[:1].islower() and p not in _NEUTRAS:
            p = p[0].upper() + p[1:]
        elif p[:1] in "(\"'" and p[1:2].islower() and p[1:].strip(")\"'").lower() not in _MIUDAS:
            p = p[0] + p[1].upper() + p[2:]
        saida.append(p)
    return saida


def nome_proprio(texto):
    """A mesma correção para os nomes que não passam por texto_da_carta (rio, ponte, praia)."""
    return " ".join(caixa(re.sub(r"[ \t]+", " ", str(texto)).strip().split(" ")))


def texto_da_carta(nome, tipo=None, classe="", municipio=None, uf=None):
    t = re.sub(r"\s+", " ", str(nome)).strip(" .")
    if not t:
        return ""
    if classe.startswith(("llp_localidade", "llp_limite", "elemnat_ilha")):
        return t.upper()
    base = re.split(r"\s+[-–]\s+(?!Museu)", t)[0] if len(t) > REGRAS["corta_complemento_acima_de"] else t
    # "Comunidade X - Paróquia Y": o nome principal é o da paróquia
    m = re.search(r"[-–]\s+(Par[oó]quia .+|F[oó]rum .+)$", t)
    if m:
        base = m.group(1)
    base = re.sub(r"^(Anexo \w+|Pol[ií]cia (Militar|Civil))\s+[-–]\s+(?=(Secretaria|Academia))", "", t if re.match(r"^(Anexo|Pol)", t) and
                  re.search(r"[-–] (Secretaria|Academia)", t) else base)
    lugares = "|".join(re.escape(x) for x in (municipio, uf) if x)
    curto = base
    if lugares:
        curto = re.sub(rf"\s+(?:do Estado|do Munic[ií]pio)?\s*(?:d[aeo]|no)\s+(?:{lugares})$", "", base, flags=re.I) or base
        curto = re.sub(r"\s+do (Estado|Munic[ií]pio)$", "", curto, flags=re.I)
    for exp, sigla in _SIGLAS + _SIGLAS_UF.get(uf, []):
        for cand in (curto, base):
            if exp.match(cand):
                return sigla
    t = base
    for exp, novo in _TROCAS:
        t = exp.sub(novo, t)
    if (len(t) > REGRAS["corta_lugar_acima_de"] or t.startswith("Hosp ")) and lugares:
        c = re.sub(rf"\s+(?:do Estado|do Munic[ií]pio)?\s*(?:d[aeo]|no)\s+(?:{lugares})$", "", t, flags=re.I)
        # "Univ Estadual do Tocantins" perde o sentido sem o lugar; "Clube de Palmas" também
        if len(c.split()) >= 3 or c.startswith("Hosp "):
            t = c
    ps = t.split(" ")
    return " ".join(caixa(ps)).strip(" .-–")


def quebrar(t, linhas):
    """Divide em linhas equilibradas, sem deixar palavra miúda no começo ou no fim fora de lugar."""
    ps = t.split(" ")
    if linhas == 1:
        return t
    if len(ps) < linhas:
        return None
    from itertools import combinations

    melhor = None
    for corte in combinations(range(1, len(ps)), linhas - 1):
        c = (0,) + corte + (len(ps),)
        ls = [" ".join(ps[a:b]) for a, b in zip(c, c[1:])]
        custo = max(map(len, ls)) + sum(2.0 for a in corte if ps[a - 1].lower() in _MIUDAS)
        if melhor is None or custo < melhor[0]:
            melhor = (custo, ls)
    return "\n".join(melhor[1])
