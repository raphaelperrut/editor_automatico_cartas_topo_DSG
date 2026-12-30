# -*- coding: utf-8 -*-
"""Obras que a generalização entrega como ponto (_P) e que a EDGV Topo 1.4 só guarda como linha.

Ponte, bueiro, vau, barragem, aterro e corte menores que o mínimo da escala chegam como ponto. Sem este passo eles
sumiam da carta. Cada ponto vira uma linha curta, do tamanho do símbolo, no rumo da via (ou atravessada nela, no caso
do bueiro; ou atravessada na drenagem, no caso da barragem fora de via). A posição é a do ponto, encostada no eixo da via.
Só usa GDAL.
"""
import math

from osgeo import ogr

LINHAS = {"infra_elemento_viario_p": "infra_elemento_viario_l", "infra_barragem_p": "infra_barragem_l",
          "infra_alteracao_fisiografica_antropica_p": "infra_alteracao_fisiografica_antropica_l"}
# classes 3.0 em ponto que o mapeamento oficial só conhece em linha, mas que a Topo 1.4 guarda também em ponto
PONTOS = {"LAZ_Pista_Competicao_P": "constr_ocupacao_solo_p"}
BUEIRO, FERROVIARIO = 501, 5
VAUS = (401, 402)
COMPRIMENTO = 1.5  # mm na carta; o mesmo mínimo das pontes em pontes.py
FOLGA_BUEIRO = 0.6  # mm que o símbolo do bueiro passa da via, somando os dois lados
ALCANCE = 1.0  # mm até a via (ou a drenagem) a que a obra pertence
VIZINHA = 1.0  # mm; duas obras iguais mais perto que isso viram uma só
ENCOSTA = 0.9  # mm; bueiro mais perto que isso de uma ponte, de um vau ou de uma barragem ficaria por baixo do símbolo


class _Linhas:
    """Trechos de linha das camadas dadas, com busca por proximidade."""

    def __init__(self, camadas, nomes, raio, serve=lambda f: True):
        self.raio, self.cel, self.seg = raio, {}, []
        for nome in nomes:
            lyr = camadas[nome][0]
            lyr.ResetReading()
            for f in lyr:
                if not serve(f):
                    continue
                g = f.GetGeometryRef()
                for i in range(g.GetGeometryCount()):
                    pts = g.GetGeometryRef(i).GetPoints() or []
                    self._guardar([p[:2] for p in pts], f if nome == "infra_via_deslocamento_l" else None)

    def _guardar(self, pts, via):
        r = self.raio
        for k in range(len(pts) - 1):
            (x0, y0), (x1, y1) = pts[k], pts[k + 1]
            n = len(self.seg)
            if pts[k] == pts[k + 1]:
                self.seg.append(None)
                continue
            self.seg.append((pts, k, via))
            for i in range(int((min(x0, x1) - r) // r), int((max(x0, x1) + r) // r) + 1):
                for j in range(int((min(y0, y1) - r) // r), int((max(y0, y1) + r) // r) + 1):
                    self.cel.setdefault((i, j), []).append(n)

    def perto(self, x, y):
        """(distância, ponto encostado, polilinha, trecho, via) da linha mais próxima, ou None."""
        melhor = None
        for n in self.cel.get((int(x // self.raio), int(y // self.raio)), ()):
            pts, k, via = self.seg[n]
            (x0, y0), (x1, y1) = pts[k], pts[k + 1]
            c2 = (x1 - x0) ** 2 + (y1 - y0) ** 2
            t = max(0, min(1, ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / c2)) if c2 else 0
            px, py = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
            d = math.hypot(px - x, py - y)
            if d <= self.raio and (melhor is None or d < melhor[0]):
                melhor = (d, (px, py), pts, k, via)
        return melhor


def _andar(pts, k, p, falta, passo):
    """Vértices do ponto p até 'falta' metros adiante (passo=1) ou atrás (passo=-1) pela polilinha."""
    saida, i, origem = [], k + 1 if passo == 1 else k, p
    while 0 <= i < len(pts):
        q = pts[i]
        d = math.hypot(q[0] - p[0], q[1] - p[1])
        if d >= falta > 0:
            t = falta / d
            return saida + [(p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))], 0
        saida, falta, p, i = saida + [q], falta - d, q, i + passo
    return [q for q in saida if q != origem], falta


def ao_longo(pts, k, p, comp):
    """Pedaço da polilinha com 'comp' metros, centrado em p. Onde o trecho da via acaba antes, segue reto."""
    frente, f = _andar(pts, k, p, comp / 2, 1)
    tras, t = _andar(pts, k, p, comp / 2, -1)
    geo = tras[::-1] + [p] + frente
    for falta, fim, antes in ((f, -1, -2), (t, 0, 1)):
        if falta > 0 and len(geo) > 1:
            (x0, y0), (x1, y1) = geo[antes], geo[fim]
            d = math.hypot(x1 - x0, y1 - y0)
            if d:
                novo = (x1 + (x1 - x0) / d * falta, y1 + (y1 - y0) / d * falta)
                geo = geo + [novo] if fim == -1 else [novo] + geo
    return geo


def _rumo(pts, k, p, comp):
    a = ao_longo(pts, k, p, comp)
    return math.atan2(a[-1][1] - a[0][1], a[-1][0] - a[0][0])


def _atravessada(pts, k, p, comp):
    r = _rumo(pts, k, p, comp) + math.pi / 2
    dx, dy = math.cos(r) * comp / 2, math.sin(r) * comp / 2
    return [(p[0] - dx, p[1] - dy), (p[0] + dx, p[1] + dy)]


def _largura(via):
    """Largura do símbolo da via, em mm; número de faixas ainda não preenchido conta como duas."""
    from pontes import largura_do_simbolo

    if via is None:
        return 0.5
    d = {c: via[c] for c in ("tipo", "revestimento", "situacao_fisica", "nr_faixas", "canteiro_divisorio", "trafego")}
    if str(d["nr_faixas"]) not in "12345678":
        d["nr_faixas"] = 2
    return largura_do_simbolo(d)


def linhas(pendentes, camadas, escala):
    """pendentes: [(classe 3.0, destino, feição sem geometria, x, y)]. Grava as linhas e devolve o que contar no relatório."""
    if not pendentes:
        return {}
    raio = ALCANCE * escala
    vias = _Linhas(camadas, ["infra_via_deslocamento_l"], raio)
    trilhos = _Linhas(camadas, ["infra_ferrovia_l"], raio)
    agua = _Linhas(camadas, ["elemnat_trecho_drenagem_l"], raio)
    rel = {"desenhadas": {}, "sem_via": {}, "juntas": {}, "sob_ponte": 0}
    # pontes, vaus e barragens que já vieram em linha também contam para não pôr um bueiro em cima
    travessias, postas = [], {}
    lyr = camadas["infra_elemento_viario_l"][0]
    lyr.ResetReading()
    for f in lyr:
        if f["tipo"] != BUEIRO:
            travessias.append(f.GetGeometryRef().Clone())
    lyr = camadas["infra_barragem_l"][0]
    lyr.ResetReading()
    for f in lyr:
        travessias.append(f.GetGeometryRef().Clone())
    lyr.ResetReading()
    ordem = sorted(pendentes, key=lambda p: (p[1] == "infra_elemento_viario_l" and p[2]["tipo"] == BUEIRO, not p[2]["nome"]))
    for classe, destino, nf, x, y in ordem:
        tipo = nf["tipo"]
        viario = destino == "infra_elemento_viario_l"
        primeiro, segundo = (trilhos, vias) if viario and nf["modal_uso"] == FERROVIARIO else (vias, trilhos)
        achado, na_agua = primeiro.perto(x, y) or segundo.perto(x, y), False
        if destino == "infra_barragem_l" and not (achado and achado[0] <= 0.5 * escala):
            achado, na_agua = agua.perto(x, y), True
        if destino == "infra_barragem_l" and achado and not na_agua:
            # via que morre na barragem não diz o rumo dela: vale a drenagem
            pontas = ao_longo(achado[2], achado[3], achado[1], COMPRIMENTO * escala)
            solta = any((vias.perto(*q) or trilhos.perto(*q) or (raio,))[0] > 0.2 * escala for q in (pontas[0], pontas[-1]))
            if solta and agua.perto(x, y):
                achado, na_agua = agua.perto(x, y), True
        if achado is None:
            rel["sem_via"].setdefault(classe, []).append([round(x), round(y)])
            continue
        _, p, pts, k, via = achado
        iguais = postas.setdefault((destino, tipo), [])
        if any(math.hypot(p[0] - a, p[1] - b) < VIZINHA * escala for a, b in iguais):
            rel["juntas"][classe] = rel["juntas"].get(classe, 0) + 1
            continue
        bueiro = viario and tipo == BUEIRO
        if bueiro:
            pt = ogr.CreateGeometryFromWkt(f"POINT ({p[0]} {p[1]})")
            if any(t.Distance(pt) < ENCOSTA * escala for t in travessias):
                rel["sob_ponte"] += 1
                continue
            geo = _atravessada(pts, k, p, (_largura(via) + FOLGA_BUEIRO) * escala)
            nf["config_comprimento_simb"] = 2
        elif na_agua:
            geo = _atravessada(pts, k, p, COMPRIMENTO * escala)
        else:
            geo = ao_longo(pts, k, p, COMPRIMENTO * escala)
        g, m = ogr.Geometry(ogr.wkbLineString), ogr.Geometry(ogr.wkbMultiLineString)
        for q in geo:
            g.AddPoint_2D(*q)
        m.AddGeometry(g)
        nf.SetGeometry(m)
        nf["observacao"] = "Recebida como ponto; a linha tem o tamanho do símbolo"
        camadas[destino][0].CreateFeature(nf)
        iguais.append(p)
        if viario and not bueiro or destino == "infra_barragem_l":
            travessias.append(m)
        rel["desenhadas"][classe] = rel["desenhadas"].get(classe, 0) + 1
    return rel
