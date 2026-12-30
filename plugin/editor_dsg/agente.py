# -*- coding: utf-8 -*-
"""Porta de entrada do agente: achar, corrigir, redesenhar e conferir cartas já editadas.

As mesmas funções servem a três caminhos:
  - servidor MCP do editor (servidor_mcp.py), para qualquer cliente de IA;
  - QGIS aberto com um plugin MCP que executa Python: `from editor_dsg import agente`;
  - linha de comando: python3 agente.py FUNCAO '{"campo": "valor"}'

Nada aqui trava à espera do desenho: `redesenhar` e `editar` começam o trabalho em outro processo e `andamento` diz como está.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
for _p in (AQUI, os.path.join(AQUI, "motor")):
    if _p not in sys.path:
        sys.path.append(_p)

import correcoes as cor  # noqa: E402

ESPERA_MAXIMA = 45  # segundos que `andamento` pode esperar: os clientes MCP costumam desistir em 60


class ErroDoAgente(Exception):
    pass


# ---------- achar as cartas
def _ficha(gpkg):
    """Dados da folha gravados na edição (<INOM>_folha.json)."""
    arq = gpkg[:-5] + "_folha.json"
    return json.load(open(arq, encoding="utf-8")) if os.path.exists(arq) else {}


def _saidas(gpkg):
    pasta, inom = os.path.split(gpkg[:-5])
    ficha = _ficha(gpkg)
    if ficha.get("arquivo"):
        base = os.path.join(pasta, ficha["arquivo"])
        return {e: base + "." + e for e in ("tif", "pdf")}
    # sem a ficha: o nome do BDGEx termina em -<INOM>-<ESCALA>.000
    achados = {}
    for e in ("tif", "pdf"):
        c = [a for a in glob.glob(os.path.join(glob.escape(pasta), f"*.{e}")) if f"-{inom}-" in os.path.basename(a)]
        achados[e] = max(c, key=os.path.getmtime) if c else os.path.join(pasta, f"{inom}.{e}")
    return achados


def _escala(inom):
    return _ESCALA_POR_PARTES[len(inom.split("-"))]


_ESCALA_POR_PARTES = {5: 100, 6: 50, 7: 25}  # SC-22-Z-B-III, SC-22-Z-B-III-1, SC-22-Z-B-III-1-NO


def _gpkgs(pasta):
    for raiz, subpastas, arquivos in os.walk(pasta):
        if raiz[len(pasta):].count(os.sep) >= 3:
            subpastas[:] = []
        for a in arquivos:
            # é carta editada se o relatório do editor está ao lado
            if a.endswith(".gpkg") and os.path.exists(os.path.join(raiz, a[:-5] + "_relatorio.md")):
                yield os.path.join(raiz, a)


def _achar(carta, pasta=None):
    """`carta`: caminho do .gpkg, INOM, MI ou nome da carta; sem o caminho, procura em `pasta`."""
    if str(carta).lower().endswith(".gpkg"):
        if not os.path.exists(carta):
            raise ErroDoAgente(f"não há {carta}")
        return os.path.abspath(carta)
    if not pasta:
        raise ErroDoAgente("diga a pasta das cartas, ou o caminho do GeoPackage")
    todas = list(_gpkgs(pasta))
    n = cor.chave(carta)
    certas = [g for g in todas if n in {cor.chave(x) for x in (os.path.basename(g)[:-5], _ficha(g).get("nome", ""), _ficha(g).get("mi", ""))}]
    if len(certas) != 1:
        raise ErroDoAgente((f"há {len(certas)} cartas \"{carta}\"" if certas else f"não achei a carta \"{carta}\"") + f" em {pasta}. "
                           "Existem: " + ("; ".join(certas or todas) or "nenhuma"))
    return certas[0]


def _abrir(gpkg, gravar=False):
    inom = os.path.basename(gpkg)[:-5]
    return cor.Carta(gpkg, _escala(inom), _saidas(gpkg)["tif"], gravar)


def cartas(pasta):
    """As cartas editadas de uma pasta (e subpastas), com nome, arquivos e correções já gravadas."""
    saida = []
    for g in sorted(_gpkgs(pasta)):
        reg = g[:-5] + "_correcoes.json"
        feitas = json.load(open(reg, encoding="utf-8"))["correcoes"] if os.path.exists(reg) else []
        s = {e: a for e, a in _saidas(g).items() if os.path.exists(a)}
        saida.append({"inom": os.path.basename(g)[:-5], "mi": _ficha(g).get("mi"), "nome": _ficha(g).get("nome"), "gpkg": g, **s, "correcoes": len(feitas),
                      "falta_redesenhar": _pendente(g)})
    return {"cartas": saida}


def _pendente(gpkg):
    """Há correção mais nova que o desenho?"""
    reg, s = gpkg[:-5] + "_correcoes.json", [a for a in _saidas(gpkg).values() if os.path.exists(a)]
    return os.path.exists(reg) and (not s or os.path.getmtime(reg) > min(map(os.path.getmtime, s)))


# ---------- ver
def consultar(carta, pasta=None, texto=None, em=None, raio_mm=10, classe=None):
    """Feições por parte do nome (`texto`) ou perto de um lugar (`em`), com classe, fid, posição e o que está escrito na carta."""
    if not (texto or em):
        raise ErroDoAgente("diga texto ou em")
    g = _achar(carta, pasta)
    c = _abrir(g)
    try:
        achadas, total = c.consultar(texto, em, raio_mm, classe)
    finally:
        c.fechar()
    arq = g[:-5] + "_nomes.json"
    if os.path.exists(arq):  # por que o nome não está na carta
        d = json.load(open(arq, encoding="utf-8"))
        motivo = {cor.chave(i["nome"]): m for m, l in (("omitido pela seleção", "omitidos"), ("sem lugar livre", "sem_lugar"))
                  for i in d.get(l, []) if isinstance(i, dict)}
        for r in achadas:
            if r["nome"] and not r["texto"] and cor.chave(r["nome"]) in motivo:
                r["motivo"] = motivo[cor.chave(r["nome"])]
    return {"carta": g, "total": total, "feicoes": achadas}


def recorte(carta, pasta=None, em=None, nome=None, lado_mm=60, arquivo=None):
    """Grava um PNG da carta desenhada em volta de um lugar ou de um nome e devolve o caminho."""
    from PIL import Image

    g = _achar(carta, pasta)
    c = _abrir(g)
    try:
        if em is None:
            if not nome:
                raise ErroDoAgente("diga em ou nome")
            r = c.alvo({"acao": "mover_nome", "alvo": {"nome": nome}})
            em = r["texto_em"] or r["onde"]
        img = Image.fromarray(c.recorte(em, max(10, min(float(lado_mm), 150))))
    finally:
        c.fechar()
    img.thumbnail((1400, 1400))
    if not arquivo:
        os.makedirs(g[:-5] + "_conferencia", exist_ok=True)
        arquivo = os.path.join(g[:-5] + "_conferencia", "recorte.png")
    img.save(arquivo)
    return {"arquivo": arquivo, "centro": list(em), "pixels": list(img.size)}


# ---------- corrigir
def corrigir(carta, correcoes, pasta=None):
    """Aplica as correções no GeoPackage. Tudo ou nada. Depois, chame `redesenhar`."""
    g = _achar(carta, pasta)
    _livre(g)
    c = _abrir(g, True)
    try:
        feitas = c.corrigir(correcoes)
    finally:
        c.fechar()
    return {"carta": g, "gravadas": [{k: f[k] for k in ("id", "acao", "pedido", "alvo", "depois", "avisos") if k in f} for f in feitas],
            "proximo_passo": "redesenhar"}


def desfazer(carta, ids=None, pasta=None):
    """Desfaz correções pelo número; sem números, a última. Depois, chame `redesenhar`."""
    g = _achar(carta, pasta)
    _livre(g)
    c = _abrir(g, True)
    try:
        alvo = c.desfazer(ids)
        # o lugar desfeito também precisa ser conferido no próximo desenho
        c.registro.setdefault("olhar_tambem", []).extend({"id": f["id"], "olhar": f["olhar"]} for f in alvo)
        c.salvar_registro()
    finally:
        c.fechar()
    return {"carta": g, "desfeitas": [f["id"] for f in alvo], "proximo_passo": "redesenhar"}


def correcoes(carta, pasta=None):
    """As correções gravadas em uma carta."""
    g = _achar(carta, pasta)
    c = _abrir(g)
    c.fechar()
    return {"carta": g, "correcoes": [{k: f[k] for k in ("id", "acao", "pedido", "alvo", "depois", "avisos") if k in f} for f in c.registro["correcoes"]]}


# ---------- desenhar
def _estado(gpkg):
    return gpkg[:-5] + "_andamento.json"


def _vivo(pid):
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
        return str(pid) in r.stdout
    try:
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError):
        pass
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _livre(gpkg):
    if os.path.exists(_estado(gpkg)):
        e = json.load(open(_estado(gpkg), encoding="utf-8"))
        if e.get("situacao") == "desenhando" and _vivo(e["pid"]):
            raise ErroDoAgente("esta carta está sendo desenhada agora; espere andamento dizer que terminou")


def _python():
    """(programa, ambiente) para rodar o motor: dentro do QGIS aberto ou no Python que já o enxerga."""
    if __package__:  # carregado como plugin
        from .algoritmo import ambiente_do_qgis, python_do_qgis

        return python_do_qgis(), ambiente_do_qgis()
    return sys.executable, dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


def _iface():
    try:
        from qgis.utils import iface

        return iface
    except ImportError:
        return None


def _soltar(arquivos):
    """Com a carta aberta no QGIS, o Windows não deixa regravar: tira do projeto só as camadas destes arquivos."""
    if not _iface():
        return []
    from qgis.core import QgsProject

    alvo, tiradas = {os.path.normcase(os.path.abspath(a)) for a in arquivos}, []
    for i, lyr in list(QgsProject.instance().mapLayers().items()):
        fonte = os.path.normcase(os.path.abspath(lyr.source().split("|")[0]))
        if fonte in alvo:
            tiradas.append(fonte)
            QgsProject.instance().removeMapLayer(i)
    return tiradas


def _comecar(cmd, gpkg, extra):
    prog, amb = _python()
    log = open(gpkg[:-5] + "_andamento.log", "w", encoding="utf-8")
    nt = {"creationflags": 0x08000000} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen([prog, "-u", "-X", "utf8", "-W", "ignore", os.path.join(AQUI, "editar_carta.py"), *cmd],
                            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=amb, **nt)
    log.close()
    e = {"situacao": "desenhando", "pid": proc.pid, "inicio": time.time(), **extra}
    json.dump(e, open(_estado(gpkg), "w", encoding="utf-8"))


def redesenhar(carta, pasta=None, dados=None, folha=None):
    """Começa a gerar de novo o TIFF e o PDF a partir do GeoPackage corrigido, com os mesmos dados da folha. Leva de 1 a 2 minutos.

    `folha` troca itens do rodapé: {"nome": ..., "fases": [...], "info_tecnica": {...}}, no formato de exemplos/folha_modelo.json."""
    g = _achar(carta, pasta)
    _livre(g)
    ficha = g[:-5] + "_folha.json"
    if not dados and not os.path.exists(ficha):
        raise ErroDoAgente("esta carta foi feita antes da 0.5.0, que ainda não guardava os dados da folha. Passe em `dados` o caminho de um "
                           "JSON como exemplos/folha_modelo.json, com nome e fases da produção, para o rodapé não sair em branco")
    s, f = _saidas(g), _ficha(g)
    ha = {e for e, a in s.items() if os.path.exists(a)} or {"tif", "pdf"}
    # guarda a carta de antes para comparar
    conf = g[:-5] + "_conferencia"
    os.makedirs(conf, exist_ok=True)
    if os.path.exists(s["tif"]):
        shutil.copyfile(s["tif"], os.path.join(conf, "antes.tif"))
    abertas = _soltar([s["tif"], g])
    if folha:
        if dados:
            raise ErroDoAgente("use dados ou folha, não os dois")
        pedida = (folha.get("info_tecnica") or {}).get("equidistancia_personalizada")
        if "equidistancia_da_edicao" in folha or (pedida is not None and str(pedida) != str(f.get("info_tecnica", {}).get("equidistancia_personalizada"))):
            raise ErroDoAgente("a equidistância não muda no redesenho, porque as curvas mestras já foram marcadas; edite a carta de novo a partir dos vetores")
        nova = {**f, **folha, "info_tecnica": {**f.get("info_tecnica", {}), **folha.get("info_tecnica", {})}}
        # as fases que não foram citadas ficam como estavam
        trocadas = {cor.chave(x["nome"]): x for x in folha.get("fases", [])}
        nova["fases"] = [trocadas.pop(cor.chave(x["nome"]), x) for x in f.get("fases", [])] + list(trocadas.values())
        json.dump(nova, open(ficha, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    pasta_g, inom = os.path.split(g[:-5])
    cmd = [g, pasta_g, "--inom", inom, "--redesenhar", "--dados", dados or ficha, "--dpi", str(f.get("dpi", 400))]
    cmd += ["--so-tif"] if "pdf" not in ha else ["--so-pdf"] if "tif" not in ha else []
    _comecar(cmd, g, {"tipo": "redesenho", "abertas": abertas, "antigos": [a for a in s.values() if os.path.exists(a)]})
    return {"carta": g, "situacao": "desenhando", "proximo_passo": "andamento"}


def editar(entrada, saida, nome=None, dados=None, fases=None, dpi=400):
    """Começa a editar uma carta desde os vetores. Correções já gravadas ao lado dela são reaplicadas."""
    if not os.path.exists(entrada):
        raise ErroDoAgente(f"não há {entrada}")
    os.makedirs(saida, exist_ok=True)
    marca = os.path.join(os.path.abspath(saida), os.path.splitext(os.path.basename(os.path.normpath(entrada)))[0] + "_edicao.gpkg")
    _livre(marca)
    cmd = [os.path.abspath(entrada), os.path.abspath(saida), "--dpi", str(int(dpi))]
    cmd += (["--nome", nome] if nome else []) + (["--dados", dados] if dados else [])
    for f in fases or []:
        cmd += ["--fase", f]
    _comecar(cmd, marca, {"tipo": "edicao"})
    return {"trabalho": marca, "situacao": "desenhando", "proximo_passo": "andamento com carta igual a este trabalho"}


def andamento(carta, pasta=None, esperar_s=ESPERA_MAXIMA):
    """Situação do desenho. Ao terminar um redesenho, compara com a carta de antes e grava as figuras de conferência."""
    g = carta if str(carta).endswith("_edicao.gpkg") else _achar(carta, pasta)
    if not os.path.exists(_estado(g)):
        return {"carta": g, "situacao": "nada em andamento"}
    e = json.load(open(_estado(g), encoding="utf-8"))
    if e["situacao"] != "desenhando":
        return e["resultado"]
    fim = time.time() + max(0, min(float(esperar_s), ESPERA_MAXIMA))
    while _vivo(e["pid"]) and time.time() < fim:
        time.sleep(0.5)
    linhas = [x.rstrip() for x in open(g[:-5] + "_andamento.log", encoding="utf-8", errors="replace")]
    ult = next((x for x in reversed(linhas) if x.startswith("[")), "")
    if _vivo(e["pid"]):
        return {"carta": g, "situacao": "desenhando", "etapa": ult, "segundos": round(time.time() - e["inicio"])}
    arquivos = [x[7:] for x in linhas if x.startswith("SAIDA: ")]
    if not arquivos:
        r = {"carta": g, "situacao": "erro", "mensagem": "\n".join(linhas[-8:])}
    else:
        r = {"carta": g, "situacao": "pronto", "arquivos": arquivos,
             "avisos": [x.strip() for x in linhas if x.startswith("AVISO") or "FALHA" in x or "correções" in x]}
        if e["tipo"] == "redesenho":
            r.update(_conferir(g))
        sobra = [a for a in e.get("antigos", []) if a not in arquivos and _ficha(g).get("arquivo") not in a]
        if sobra:
            r["arquivos_com_o_nome_antigo"] = sobra
        if e.get("abertas"):
            _reabrir(arquivos, e["abertas"])
    if e["tipo"] == "edicao":
        os.remove(g[:-5] + "_andamento.log")
        os.remove(_estado(g))
    else:
        json.dump({**e, "situacao": r["situacao"], "resultado": r}, open(_estado(g), "w", encoding="utf-8"), ensure_ascii=False)
    return r


def _reabrir(arquivos, abertas):
    from qgis.core import QgsProject, QgsRasterLayer

    for a in arquivos:
        if os.path.normcase(os.path.abspath(a)) in abertas:
            QgsProject.instance().addMapLayer(QgsRasterLayer(a, os.path.splitext(os.path.basename(a))[0]))


def _conferir(gpkg, lado_mm=50):
    """Antes e depois de cada correção ainda não conferida, e o que mais mudou na carta."""
    from PIL import Image, ImageDraw

    import posicao

    conf = gpkg[:-5] + "_conferencia"
    antes = os.path.join(conf, "antes.tif")
    if not os.path.exists(antes):
        return {}
    c = _abrir(gpkg)
    try:
        if not c.tif:
            return {}
        desfeitas = c.registro.pop("olhar_tambem", [])
        novas = [x for x in c.registro["correcoes"] if not x.get("conferida")]
        pontos = [p for x in novas + desfeitas for p in x["olhar"]]
        fora = cor.comparar(antes, c.tif, pontos, c.escala, c.srs)
        margem = False
        if fora:  # o que mudou no rodapé não é erro na carta: a data de edição, por exemplo
            dentro = [p for p in fora if c.no_quadro(p)]
            margem, fora = len(dentro) < len(fora), dentro
        figuras, letra = [], posicao.fonte("Condensed", 6)
        for x in desfeitas + novas:
            em = [sum(p[k] for p in x["olhar"]) / len(x["olhar"]) for k in (0, 1)]
            vao = max(abs(p[k] - q[k]) for p in x["olhar"] for q in x["olhar"] for k in (0, 1)) / c.escala
            par = [Image.fromarray(c.recorte(em, max(lado_mm, min(vao + 40, 140)), t)) for t in (antes, None)]
            w, h = par[0].size
            q = Image.new("RGB", (2 * w + 10, h + 34), "white")
            for i, im in enumerate(par):
                q.paste(im, (i * (w + 10), 34))
                ImageDraw.Draw(q).text((i * (w + 10) + 6, 2), f"Correção {x['id']}{' desfeita' if x in desfeitas else ''}: " + ("depois" if i else "antes"), fill="black", font=letra)
            q.thumbnail((1800, 1800))
            figuras.append(os.path.join(conf, f"correcao_{x['id']:03d}{'_desfeita' if x in desfeitas else ''}.png"))
            q.save(figuras[-1])
            x["conferida"] = True
        c.salvar_registro()
        t = os.path.getmtime(c.arquivo)
        for a in _saidas(gpkg).values():  # gravar a conferência não deixa a carta pendente de novo
            if os.path.exists(a) and os.path.getmtime(a) < t:
                os.utime(a, (t, t))
    finally:
        c.fechar()
    os.remove(antes)
    return {"figuras": figuras, "mudou_fora_das_correcoes": "não comparado: resolução diferente" if fora is None else fora[:20], "mudou_na_margem_da_folha": margem}


FUNCOES = {f.__name__: f for f in (cartas, consultar, recorte, corrigir, desfazer, correcoes, redesenhar, editar, andamento)}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in FUNCOES:
        raise SystemExit("Uso: python3 agente.py FUNCAO '{\"campo\": \"valor\"}' (ou @arquivo.json)\nFunções: " + ", ".join(FUNCOES))
    a = sys.argv[2] if len(sys.argv) > 2 else "{}"
    a = json.load(open(a[1:], encoding="utf-8")) if a.startswith("@") else json.loads(a)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(FUNCOES[sys.argv[1]](**a), ensure_ascii=False, indent=1))
    except (ErroDoAgente, cor.ErroDeCorrecao) as e:
        raise SystemExit(f"ERRO: {e}")


if __name__ == "__main__":
    main()
