# -*- coding: utf-8 -*-
"""Informações técnicas que o usuário pode trocar, com o texto que sai quando ele não troca.

Um lugar só, lido pelo plugin (os campos da tela) e pelo motor (as opções da linha de comando).
Cada item: chave no JSON da folha, opção da linha de comando, campo do plugin, título e padrão.
Padrão None quer dizer a data do dia, no formato indicado em FORMATO_DATA.
"""
import re
import time

INFO = (
    ("data_criacao", "--data-criacao", "DATA_CRIACAO", "Data de criação (MM/AAAA; vazio = mês atual)", None),
    ("data_edicao", "--data-edicao", "DATA_EDICAO", "Data de edição (DD/MM/AAAA; vazio = hoje)", None),
    ("pec_planimetrico", "--pec-planimetrico", "PEC_PLANIMETRICO", "PEC planimétrico", "A"),
    ("pec_altimetrico", "--pec-altimetrico", "PEC_ALTIMETRICO", "PEC altimétrico", "A"),
    ("especificacao_representacao", "--especificacao", "ESPECIFICACAO", "Especificação técnica de representação",
     "Norma da Especificação Técnica para Representação de Dados Geoespaciais versão 1.0 (EB80-N-72.006)"),
    ("origem_dados_altimetricos", "--origem-altimetrica", "ORIGEM_ALTIMETRICA", "Origem dos dados altimétricos",
     "GLO-30 com correção do efeito do dossel vegetativo"),
)
FORMATO_DATA = {"data_criacao": "%m/%Y", "data_edicao": "%d/%m/%Y"}


def padrao(chave):
    if chave in FORMATO_DATA:
        return time.strftime(FORMATO_DATA[chave])
    return next(i[4] for i in INFO if i[0] == chave)


def data_valida(texto):
    """Aceita MM/AAAA e DD/MM/AAAA."""
    m = re.fullmatch(r"(?:(\d{1,2})/)?(\d{1,2})/(\d{4})", texto.strip())
    if not m or not 1 <= int(m[2]) <= 12:
        return False
    try:
        time.strptime(f"{m[1] or 1}/{m[2]}/{m[3]}", "%d/%m/%Y")
        return True
    except ValueError:
        return False
