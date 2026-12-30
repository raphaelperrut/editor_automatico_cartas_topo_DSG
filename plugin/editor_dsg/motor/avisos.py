# -*- coding: utf-8 -*-
"""O que a carta perde ou desenha errado e que a pessoa precisa saber na hora, na tela e no relatório."""
VAZIO = (9999, "9999")


def _feicoes(n):
    return "1 feição" if n == 1 else f"{n} feições"


def _rotulo(classe):
    return classe.replace(" -> ", " (sem lugar em ") + ")" if " -> " in classe else classe


def da_conversao(conv):
    """[textos] sobre feições da entrada que não chegaram à carta."""
    textos = [f"{_feicoes(n)} de {_rotulo(c)} fora da carta: sem correspondência na EDGV Topo 1.4"
              for c, n in sorted(conv.get("sem_classe", {}).items(), key=lambda x: -x[1])]
    obras = conv.get("obras_em_ponto", {})
    for classe, onde in obras.get("sem_via", {}).items():
        lugares = "; ".join(f"E {x} N {y}" for x, y in onde[:5]) + (f" e mais {len(onde) - 5}" if len(onde) > 5 else "")
        textos.append(f"{_feicoes(len(onde))} de {classe} fora da carta, porque a via (ou a drenagem) da obra não está nos vetores: {lugares}")
    return textos


def _vermelho(simbolo):
    c = simbolo.color()
    return c.red() >= 200 and c.green() <= 30 and c.blue() <= 45


def sem_simbolo(camadas):
    """Feições que caem na regra ELSE do estilo oficial, desenhadas em vermelho: falta um atributo que decide o símbolo."""
    from qgis.core import QgsExpressionContextUtils, QgsRenderContext, QgsRuleBasedRenderer

    achadas = []
    for c in camadas:
        r = c.renderer()
        if not isinstance(r, QgsRuleBasedRenderer):
            continue
        r = r.clone()
        # em algumas classes a regra ELSE é o símbolo comum, com outra cor; só a vermelha acusa a falta de atributo
        soltas = [(x.ruleKey(), {y.ruleKey() for y in x.parent().children() if y is not x and not y.isElse()})
                  for x in r.rootRule().descendants() if x.isElse() and x.active() and x.symbol() is not None and _vermelho(x.symbol())]
        if not soltas:
            continue
        ctx = QgsRenderContext()
        ctx.expressionContext().appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(c))
        r.startRender(ctx, c.fields())
        nomes = [f.name() for f in c.fields()]
        grupos = {}
        for f in c.getFeatures():
            ctx.expressionContext().setFeature(f)
            regras = set(r.legendKeysForFeature(f, ctx))
            if any(k in regras and not irmas & regras for k, irmas in soltas):
                vazios = tuple(n for n in nomes if f[n] in VAZIO and n != "observacao")
                p = f.geometry().pointOnSurface().asPoint()
                grupos.setdefault(vazios, []).append((round(p.x()), round(p.y())))
        r.stopRender(ctx)
        for vazios, onde in grupos.items():
            achadas.append({"classe": c.name(), "vazios": vazios, "n": len(onde), "onde": onde[:5]})
    return achadas


def do_simbolo(achadas):
    return [f"{_feicoes(a['n'])} de {a['classe']} em vermelho na carta, sem símbolo, por falta de atributo"
            + (f" (sem valor: {', '.join(a['vazios'])})" if a["vazios"] else "")
            + ": " + "; ".join(f"E {x} N {y}" for x, y in a["onde"]) + (" e outras" if a["n"] > len(a["onde"]) else "")
            for a in sorted(achadas, key=lambda a: -a["n"])]
