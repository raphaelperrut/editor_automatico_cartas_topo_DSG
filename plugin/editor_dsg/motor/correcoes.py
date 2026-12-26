# -*- coding: utf-8 -*-
"""Correção dirigida: muda só o que foi apontado em uma carta já editada.

Trabalha no GeoPackage da carta, só com GDAL (não abre o QGIS), e guarda cada mudança em <INOM>_correcoes.json: o que a
pessoa pediu, a feição, o valor de antes e o de depois. Com isso a correção pode ser desfeita, e volta a ser aplicada
se a carta for editada de novo a partir dos vetores.
"""
import json
import math
import os
import re
import unicodedata

import numpy as np
from osgeo import gdal, ogr, osr

import posicao as ps
from textos import quebrar, texto_da_carta

AQUI = os.path.dirname(os.path.abspath(__file__))
PX = 300 / 25.4  # pixels por mm nas contas de texto (300 dpi)
IGNORADAS = ("aux_moldura_a", "edicao_grid_edicao_l", "cobter_vegetacao_a", "elemnat_curva_nivel_l", "llp_unidade_federacao_a")
# marcas criadas pelo editor, sem campo "visivel": esconder é apagar (o conteúdo fica guardado para desfazer)
MARCAS = ("edicao_simb_direcao_corrente_p", "edicao_simb_vegetacao_p", "edicao_simb_area_p", "edicao_simb_cota_mestra_l")
# o texto acompanha a geometria: mover o texto é mover a geometria
TEXTO_NA_GEOMETRIA = ("edicao_texto_generico_l", "edicao_simb_vegetacao_p", "edicao_grid_numerico_p", "edicao_identificador_trecho_rod_p",
                      "edicao_simb_cota_mestra_l")
ACOES = {
    "mover_nome": "leva o nome a outro lugar: dx_mm e dy_mm (leste e norte positivos), ou para=[E, N]; sem nada disso, procura um lugar livre",
    "ocultar_nome": "tira o nome da carta; o símbolo fica",
    "mostrar_nome": "põe o nome de uma feição que está sem nome; aceita texto e os mesmos campos de posição de mover_nome",
    "trocar_texto": "muda a grafia, a abreviação ou a quebra de linha: texto (use \\n para quebrar)",
    "tamanho_texto": "corpo da letra em pontos: valor (só rio, ilha, serra e área especial)",
    "ocultar_simbolo": "deixa de desenhar o símbolo e o nome dele",
    "mostrar_simbolo": "volta a desenhar um símbolo escondido",
    "mover_simbolo": "desloca o símbolo na carta: dx_mm e dy_mm, até o limite da escala",
    "girar_simbolo": "ângulo do símbolo em graus: valor",
}


class ErroDeCorrecao(Exception):
    """Pedido que não dá para atender; a mensagem vai para a pessoa."""


def chave(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


def limites(escala):
    d = json.load(open(os.path.join(AQUI, "limites.json"), encoding="utf-8"))
    return d[str(escala)]


class Carta:
    """Uma carta editada: o GeoPackage, o TIFF e o registro de correções."""

    def __init__(self, gpkg, escala, tif=None, gravar=False):
        self.gpkg, self.escala, self.tif = gpkg, escala, tif if tif and os.path.exists(tif) else None
        self._textos = None
        self.arquivo = gpkg[:-5] + "_correcoes.json"
        gdal.UseExceptions()
        try:
            self.ds = gdal.OpenEx(gpkg, gdal.OF_VECTOR | (gdal.OF_UPDATE if gravar else 0))
        except RuntimeError as e:
            raise ErroDeCorrecao(f"não consegui abrir {gpkg}. Se as camadas dele estiverem em um projeto do QGIS, remova-as ({e})")
        self.srs = self.ds.GetLayerByName("aux_moldura_a").GetSpatialRef()
        self.registro = json.load(open(self.arquivo, encoding="utf-8")) if os.path.exists(self.arquivo) else {"correcoes": []}

    def fechar(self):
        self.ds = None

    def salvar_registro(self):
        with open(self.arquivo + ".novo", "w", encoding="utf-8") as a:
            json.dump(self.registro, a, ensure_ascii=False, indent=1)
        os.replace(self.arquivo + ".novo", self.arquivo)

    # ---------- leitura
    def geometria(self, r):
        f = self.ds.GetLayerByName(r["classe"]).GetFeature(r["fid"])  # a geometria morre com a feição: devolve uma cópia
        return f.GetGeometryRef().Clone()

    def textos(self):
        """Os nomes que estão na carta, com o retângulo de cada um."""
        if self._textos is None:
            self._textos = {}
            for r in self.feicoes():
                self._anotar(r)
        return self._textos

    def _anotar(self, r):
        k = r["classe"], r["fid"]
        self._textos.pop(k, None)
        if not r["texto_em"] or not r["visivel"]:
            return
        if r["classe"] in TEXTO_NA_GEOMETRIA:
            m = (3.5 if r["classe"] == "edicao_grid_numerico_p" else 2.5) * self.escala
            x, y = r["texto_em"]
            self._textos[k] = (x - m, y - m * 0.7, x + m, y + m * 0.7)
        else:
            self._textos[k] = self.caixa(r, r["texto"], *r["texto_em"])

    def _linha(self, lyr, f):
        campos = {d.name for d in lyr.schema}
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            return None

        def v(c):
            return f[c] if c in campos else None

        # em linha e área, o ponto de referência fica sobre a própria feição
        p = g.PointOnSurface() if g.GetDimension() == 2 else _meio(g) if g.GetDimension() == 1 else g.Centroid()
        texto = v("texto_edicao")
        if lyr.GetName() == "elemnat_ponto_cotado_p":
            texto = str(int(round(f["cota"])))
        elif lyr.GetName() == "edicao_grid_numerico_p":
            texto = f["numero"]
        elif lyr.GetName() == "edicao_identificador_trecho_rod_p":
            texto = f["sigla"]
        lx, ly = v("label_x"), v("label_y")
        na_geometria = lyr.GetName() in TEXTO_NA_GEOMETRIA
        return {"classe": lyr.GetName(), "fid": f.GetFID(), "nome": v("nome"), "tipo": v("tipo"), "texto": texto or None,
                "onde": [round(p.GetX(), 1), round(p.GetY(), 1)],
                "texto_em": [round(p.GetX(), 1), round(p.GetY(), 1)] if na_geometria and texto else
                [round(lx, 1), round(ly, 1)] if texto and lx is not None and ly is not None else None,
                "visivel": v("visivel") != 2}

    def feicoes(self, classe=None, area=None):
        for i in range(self.ds.GetLayerCount()):
            lyr = self.ds.GetLayer(i)
            if lyr.GetName() in IGNORADAS or (classe and lyr.GetName() != classe) or not lyr.GetGeometryColumn():
                continue
            lyr.ResetReading()
            lyr.SetSpatialFilter(None)
            if area:
                lyr.SetSpatialFilterRect(*area)
            for f in lyr:
                linha = self._linha(lyr, f)
                if linha:
                    yield linha
            lyr.SetSpatialFilter(None)

    def consultar(self, texto=None, em=None, raio_mm=10, classe=None, maximo=40):
        """Feições pelo nome ou perto de um lugar, da mais próxima para a mais distante."""
        em = self.lugar(em) if em else None
        raio = raio_mm * self.escala
        alvo, achadas = chave(texto) if texto else None, []
        for r in self.feicoes(classe):
            d = None
            if alvo is not None and not any(alvo in chave(r[c]) for c in ("nome", "texto") if r[c]):
                continue
            if em:
                d = min(math.dist(em, p) for p in (r["onde"], r["texto_em"]) if p)
                if d > raio and r["classe"][-2:] in ("_l", "_a"):
                    pt = ogr.Geometry(ogr.wkbPoint)
                    pt.AddPoint_2D(*em)
                    d = min(d, self.geometria(r).Distance(pt))
                if d > raio:
                    continue
                r["distancia_mm"] = round(d / self.escala, 1)
            achadas.append(r)
        achadas.sort(key=lambda r: r.get("distancia_mm", 0))
        return achadas[:maximo], len(achadas)

    def lugar(self, em):
        """Aceita [E, N] em UTM ou [longitude, latitude] em graus."""
        x, y = float(em[0]), float(em[1])
        if abs(x) <= 180 and abs(y) <= 90:
            geo = osr.SpatialReference()
            geo.ImportFromEPSG(4674)
            geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            utm = self.srs.Clone()
            utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            x, y, _ = osr.CoordinateTransformation(geo, utm).TransformPoint(x, y)
        return x, y

    def alvo(self, c):
        """A feição de uma correção: por classe e fid, ou pelo nome, com `perto` para desempatar."""
        a = c.get("alvo") or {}
        if a.get("classe") and a.get("fid") is not None:
            lyr = self.ds.GetLayerByName(a["classe"]) if a["classe"] not in IGNORADAS else None
            f = lyr.GetFeature(int(a["fid"])) if lyr is not None else None
            if f is None:
                raise ErroDeCorrecao(f"não há feição {a['fid']} em {a['classe']}")
            r = self._linha(lyr, f)
            if a.get("nome") and chave(a["nome"]) not in {chave(r[k]) for k in ("nome", "texto") if r[k]}:
                raise ErroDeCorrecao(f"a feição {a['fid']} de {a['classe']} é \"{r['nome'] or r['texto']}\", e não \"{a['nome']}\"; consulte de novo")
            return r
        if not a.get("nome"):
            raise ErroDeCorrecao("diga a feição: classe e fid (da consulta) ou o nome")
        n = chave(a["nome"])
        iguais = [r for r in self.feicoes(a.get("classe")) if n in {chave(r[k]) for k in ("nome", "texto") if r[k]}]
        # nome igual em pedaços: o que está escrito na carta vem primeiro
        if c.get("acao") in ("mover_nome", "ocultar_nome", "trocar_texto", "tamanho_texto"):
            iguais = [r for r in iguais if r["texto"]] or iguais
        if a.get("perto") and iguais:
            e = self.lugar(a["perto"])
            iguais.sort(key=lambda r: min(math.dist(e, p) for p in (r["onde"], r["texto_em"]) if p))
            iguais = iguais[:1]
        if not iguais:
            raise ErroDeCorrecao(f"nenhuma feição se chama \"{a['nome']}\"; consulte por parte do nome")
        if len(iguais) > 1:
            raise ErroDeCorrecao(f"há {len(iguais)} feições com o nome \"{a['nome']}\"; escolha por classe e fid: " +
                                 "; ".join(f"{r['classe']} {r['fid']} em {r['onde']}" for r in iguais[:8]))
        return iguais[0]

    # ---------- texto e lugar livre
    def _fonte(self, r):
        if r["classe"] == "llp_localidade_p" and r["tipo"] in (1, 2, 3):
            return ps.fonte("CondensedBold", 10)
        leve = ps.grupo(r["classe"], r["tipo"]) in ("rural", "local")
        return ps.fonte("CondensedLight" if leve else "Condensed")

    def caixa(self, r, texto, x, y):
        """Retângulo do texto em UTM (oeste, sul, leste, norte). A âncora é o canto de baixo à esquerda, com qualquer justificativa."""
        w, h = ps.medir(texto, self._fonte(r))
        w, h = w / PX * self.escala, h / PX * self.escala
        y0 = y + 0.4 * self.escala
        return x, y0, x + w, y0 + h

    def _janela(self, x0, y0, x1, y1):
        """Recorte da carta já desenhada: (imagem, função de UTM para pixel, pixels por mm)."""
        ds = gdal.Open(self.tif)
        g = ds.GetGeoTransform()
        a, b = self.srs.Clone(), ds.GetSpatialRef().Clone()
        for s in (a, b):
            s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        tr = osr.CoordinateTransformation(a, b)

        def bruto(x, y):
            u, v, _ = tr.TransformPoint(x, y)
            return (u - g[0]) / g[1], (v - g[3]) / g[5]

        q = [bruto(x, y) for x in (x0, x1) for y in (y0, y1)]
        c0, r0 = max(0, int(min(p[0] for p in q))), max(0, int(min(p[1] for p in q)))
        c1, r1 = min(ds.RasterXSize, int(max(p[0] for p in q)) + 1), min(ds.RasterYSize, int(max(p[1] for p in q)) + 1)
        if c1 <= c0 or r1 <= r0:
            raise ErroDeCorrecao("esse lugar está fora da carta")
        img = np.moveaxis(ds.ReadAsArray(c0, r0, c1 - c0, r1 - r0)[:3], 0, 2)
        (ax, ay), (bx, _) = bruto(x0, y0), bruto(x0 + 10 * self.escala, y0)
        return img, lambda x, y: tuple(np.subtract(bruto(x, y), (c0, r0))), abs(bx - ax) / 10

    def _outros_textos(self, area, menos):
        return [c for k, c in self.textos().items() if k != menos and c[0] < area[2] and c[2] > area[0] and c[1] < area[3] and c[3] > area[1]]

    def achar_lugar(self, r, texto, fixo=False):
        """Melhor lugar para o nome perto da feição, lendo a carta já desenhada. `fixo` mantém a quebra de linha.

        Devolve (texto, x, y, justificativa)."""
        if not self.tif:
            raise ErroDeCorrecao("sem o TIFF da carta não dá para procurar lugar livre; diga dx_mm e dy_mm ou para")
        e, lim = self.escala, limites(self.escala)["nome_max_mm"]
        g = self.geometria(r)
        X0, X1, Y0, Y1 = g.GetEnvelope() if g.GetDimension() == 2 and _menor(g.GetEnvelope(), 15 * e) else (r["onde"][0], r["onde"][0], r["onde"][1], r["onde"][1])
        m = 1.0 * e  # meia largura do símbolo de ponto
        X0, X1, Y0, Y1 = X0 - m, X1 + m, Y0 - m, Y1 + m
        blocos = [texto] if fixo or "\n" in texto else [t for t in (quebrar(texto, n) for n in (1, 2, 3)) if t]
        sobra = max(self.caixa(r, t, 0, 0)[2] for t in blocos) + (lim + 3) * e
        area = (X0 - sobra, Y0 - sobra, X1 + sobra, Y1 + sobra)
        img, px, ppm = self._janela(*area)
        # o próprio nome, que vai sair dali, não conta como obstáculo
        meu = None
        if r["texto"] and r["texto_em"] and r["classe"] not in TEXTO_NA_GEOMETRIA:
            meu = self.caixa(r, r["texto"], *r["texto_em"])
        img = img.copy()
        if meu:
            (a, d), (c, b) = px(meu[0] - .5 * e, meu[1] - .5 * e), px(meu[2] + .5 * e, meu[3] + .5 * e)
            jan = np.s_[max(0, int(b)):max(0, int(d)), max(0, int(a)):max(0, int(c))]
            img[jan] = 255
        fundo = ps.fundo_de(img)
        outros = self._outros_textos(area, (r["classe"], r["fid"]))
        agua_livre = r["classe"].startswith(("infra_elemento_viario", "elemnat_ilha", "elemnat_toponimo", "cobter_massa"))
        melhor = None
        for t in blocos:
            bx = self.caixa(r, t, 0, 0)
            w, h = bx[2] - bx[0], bx[3] - bx[1]
            for just in (1, 3, 2):
                for d in np.arange(0.3, lim + 0.01, 0.5):
                    k = d * e
                    if just == 2:
                        pos = [((X0 + X1 - w) / 2 + s * e, y) for y in (Y1 + k, Y0 - k - h) for s in np.arange(-4, 4.1, 1)]
                    else:
                        x = X1 + k if just == 1 else X0 - k - w
                        pos = [(x, y) for y in np.arange(Y0 - h, Y1 + 0.1, 0.5 * e)]
                    for x, y0 in pos:
                        y = y0 - 0.4 * e
                        c = self.caixa(r, t, x, y)
                        if any(c[0] < o[2] and c[2] > o[0] and c[1] < o[3] and c[3] > o[1] for o in outros):
                            continue
                        (a, base), (b, topo) = px(c[0], c[1]), px(c[2], c[3])
                        ar = max(1.0, (b - a) * (base - topo))
                        v = {n: ps.soma(ii, *(np.array([q]) for q in (a, topo, b, base)))[0] / ar for n, ii in fundo.items()}
                        nota = 40 * v["cheio"] + 25 * v["energia"] + (0 if agua_livre else 15 * v["agua"]) + 4 * v["linha"] + 1.5 * v["curva"] \
                            + 0.12 * d + 0.05 * (just == 2) + 0.05 * t.count("\n")
                        if melhor is None or nota < melhor[0]:
                            melhor = nota, t, x, y, just, v
        if melhor is None or 40 * melhor[5]["cheio"] + 25 * melhor[5]["energia"] > 1.0:
            raise ErroDeCorrecao(f"não há lugar livre a até {lim} mm da feição. Diga o lugar em para ou dx_mm e dy_mm, ou oculte outro nome")
        return melhor[1:5]

    def _avisos(self, r, texto, x, y):
        """O que o nome passa a cobrir no lugar novo."""
        c, av = self.caixa(r, texto, x, y), []
        area = tuple(v + s * 30 * self.escala for v, s in zip(c, (-1, -1, 1, 1)))
        if any(c[0] < o[2] and c[2] > o[0] and c[1] < o[3] and c[3] > o[1] for o in self._outros_textos(area, (r["classe"], r["fid"]))):
            av.append("o nome encosta em outro texto")
        f = self.geometria(r)
        ret = ogr.CreateGeometryFromWkt("POLYGON(({0} {1},{2} {1},{2} {3},{0} {3},{0} {1}))".format(*c))
        d, lim = f.Distance(ret) / self.escala, limites(self.escala)["nome_max_mm"]
        if d > lim + 1.0:
            av.append(f"o nome fica a {d:.1f} mm da feição; o limite do editor nesta escala é {lim} mm")
        return av

    # ---------- escrita
    def corrigir(self, pedidos):
        """Aplica uma lista de correções. Tudo ou nada: se uma não puder ser feita, nenhuma é gravada."""
        if not isinstance(pedidos, list) or not pedidos:
            raise ErroDeCorrecao("envie uma lista com pelo menos uma correção")
        num = max([c["id"] for c in self.registro["correcoes"]] or [0])
        feitas, erros = [], []
        self.ds.StartTransaction()
        try:
            for n, c in enumerate(pedidos, 1):
                try:
                    feitas.append({"id": num + n, "pedido": c.get("pedido", ""), **self._uma(c)})
                except ErroDeCorrecao as e:
                    erros.append(f"correção {n} ({c.get('acao')}): {e}")
                except (TypeError, ValueError, KeyError, IndexError) as e:
                    erros.append(f"correção {n} ({c.get('acao') if isinstance(c, dict) else c}): campo faltando ou inválido ({e})")
            if erros:
                raise ErroDeCorrecao("nada foi gravado. " + " | ".join(erros))
            self.ds.CommitTransaction()
        except BaseException:
            self.ds.RollbackTransaction()
            self._textos = None
            raise
        self.registro["correcoes"] += feitas
        self.salvar_registro()
        return feitas

    def _uma(self, c):
        acao = c.get("acao")
        if acao not in ACOES:
            raise ErroDeCorrecao(f"ação desconhecida; use uma destas: {', '.join(ACOES)}")
        r = self.alvo(c)
        lyr = self.ds.GetLayerByName(r["classe"])
        f = lyr.GetFeature(r["fid"])
        campos = {d.name for d in lyr.schema}
        muda, geom, avisos = {}, None, []
        e, lim = self.escala, limites(self.escala)

        def exige(campo, frase):
            if campo not in campos:
                raise ErroDeCorrecao(f"{frase} em {r['classe']}")

        desl = None
        if c.get("dx_mm") is not None or c.get("dy_mm") is not None:
            desl = float(c.get("dx_mm") or 0) * e, float(c.get("dy_mm") or 0) * e
        if acao in ("mover_nome", "mostrar_nome", "trocar_texto"):
            texto = c.get("texto", "").replace("\\n", "\n").strip() or r["texto"]
            cota = r["classe"] == "elemnat_ponto_cotado_p"
            if acao == "mostrar_nome":
                if r["texto"] and r["visivel"]:
                    raise ErroDeCorrecao(f"\"{r['texto']}\" já está na carta")
                if not r["visivel"]:
                    muda["visivel"] = 1
                if not texto and not r["nome"]:
                    raise ErroDeCorrecao("a feição não tem nome no vetor; diga o texto")
                texto = texto or texto_da_carta(r["nome"], r["tipo"], r["classe"])
            elif not r["texto"]:
                raise ErroDeCorrecao("a feição não tem nome na carta; use mostrar_nome")
            if acao == "trocar_texto" and not c.get("texto", "").strip():
                raise ErroDeCorrecao("diga o texto novo")
            if c.get("texto") and cota or (c.get("texto") and "texto_edicao" not in campos):
                raise ErroDeCorrecao("esse número vem do vetor; corrija no vetor")
            if r["classe"] in TEXTO_NA_GEOMETRIA:
                if texto != r["texto"]:
                    muda["texto_edicao"] = texto
                if acao == "mover_nome":
                    if c.get("para"):
                        x, y = self.lugar(c["para"])
                        desl = x - r["onde"][0], y - r["onde"][1]
                    if desl is None:
                        raise ErroDeCorrecao("para este texto, diga dx_mm e dy_mm ou para")
                    if r["classe"] == "edicao_grid_numerico_p":  # o número da grade só corre sobre a própria linha
                        desl = (desl[0], 0) if f["direcao"] == "E" else (0, desl[1])
                    geom = _transladar(f.GetGeometryRef(), *desl)
            else:
                exige("label_x", "o editor não posiciona nome")
                just = f["justificativa_txt"] if "justificativa_txt" in campos and f["justificativa_txt"] else 2
                x, y = r["texto_em"] or r["onde"]
                if c.get("para"):
                    x, y = self.lugar(c["para"])
                    y -= 0.4 * e
                elif desl:
                    x, y = x + desl[0], y + desl[1]
                elif acao != "trocar_texto":
                    if cota:
                        raise ErroDeCorrecao("para cota, diga dx_mm e dy_mm")
                    texto, x, y, just = self.achar_lugar(r, texto.replace("\n", " ") if not c.get("texto") else texto, bool(c.get("texto")))
                if not cota:
                    muda["texto_edicao"] = texto
                    if "justificativa_txt" in campos:
                        muda["justificativa_txt"] = int(just)
                muda.update(label_x=float(x), label_y=float(y))
                if acao == "trocar_texto" and not cota and r["texto"] and not desl and not c.get("para"):
                    # o lado encostado na feição fica onde está; o que encolhe ou cresce é o outro
                    a, n = self.caixa(r, r["texto"], x, y), self.caixa(r, texto, x, y)
                    fx = r["onde"][0]
                    encosto = 1.0 if fx > a[2] else 0.0 if fx < a[0] else {3: 1.0, 2: 0.5}.get(int(just), 0.0)
                    x += encosto * ((a[2] - a[0]) - (n[2] - n[0]))
                    if r["onde"][1] > a[3]:  # nome abaixo da feição: vale a borda de cima
                        y += (a[3] - a[1]) - (n[3] - n[1])
                    muda.update(label_x=float(x), label_y=float(y))
                avisos = [] if cota else self._avisos(r, texto, x, y)
        elif acao == "ocultar_nome":
            if not r["texto"]:
                raise ErroDeCorrecao("a feição já está sem nome na carta")
            if r["classe"] == "edicao_simb_vegetacao_p" or r["classe"] == "edicao_simb_cota_mestra_l":
                return self._apagar(r, lyr, f, acao)
            if r["classe"] in ("elemnat_ponto_cotado_p", "edicao_grid_numerico_p", "edicao_identificador_trecho_rod_p"):
                raise ErroDeCorrecao("aqui o texto é o próprio símbolo; use ocultar_simbolo" if "visivel" in campos else "o número da grade não sai da carta; mova-o")
            exige("texto_edicao", "não há nome")
            muda["texto_edicao"] = None
        elif acao == "tamanho_texto":
            exige("tamanho_txt", "o corpo da letra é fixo pela ET-RDG")
            muda["tamanho_txt"] = float(c["valor"])
        elif acao in ("ocultar_simbolo", "mostrar_simbolo"):
            if r["classe"] in MARCAS and acao == "ocultar_simbolo":
                return self._apagar(r, lyr, f, acao)
            exige("visivel", "não dá para esconder uma feição")
            novo = 2 if acao == "ocultar_simbolo" else 1
            if (f["visivel"] == 2) == (novo == 2):
                raise ErroDeCorrecao("o símbolo já está " + ("escondido" if novo == 2 else "visível"))
            muda["visivel"] = novo
        elif acao == "mover_simbolo":
            if f.GetGeometryRef().GetDimension() != 0:
                raise ErroDeCorrecao("só símbolo de ponto se desloca na carta; linha e área se corrigem no vetor")
            if desl is None:
                raise ErroDeCorrecao("diga dx_mm e dy_mm")
            d = math.hypot(*desl) / e
            if d > lim["simbolo_max_mm"] + 1e-9 and r["classe"] not in MARCAS and not c.get("acima_do_limite"):
                raise ErroDeCorrecao(f"deslocar {d:.2f} mm passa do limite de {lim['simbolo_max_mm']} mm desta escala. Se a pessoa autorizar, "
                                     "repita com acima_do_limite=true")
            geom = _transladar(f.GetGeometryRef(), *desl)
        elif acao == "girar_simbolo":
            exige("simb_rot", "o símbolo não gira")
            muda["simb_rot"] = float(c["valor"]) % 360
        antes = {k: f[k] for k in muda}
        saida = {"acao": acao, "alvo": {"classe": r["classe"], "fid": r["fid"], "nome": r["nome"], "texto": r["texto"], "onde": r["onde"]},
                 "antes": antes, "depois": muda}
        if geom is not None:
            saida["geom_antes"], saida["geom_depois"] = f.GetGeometryRef().ExportToWkt(), geom.ExportToWkt()
        self._gravar(lyr, f, muda, geom)
        novo = self._linha(lyr, lyr.GetFeature(r["fid"]))
        if self._textos is not None:
            self._anotar(novo)
        # onde olhar na conferência: o lugar de antes, o de agora e a feição
        saida["olhar"] = [p for p in (r["texto_em"], novo["texto_em"], r["onde"], novo["onde"]) if p]
        if avisos:
            saida["avisos"] = avisos
        return saida

    def _apagar(self, r, lyr, f, acao):
        saida = {"acao": acao, "alvo": {"classe": r["classe"], "fid": r["fid"], "nome": r["nome"], "texto": r["texto"], "onde": r["onde"]},
                 "antes": {d.name: f[d.name] for d in lyr.schema}, "depois": None, "geom_antes": f.GetGeometryRef().ExportToWkt(), "olhar": [r["onde"]]}
        lyr.DeleteFeature(r["fid"])
        if self._textos is not None:
            self._textos.pop((r["classe"], r["fid"]), None)
        return saida

    @staticmethod
    def _gravar(lyr, f, muda, geom=None):
        for k, v in muda.items():
            f.SetFieldNull(k) if v is None else f.SetField(k, v)
        if geom is not None:
            f.SetGeometry(geom)
        if lyr.SetFeature(f) != 0:
            raise ErroDeCorrecao(f"o GeoPackage não aceitou a mudança em {lyr.GetName()}")

    def desfazer(self, ids=None):
        """Volta ao valor de antes, da mais nova para a mais antiga. Sem ids, desfaz a última."""
        todas = self.registro["correcoes"]
        ids = {int(i) for i in ids} if ids else {todas[-1]["id"]} if todas else set()
        alvo = [c for c in todas if c["id"] in ids]
        if not alvo or len(alvo) < len(ids):
            raise ErroDeCorrecao("não há correção com esse número; as gravadas são " + (", ".join(str(c["id"]) for c in todas) or "nenhuma"))
        for c in alvo:
            depois = [d["id"] for d in todas if d["id"] > c["id"] and d["id"] not in ids and
                      (d["alvo"]["classe"], d["alvo"]["fid"]) == (c["alvo"]["classe"], c["alvo"]["fid"])]
            if depois:
                raise ErroDeCorrecao(f"a correção {c['id']} foi seguida de outra na mesma feição ({depois}); desfaça as duas")
        self.ds.StartTransaction()
        try:
            for c in reversed(alvo):
                if c.get("perdida"):  # não chegou a ser refeita na última edição: só sai do registro
                    continue
                lyr = self.ds.GetLayerByName(c["alvo"]["classe"])
                geom = ogr.CreateGeometryFromWkt(c["geom_antes"]) if c.get("geom_antes") else None
                if c["depois"] is None:
                    f = ogr.Feature(lyr.GetLayerDefn())
                    for k, v in c["antes"].items():
                        if v is not None:
                            f.SetField(k, v)
                    f.SetGeometry(geom)
                    f.SetFID(c["alvo"]["fid"])
                    lyr.CreateFeature(f)
                else:
                    f = lyr.GetFeature(c["alvo"]["fid"])
                    if f is None:
                        raise ErroDeCorrecao(f"a feição da correção {c['id']} não está mais no GeoPackage")
                    self._gravar(lyr, f, c["antes"], geom)
            self.ds.CommitTransaction()
        except BaseException:
            self.ds.RollbackTransaction()
            self._textos = None
            raise
        self._textos = None
        self.registro["correcoes"] = [c for c in todas if c["id"] not in ids]
        self.salvar_registro()
        return alvo

    def reaplicar(self):
        """Depois de editar de novo a partir dos vetores: acha cada feição pelo nome e lugar e repete a correção.

        Devolve (quantas foram refeitas, [as que não acharam a feição], [as que agora encostam em outro nome])."""
        feitas, perdidas, conferir = 0, [], []
        self.ds.StartTransaction()
        for c in self.registro["correcoes"]:
            a = c["alvo"]
            lyr = self.ds.GetLayerByName(a["classe"])
            tol = (5 if a["nome"] else 1) * self.escala
            nomes = {chave(a[k]) for k in ("nome", "texto") if a.get(k)}
            cand = [(math.dist(a["onde"], r["onde"]), r["fid"]) for r in self.feicoes(a["classe"])
                    if not nomes or nomes & {chave(r[k]) for k in ("nome", "texto") if r[k]}]
            if not cand or min(cand)[0] > tol:
                c["perdida"] = True
                perdidas.append(c)
                continue
            c.pop("perdida", None)
            f = lyr.GetFeature(min(cand)[1])
            a["fid"] = f.GetFID()
            if c["depois"] is None:
                c["antes"], c["geom_antes"] = {d.name: f[d.name] for d in lyr.schema}, f.GetGeometryRef().ExportToWkt()
                lyr.DeleteFeature(a["fid"])
            else:
                geom = ogr.CreateGeometryFromWkt(c["geom_depois"]) if c.get("geom_depois") else None
                c["antes"] = {k: f[k] for k in c["depois"]}
                if geom is not None:
                    c["geom_antes"] = f.GetGeometryRef().ExportToWkt()
                self._gravar(lyr, f, c["depois"], geom)
            feitas += 1
        self.ds.CommitTransaction()
        self._textos = None
        # os outros nomes foram escolhidos de novo e podem ter caído onde a correção pôs o dela
        for c in self.registro["correcoes"]:
            d = c["depois"] or {}
            if c.get("perdida") or d.get("label_x") is None or not d.get("texto_edicao"):
                continue
            c["avisos"] = self._avisos({**c["alvo"], "tipo": self._tipo(c["alvo"])}, d["texto_edicao"], d["label_x"], d["label_y"])
            if any("outro texto" in a for a in c["avisos"]):
                conferir.append(c)
        self.salvar_registro()
        return feitas, perdidas, conferir

    def _tipo(self, a):
        f = self.ds.GetLayerByName(a["classe"]).GetFeature(a["fid"])
        return f["tipo"] if f.GetFieldIndex("tipo") >= 0 else None

    # ---------- imagem
    def no_quadro(self, ponto):
        """O ponto está dentro da moldura, e não na margem com tabelas e legenda?"""
        lyr = self.ds.GetLayerByName("aux_moldura_a")
        p = ogr.CreateGeometryFromWkt("POINT ({} {})".format(*ponto))
        return lyr is None or not lyr.GetFeatureCount() or any(f.GetGeometryRef().Contains(p) for f in lyr)

    def recorte(self, em, lado_mm=40, tif=None):
        x, y = self.lugar(em)
        m = lado_mm / 2 * self.escala
        guarda, self.tif = self.tif, tif or self.tif
        try:
            if not self.tif:
                raise ErroDeCorrecao("a carta ainda não tem TIFF; redesenhe")
            return self._janela(x - m, y - m, x + m, y + m)[0]
        finally:
            self.tif = guarda


def _menor(env, m):
    return env[1] - env[0] < m and env[3] - env[2] < m


def _meio(g):
    partes = [g.GetGeometryRef(i) for i in range(g.GetGeometryCount())] or [g]
    p = max(partes, key=lambda q: q.Length())
    return p.Value(p.Length() / 2) or p.Centroid()


def _transladar(g, dx, dy):
    n = g.Clone()

    def anda(q):
        for i in range(q.GetGeometryCount()):
            anda(q.GetGeometryRef(i))
        if not q.GetGeometryCount():
            for i in range(q.GetPointCount()):
                q.SetPoint_2D(i, q.GetX(i) + dx, q.GetY(i) + dy)

    anda(n)
    return n


def comparar(antes, depois, pontos, escala, srs, folga_mm=14):
    """Pixels que mudaram entre dois TIFFs da mesma carta, fora do entorno dos pontos corrigidos.

    Devolve None se os tamanhos diferem, ou a lista de lugares [E, N] onde algo mais mudou."""
    a, b = gdal.Open(antes), gdal.Open(depois)
    if (a.RasterXSize, a.RasterYSize) != (b.RasterXSize, b.RasterYSize):
        return None
    H, W, q = a.RasterYSize, a.RasterXSize, 64
    quadros = np.zeros((H // q + 1, W // q + 1), np.int32)
    for y in range(0, H, q * 8):  # em faixas, para não encher a memória
        n = min(q * 8, H - y)
        d = np.abs(a.ReadAsArray(0, y, W, n)[:3].astype(np.int16) - b.ReadAsArray(0, y, W, n)[:3]).max(0) > 90
        for k in range(0, n, q):
            s = np.add.reduceat(d[k:k + q].sum(0), np.arange(0, W, q))
            quadros[(y + k) // q, :len(s)] += s
    g, geo, utm = a.GetGeoTransform(), a.GetSpatialRef().Clone(), srs.Clone()
    for s in (geo, utm):
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr, fora = osr.CoordinateTransformation(geo, utm), []
    for r, c in zip(*np.nonzero(quadros > 12)):
        x, y, _ = tr.TransformPoint(g[0] + g[1] * (c + .5) * q, g[3] + g[5] * (r + .5) * q)
        if not any(abs(x - p[0]) < folga_mm * escala and abs(y - p[1]) < folga_mm * escala for p in pontos):
            fora.append([round(x), round(y)])
    return fora
