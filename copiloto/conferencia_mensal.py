"""Conferência mensal das notas emitidas: o cClassTrib de cada item × o enquadramento aprovado (REQ-102 a REQ-108).

Todo mês a empresa envia os XMLs das NF-e e NFC-e que emitiu. Para cada item, o Copiloto procura o produto no
enquadramento aprovado (a planilha de `lote.exportar_csv`) e diz se a nota saiu com o código certo. O que não está
no enquadramento vira a lista de produtos novos, que o contador enquadra no próximo lote.

Funções puras, sem banco, sem tela e sem rede: a API e o portal só chamam `conferir_xmls` (ou `conferir_notas`,
quando já têm as notas lidas) e mostram o dicionário que volta.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import xml.etree.ElementTree as ET

from copiloto.nfe import NFe, ler_nfe
from copiloto.tabela_oficial import codigo_oficial

# Ordem de prioridade na tela e no resumo.
SITUACOES = ("OK", "CCLASSTRIB_DIVERGENTE", "CCLASSTRIB_AUSENTE", "CODIGO_INEXISTENTE", "PRODUTO_SEM_ENQUADRAMENTO")

# O que fazer, para quem não é contador (mesmo padrão de lote.sugestao_em_palavras).
O_QUE_FAZER = {
    "OK": "Nada a fazer: a nota saiu com o código aprovado para o produto.",
    "CCLASSTRIB_DIVERGENTE": (
        "A nota saiu com um código da Reforma diferente do aprovado. Troque o código no cadastro do produto, no "
        "sistema que emite as notas, pelo código aprovado, e avise o contador sobre as notas que já saíram."),
    "CCLASSTRIB_AUSENTE": (
        "A nota saiu sem o código da Reforma (cClassTrib). Preencha o código aprovado no cadastro do produto, no "
        "sistema que emite as notas, para as próximas saírem completas."),
    "CODIGO_INEXISTENTE": (
        "A nota saiu com um código da Reforma que não existe na tabela oficial da Receita. Troque pelo código "
        "aprovado no cadastro do produto e avise o contador sobre as notas que já saíram."),
    "PRODUTO_SEM_ENQUADRAMENTO": (
        "Este produto foi vendido, mas ainda não foi analisado. Ele entrou na lista de produtos novos: o contador "
        "vai dizer qual código usar."),
}

SEM_DATA = "sem data"


def _normalizar(texto: str) -> str:
    """Sem acento, minúscula e com um espaço só entre as palavras (\"Açúcar  Cristal\" = \"acucar cristal\")."""
    simples = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(simples.lower().split())


def _codigo(texto: str) -> str:
    return (texto or "").strip().upper()


def _ncm(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


# ---------------------------------------------------------------- enquadramento aprovado (REQ-108)

def ler_enquadramento_csv(conteudo: bytes) -> list[dict]:
    """Lê a planilha de `lote.exportar_csv` (ponto e vírgula, BOM). Cada linha vira um dict com as colunas dela,
    em minúsculas: no mínimo codigo, descricao, ncm, enquadramento e cclasstrib."""
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:  # planilha salva de novo pelo Excel no Windows
        texto = conteudo.decode("cp1252")
    primeira = texto.split("\n", 1)[0]
    separador = ";" if primeira.count(";") >= primeira.count(",") else ","
    linhas = []
    for linha in csv.DictReader(io.StringIO(texto), delimiter=separador):
        limpa = {(k or "").strip().lower(): (v or "").strip() for k, v in linha.items()}
        if limpa.get("codigo") or limpa.get("descricao"):
            linhas.append(limpa)
    return linhas


class _Indice:
    """Acha o produto aprovado: primeiro pelo código, depois por NCM + descrição normalizada (REQ-102)."""

    def __init__(self, enquadramento: list[dict]):
        self.por_codigo: dict[str, dict] = {}
        self.por_ncm_descricao: dict[tuple[str, str], dict] = {}
        for linha in enquadramento:
            codigo = _codigo(linha.get("codigo", ""))
            if codigo:
                self.por_codigo.setdefault(codigo, linha)
            chave = (_ncm(linha.get("ncm", "")), _normalizar(linha.get("descricao", "")))
            if all(chave):
                self.por_ncm_descricao.setdefault(chave, linha)

    def achar(self, codigo: str, ncm: str, descricao: str) -> tuple[dict | None, str]:
        linha = self.por_codigo.get(_codigo(codigo))
        if linha is not None:
            return linha, "codigo"
        linha = self.por_ncm_descricao.get((_ncm(ncm), _normalizar(descricao)))
        return (linha, "ncm_descricao") if linha is not None else (None, "")


def _situacao(emitido: str, aprovado: str, tem_aprovacao: bool) -> str:
    """REQ-103 a REQ-105. Ausente e inexistente vêm antes: são erro da nota qualquer que seja o produto."""
    if not emitido:
        return "CCLASSTRIB_AUSENTE"
    if codigo_oficial(emitido) is None:
        return "CODIGO_INEXISTENTE"
    if not tem_aprovacao:
        return "PRODUTO_SEM_ENQUADRAMENTO"
    return "OK" if emitido == aprovado else "CCLASSTRIB_DIVERGENTE"


# ---------------------------------------------------------------- conferência

def conferir_notas(notas: list[NFe], enquadramento: list[dict]) -> dict:
    """Confere os itens das notas do mês contra o enquadramento aprovado.

    Devolve {"itens": [...], "produtos_novos": [...], "resumo": [...]} (só str, int, bool e listas: vai direto
    para JSON). Formato de cada parte no docstring de `conferir_xmls`.
    """
    indice = _Indice(enquadramento)
    itens, novos, notas_por_mes = [], {}, {}
    for nota in notas:
        competencia = nota.competencia or SEM_DATA
        notas_por_mes.setdefault(competencia, set()).add(nota.chave or id(nota))
        for it in nota.itens:
            linha, casou_por = indice.achar(it.codigo, it.ncm, it.descricao)
            aprovado = (linha or {}).get("cclasstrib", "").strip()
            if linha is not None and not aprovado:   # linha sem decisão não conta como enquadramento
                linha, casou_por = None, ""
            emitido = it.cclasstrib.strip()
            situacao = _situacao(emitido, aprovado, linha is not None)
            itens.append({
                "competencia": competencia,
                "nota": nota.numero,
                "modelo": nota.modelo,
                "chave": nota.chave,
                "item": it.numero,
                "codigo": it.codigo,
                "descricao": it.descricao,
                "ncm": it.ncm,
                "cst_emitido": it.cst_ibscbs,
                "cclasstrib_emitido": emitido,
                "cclasstrib_aprovado": aprovado,
                "enquadramento_aprovado": (linha or {}).get("enquadramento", ""),
                "codigo_aprovado": (linha or {}).get("codigo", ""),
                "casou_por": casou_por,
                "situacao": situacao,
                "o_que_fazer": O_QUE_FAZER[situacao],
            })
            if linha is None:  # REQ-105: produto novo, uma vez só, qualquer que seja a situação do item
                chave = _codigo(it.codigo) or (_ncm(it.ncm), _normalizar(it.descricao))
                novo = novos.setdefault(chave, {"codigo": it.codigo, "descricao": it.descricao, "ncm": it.ncm,
                                                "cclasstrib_emitido": emitido, "notas": []})
                if nota.numero not in novo["notas"]:
                    novo["notas"].append(nota.numero)
    return {"itens": itens, "produtos_novos": list(novos.values()), "resumo": _resumo(itens, notas_por_mes)}


def _resumo(itens: list[dict], notas_por_mes: dict[str, set]) -> list[dict]:
    """REQ-106: um bloco por competência, em ordem (\"sem data\" no fim)."""
    blocos = []
    for competencia in sorted(notas_por_mes, key=lambda c: (c == SEM_DATA, c)):
        do_mes = [i for i in itens if i["competencia"] == competencia]
        contagens = {s: sum(1 for i in do_mes if i["situacao"] == s) for s in SITUACOES}
        pendencias = [{"situacao": s, "quantidade": contagens[s], "o_que_fazer": O_QUE_FAZER[s]}
                      for s in SITUACOES if s != "OK" and contagens[s]]
        blocos.append({"competencia": competencia, "notas": len(notas_por_mes[competencia]), "itens": len(do_mes),
                       "contagens": contagens, "pendencias": pendencias, "tudo_certo": not pendencias})
    return blocos


def conferir_xmls(arquivos: list[tuple[str, bytes]], enquadramento: list[dict]) -> dict:
    """Lê os XMLs do mês (nome, conteúdo) e confere. XML com defeito não para a conferência (REQ-107).

    Retorno:
      "itens": um dict por item de nota, na ordem dos arquivos: competencia (AAAA-MM ou "sem data"), nota (nNF),
          modelo ("55"/"65"), chave, item (nItem), codigo, descricao, ncm, cst_emitido, cclasstrib_emitido,
          cclasstrib_aprovado, enquadramento_aprovado, codigo_aprovado, casou_por ("codigo", "ncm_descricao"
          ou ""), situacao (uma de SITUACOES) e o_que_fazer (texto de O_QUE_FAZER).
      "produtos_novos": produtos sem enquadramento aprovado, sem repetição: codigo, descricao, ncm,
          cclasstrib_emitido (o da primeira nota) e notas (lista de nNF).
      "resumo": um dict por competência: competencia, notas, itens, contagens (todas as SITUACOES, inclusive
          zero), pendencias (situação, quantidade e o_que_fazer de cada situação fora do OK com item) e
          tudo_certo (bool).
      "nao_lidos": XMLs que não deu para ler: arquivo e motivo.
    """
    notas, nao_lidos = ler_notas(arquivos)
    return {**conferir_notas(notas, enquadramento), "nao_lidos": nao_lidos}


def ler_notas(arquivos: list[tuple[str, bytes]]) -> tuple[list[NFe], list[dict]]:
    """Lê os XMLs (nome, conteúdo). Devolve as notas lidas e os não lidos (arquivo e motivo), sem parar (REQ-107)."""
    notas, nao_lidos = [], []
    for nome, conteudo in arquivos:
        try:
            notas.append(ler_nfe(io.BytesIO(conteudo)))
        except ET.ParseError as erro:
            nao_lidos.append({"arquivo": nome, "motivo": f"XML com defeito ({erro})"})
        except Exception as erro:  # noqa: BLE001 - qualquer XML ruim vira um aviso, como em lote.ler_xmls
            motivo = str(erro).split(": ", 1)[-1]   # ler_nfe põe a origem na frente; aqui ela é o nome do arquivo
            nao_lidos.append({"arquivo": nome, "motivo": motivo or erro.__class__.__name__})
    return notas, nao_lidos
