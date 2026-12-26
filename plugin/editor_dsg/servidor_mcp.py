# -*- coding: utf-8 -*-
"""Servidor MCP do editor de cartas, por entrada e saída padrão. Só usa a biblioteca padrão e o que vem com o QGIS.

Uso (o cliente de IA é que chama): python-qgis.bat servidor_mcp.py --pasta "E:\\cartas"

Só trabalha dentro das pastas dadas em --pasta (pode repetir). Não abre porta de rede.
"""
import argparse
import base64
import json
import os
import sys

saida = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
os.dup2(2, 1)  # o que alguma biblioteca escrever na tela não pode cair no meio do protocolo

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import agente  # noqa: E402

VERSOES = ("2025-06-18", "2025-03-26", "2024-11-05")
_T, _N = {"type": "string"}, {"type": "number"}
_PONTO = {"type": "array", "items": _N, "minItems": 2, "maxItems": 2, "description": "[E, N] em UTM ou [longitude, latitude] em graus"}
_CARTA = {**_T, "description": "INOM (SC-22-Z-B-III-1), MI (1644-1), nome da carta ou caminho do .gpkg"}
_CORRECAO = {
    "type": "object", "required": ["acao", "alvo"],
    "properties": {
        "acao": {**_T, "enum": list(agente.cor.ACOES), "description": "; ".join(f"{k}: {v}" for k, v in agente.cor.ACOES.items())},
        "alvo": {"type": "object", "description": "classe e fid, como vieram de consultar (junte o nome, para conferir); ou só o nome, com perto para desempatar",
                 "properties": {"classe": _T, "fid": {"type": "integer"}, "nome": _T, "perto": _PONTO}},
        "pedido": {**_T, "description": "o que a pessoa pediu, nas palavras dela"},
        "texto": _T, "dx_mm": {**_N, "description": "mm na carta, leste positivo"}, "dy_mm": {**_N, "description": "mm na carta, norte positivo"},
        "para": {**_PONTO, "description": "canto de baixo à esquerda do nome: [E, N] em UTM ou [longitude, latitude]"},
        "valor": _N, "acima_do_limite": {"type": "boolean", "description": "só com autorização da pessoa"}}}


def _f(nome, descricao, obrigatorios=(), leitura=False, /, **campos):
    return {"name": nome, "description": descricao, "inputSchema": {"type": "object", "properties": campos, "required": list(obrigatorios)},
            "annotations": {"readOnlyHint": leitura, "openWorldHint": False}}


FERRAMENTAS = [
    _f("cartas", "Lista as cartas já editadas da pasta, com arquivos, número de correções e se falta redesenhar.", (), True, pasta=_T),
    _f("consultar", "Acha feições de uma carta por parte do nome ou perto de um lugar. Traz classe, fid, nome no vetor, texto na carta e posição. "
       "Use antes de corrigir.", ["carta"], True, carta=_CARTA, pasta=_T, texto=_T, em=_PONTO, raio_mm={**_N, "description": "mm na carta (padrão 10)"}, classe=_T),
    _f("recorte", "Mostra a imagem da carta em volta de um lugar ou de um nome.", ["carta"], True, carta=_CARTA, pasta=_T, em=_PONTO, nome=_T,
       lado_mm={**_N, "description": "lado do quadro em mm na carta, de 10 a 150 (padrão 60)"}),
    _f("corrigir", "Aplica uma lista de correções no GeoPackage de uma carta. Tudo ou nada: se uma falhar, nenhuma é gravada. Não mexe no resto da "
       "carta. Depois chame redesenhar.", ["carta", "correcoes"], carta=_CARTA, pasta=_T, correcoes={"type": "array", "items": _CORRECAO, "minItems": 1}),
    _f("correcoes", "Mostra as correções gravadas em uma carta.", ["carta"], True, carta=_CARTA, pasta=_T),
    _f("desfazer", "Desfaz correções pelo número; sem ids, a última. Depois chame redesenhar.", ["carta"], carta=_CARTA, pasta=_T,
       ids={"type": "array", "items": {"type": "integer"}}),
    _f("redesenhar", "Começa a gerar de novo o TIFF e o PDF da carta corrigida. Volta na hora; acompanhe com andamento. Uma carta por vez.", ["carta"],
       carta=_CARTA, pasta=_T, dados={**_T, "description": "JSON da folha, só para carta feita antes da 0.5.0"},
       folha={"type": "object", "description": "troca só os itens do rodapé citados: nome, fases, info_tecnica, como em exemplos/folha_modelo.json"}),
    _f("andamento", "Situação do desenho; espera até 45 s. Ao terminar, mostra antes e depois de cada correção e diz se algo mais mudou.", ["carta"],
       carta=_CARTA, pasta=_T, esperar_s=_N),
    _f("editar", "Edita uma carta inteira desde os vetores. Use só se a pessoa pedir: refaz todos os nomes. Correções gravadas são reaplicadas.",
       ["entrada", "saida"], entrada=_T, saida=_T, nome=_T, dados=_T, dpi={"type": "integer", "enum": [300, 400, 500]},
       fases={"type": "array", "items": _T, "description": "\"Fase=Executante;MM/AAAA\""}),
]


def _dentro(caminho, pastas):
    c = os.path.normcase(os.path.realpath(caminho))
    return any(c == p or c.startswith(p.rstrip("\\/") + os.sep) for p in pastas)


def chamar(nome, args, pastas):
    ferramenta = next((f for f in FERRAMENTAS if f["name"] == nome), None)
    if ferramenta is None:
        raise agente.ErroDoAgente(f"não há a ferramenta {nome}")
    sobra = set(args) - set(ferramenta["inputSchema"]["properties"])
    falta = set(ferramenta["inputSchema"]["required"]) - set(args)
    if sobra or falta:
        raise agente.ErroDoAgente("; ".join(filter(None, (sobra and f"campo desconhecido: {', '.join(sobra)}", falta and f"falta: {', '.join(falta)}"))))
    args = dict(args)
    if "pasta" in ferramenta["inputSchema"]["properties"] and not args.get("pasta"):
        args["pasta"] = pastas[0]
    for k in ("pasta", "entrada", "saida", "dados"):
        if args.get(k) and not _dentro(args[k], pastas):
            raise agente.ErroDoAgente(f"{args[k]} está fora das pastas liberadas: {', '.join(pastas)}")
    if str(args.get("carta", "")).lower().endswith(".gpkg") and not _dentro(args["carta"], pastas):
        raise agente.ErroDoAgente(f"{args['carta']} está fora das pastas liberadas: {', '.join(pastas)}")
    r = agente.FUNCOES[nome](**args)
    conteudo = [{"type": "text", "text": json.dumps(r, ensure_ascii=False, indent=1)}]
    for fig in ([r["arquivo"]] if nome == "recorte" else r.get("figuras", []) if nome == "andamento" else [])[:8]:
        with open(fig, "rb") as a:
            conteudo.append({"type": "image", "mimeType": "image/png", "data": base64.b64encode(a.read()).decode()})
    return conteudo


def responder(m, pastas):
    met, par = m.get("method"), m.get("params") or {}
    if met == "initialize":
        v = par.get("protocolVersion")
        return {"protocolVersion": v if v in VERSOES else VERSOES[0], "capabilities": {"tools": {}},
                "serverInfo": {"name": "editor-cartas-dsg", "version": _versao()},
                "instructions": "Corrige cartas já editadas pelo Editor de Cartas DSG. Ordem: cartas, consultar, corrigir, redesenhar, andamento. "
                                "Mude só o que a pessoa apontou. Erro que está no vetor se corrige no vetor."}
    if met == "ping":
        return {}
    if met == "tools/list":
        return {"tools": FERRAMENTAS}
    if met == "tools/call":
        try:
            return {"content": chamar(par.get("name"), par.get("arguments") or {}, pastas), "isError": False}
        except (agente.ErroDoAgente, agente.cor.ErroDeCorrecao) as e:
            return {"content": [{"type": "text", "text": f"ERRO: {e}"}], "isError": True}
        except Exception as e:
            import traceback

            traceback.print_exc()
            return {"content": [{"type": "text", "text": f"ERRO inesperado: {type(e).__name__}: {e}"}], "isError": True}
    return None


def _versao():
    for linha in open(os.path.join(AQUI, "metadata.txt"), encoding="utf-8"):
        if linha.startswith("version="):
            return linha[8:].strip()
    return "?"


def main():
    p = argparse.ArgumentParser(description="Servidor MCP do editor de cartas")
    p.add_argument("--pasta", action="append", required=True, help="pasta em que o agente pode trabalhar; pode repetir")
    pastas = [os.path.normcase(os.path.realpath(x)) for x in p.parse_args().pasta]
    for x in pastas:
        if not os.path.isdir(x):
            raise SystemExit(f"não há a pasta {x}")

    def enviar(d):
        saida.write(json.dumps({"jsonrpc": "2.0", **d}, ensure_ascii=False) + "\n")
        saida.flush()

    for linha in sys.stdin.buffer:
        if not linha.strip():
            continue
        try:
            m = json.loads(linha.decode("utf-8"))
        except ValueError:
            enviar({"id": None, "error": {"code": -32700, "message": "JSON inválido"}})
            continue
        if not isinstance(m, dict) or "id" not in m:
            continue  # aviso do cliente: não leva resposta
        r = responder(m, pastas)
        enviar({"id": m["id"], "result": r} if r is not None else {"id": m["id"], "error": {"code": -32601, "message": f"método desconhecido: {m.get('method')}"}})


if __name__ == "__main__":
    main()
