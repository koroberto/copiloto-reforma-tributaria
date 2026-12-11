"""Histórico da conferência mensal no banco (REQ-109 a REQ-113, REQ-119).

O contador envia os XMLs do mês de um cliente; cada nota, cada item e a situação do item ficam gravados como
estavam no dia do envio (nota_fiscal e item_nota, em copiloto/schema.sql). A conferência usa as regras de
`conferencia_mensal` sem mudar nada nelas, contra a decisão mais recente de cada produto entre as análises com
planilha liberada. O envio só lê produto, cadastro e enquadramento: nunca escreve neles (INV-2).

O resumo, os itens fora do OK e os produtos novos saem sempre do banco, para o reenvio de uma nota (mesma chave,
mesma empresa) contar uma vez só.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3

from copiloto.banco import para_brasilia
from copiloto.conferencia_mensal import (O_QUE_FAZER, SEM_DATA, SITUACOES, _codigo, _Indice, _ncm, _normalizar,
                                         _resumo, conferir_notas, ler_notas)
from copiloto.nfe import NFe

# A situação em palavras, para a tela (nunca o código interno, REQ-57 e REQ-114).
SITUACAO_EM_PALAVRAS = {
    "OK": "Saiu com o código certo",
    "CCLASSTRIB_DIVERGENTE": "Saiu com um código da Reforma diferente do aprovado",
    "CCLASSTRIB_AUSENTE": "Saiu sem o código da Reforma",
    "CODIGO_INEXISTENTE": "Saiu com um código da Reforma que não existe",
    "PRODUTO_SEM_ENQUADRAMENTO": "Produto ainda não analisado",
}

SEM_ANALISE = ("Para conferir as notas, é preciso terminar e liberar a análise do cadastro deste cliente antes: "
               "decida os produtos da fila e confirme os aprovados pela regra. Depois envie as notas de novo.")
# O mesmo caso para o CLIENTE no portal (REQ-115): quem decide a fila é o escritório, não ele.
SEM_ANALISE_CLIENTE = ("O escritório de contabilidade ainda precisa liberar a análise do cadastro de produtos da "
                       "empresa. Quando ele liberar, envie as notas de novo.")


class SemAnaliseLiberada(Exception):
    """O cliente não tem nenhuma análise com a planilha liberada (REQ-112)."""

    def __init__(self, mensagem: str = SEM_ANALISE):
        super().__init__(mensagem)


# ---------------------------------------------------------------- enquadramento aprovado (REQ-111, REQ-112)

def enquadramento_aprovado(con: sqlite3.Connection, empresa_id: int) -> list[dict]:
    """A decisão mais recente de cada produto, só entre as análises com planilha liberada (sem item sem decisão e,
    se houver aprovado pela regra, com a conferência do contador: a mesma regra de lote.pronto_para_exportar).

    Uma linha por produto, no formato de `conferencia_mensal.ler_enquadramento_csv` (codigo, descricao e ncm como
    informados na análise, enquadramento = decisão, cclasstrib), mais o produto_id. Levanta SemAnaliseLiberada se
    o cliente não tiver nenhuma análise liberada.
    """
    linhas = con.execute(
        "WITH liberadas AS ("
        "  SELECT c.id, c.criado_em FROM cadastro c LEFT JOIN enquadramento q ON q.cadastro_id = c.id "
        "  WHERE c.empresa_id = ? GROUP BY c.id "
        "  HAVING COALESCE(SUM(COALESCE(q.decisao, '') = ''), 0) = 0 "
        "     AND (COALESCE(SUM(q.decidido_por = 'automático'), 0) = 0 OR c.automaticos_conferidos_em IS NOT NULL)), "
        "decisoes AS ("
        "  SELECT q.produto_id, q.codigo_informado, q.descricao_informada, q.ncm_informado, q.decisao, q.cclasstrib, "
        "    ROW_NUMBER() OVER (PARTITION BY q.produto_id ORDER BY l.criado_em DESC, l.id DESC) AS rn, "
        "    l.criado_em, l.id AS cid, q.ordem "
        "  FROM enquadramento q JOIN liberadas l ON l.id = q.cadastro_id) "
        "SELECT (SELECT COUNT(*) FROM liberadas), d.produto_id, d.codigo_informado, d.descricao_informada, "
        "  d.ncm_informado, d.decisao, d.cclasstrib "
        "FROM (SELECT 1) LEFT JOIN decisoes d ON d.rn = 1 ORDER BY d.criado_em DESC, d.cid DESC, d.ordem",
        (empresa_id,)).fetchall()
    if not linhas or not linhas[0][0]:
        raise SemAnaliseLiberada()
    return [{"produto_id": pid, "codigo": codigo or "", "descricao": descricao or "", "ncm": ncm or "",
             "enquadramento": decisao or "", "cclasstrib": cclasstrib or ""}
            for _, pid, codigo, descricao, ncm, decisao, cclasstrib in linhas if pid is not None]


# ---------------------------------------------------------------- gravação do envio (REQ-109, REQ-110)

SEM_CHAVE = "A nota não tem chave de acesso: sem ela não dá para reconhecer um reenvio."
ITEM_REPETIDO = "A nota tem item sem número ou com o número repetido (nItem): não dá para guardar os itens dela."


def _motivo_nao_gravavel(nota: NFe) -> str:
    """Por que a nota não pode ser gravada (vazio = pode): sem chave, ou item sem número ou repetido."""
    if not nota.chave:
        return SEM_CHAVE
    numeros = [it.numero for it in nota.itens]
    if 0 in numeros or len(set(numeros)) != len(numeros):
        return ITEM_REPETIDO
    return ""


def ler_envio(arquivos: list[tuple[str, bytes]]) -> tuple[list[NFe], list[dict]]:
    """Lê os XMLs (nome, conteúdo) como `conferencia_mensal.ler_notas` e põe nos não lidos, com o nome do arquivo,
    a nota sem chave de acesso ou com item sem número ou repetido. Não usa o banco: a API chama numa thread, para
    não travar o servidor."""
    notas, nao_lidos = [], []
    for nome, conteudo in arquivos:
        lidas, falhas = ler_notas([(nome, conteudo)])
        nao_lidos += falhas
        for nota in lidas:
            motivo = _motivo_nao_gravavel(nota)
            if motivo:
                nao_lidos.append({"arquivo": nome, "motivo": motivo})
            else:
                notas.append(nota)
    return notas, nao_lidos


def gravar_envio(con: sqlite3.Connection, empresa_id: int, arquivos: list[tuple[str, bytes]]) -> dict:
    """Lê os XMLs (nome, conteúdo), confere e grava. Ver `gravar_notas`."""
    notas, nao_lidos = ler_envio(arquivos)
    return gravar_notas(con, empresa_id, len(arquivos), notas, nao_lidos)


def gravar_notas(con: sqlite3.Connection, empresa_id: int, arquivos: int, notas: list[NFe],
                 nao_lidos: list[dict]) -> dict:
    """Confere as notas já lidas e grava o envio numa transação só.

    Nota sem chave de acesso vai para os não lidos (sem a chave não dá para reconhecer o reenvio). Nota com a chave
    já gravada na mesma empresa substitui a anterior e os itens dela (REQ-110). Levanta SemAnaliseLiberada antes
    de gravar qualquer coisa (REQ-112).

    Devolve {"envio_id", "resumo": blocos das competências recebidas (como em `listar_competencias`), "nao_lidos"}.
    """
    aprovado = enquadramento_aprovado(con, empresa_id)
    nao_lidos = list(nao_lidos)
    com_chave = []
    for nota in notas:
        motivo = _motivo_nao_gravavel(nota)
        if motivo:
            nao_lidos.append({"arquivo": f"nota {nota.numero or 'sem número'}", "motivo": motivo})
        else:
            com_chave.append(nota)
    conferidos = iter(conferir_notas(com_chave, aprovado)["itens"])   # mesma ordem: nota por nota, item por item
    indice = _Indice(aprovado)    # o mesmo casamento da conferência, para ligar o item ao produto aprovado
    competencias = []
    with con:
        envio_id = con.execute("INSERT INTO envio_nota (empresa_id, arquivos, nao_lidos) VALUES (?, ?, ?)",
                               (empresa_id, arquivos, json.dumps(nao_lidos, ensure_ascii=False))).lastrowid
        for nota in com_chave:
            competencia = nota.competencia or SEM_DATA
            if competencia not in competencias:
                competencias.append(competencia)
            antiga = con.execute("SELECT id FROM nota_fiscal WHERE empresa_id = ? AND chave = ?",
                                 (empresa_id, nota.chave)).fetchone()
            if antiga:
                con.execute("DELETE FROM item_nota WHERE nota_id = ?", antiga)
                con.execute("DELETE FROM nota_fiscal WHERE id = ?", antiga)
            nota_id = con.execute(
                "INSERT INTO nota_fiscal (empresa_id, envio_id, chave, direcao, modelo, numero, competencia, "
                "data_emissao, uf_origem, uf_destino) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (empresa_id, envio_id, nota.chave, "ENTRADA" if nota.tipo == "0" else "SAIDA", nota.modelo,
                 nota.numero, competencia, nota.data_emissao or None, nota.uf_origem or None,
                 nota.uf_destino or None)).lastrowid
            for it in nota.itens:
                c = next(conferidos)
                con.execute(
                    "INSERT INTO item_nota (nota_id, produto_id, numero, codigo, descricao, ncm, cfop, gtin, unidade, "
                    "quantidade, valor, icms, ipi, pis, cofins, cst_emitido, cclasstrib_emitido, cclasstrib_aprovado, "
                    "enquadramento_aprovado, codigo_aprovado, casou_por, situacao) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (nota_id,
                     indice.achar(it.codigo, it.ncm, it.descricao)[0]["produto_id"] if c["casou_por"] else None,
                     it.numero, it.codigo, it.descricao, it.ncm, it.cfop, it.ean or None, it.unidade or None,
                     str(it.quantidade), str(it.valor_produto), str(it.icms), str(it.ipi), str(it.pis),
                     str(it.cofins), c["cst_emitido"], c["cclasstrib_emitido"], c["cclasstrib_aprovado"],
                     c["enquadramento_aprovado"], c["codigo_aprovado"], c["casou_por"], c["situacao"]))
    todas = {b["competencia"]: b for b in listar_competencias(con, empresa_id)}
    return {"envio_id": envio_id, "resumo": [todas[c] for c in _ordenar(competencias)], "nao_lidos": nao_lidos}


# ---------------------------------------------------------------- consulta (REQ-113, REQ-119)

def _ordenar(competencias) -> list[str]:
    """A mais recente primeiro; "sem data" no fim."""
    unicas = set(competencias)
    return sorted(unicas - {SEM_DATA}, reverse=True) + ([SEM_DATA] if SEM_DATA in unicas else [])


def _itens(con: sqlite3.Connection, empresa_id: int, competencia: str | None = None) -> list[dict]:
    linhas = con.execute(
        "SELECT n.competencia, n.numero, n.modelo, n.chave, i.numero, i.codigo, i.descricao, i.ncm, i.cst_emitido, "
        "i.cclasstrib_emitido, i.cclasstrib_aprovado, i.enquadramento_aprovado, i.codigo_aprovado, i.casou_por, "
        "i.situacao FROM item_nota i JOIN nota_fiscal n ON n.id = i.nota_id "
        "WHERE n.empresa_id = ? AND (? IS NULL OR n.competencia = ?) ORDER BY n.competencia, n.id, i.numero",
        (empresa_id, competencia, competencia)).fetchall()
    campos = ("competencia", "nota", "modelo", "chave", "item", "codigo", "descricao", "ncm", "cst_emitido",
              "cclasstrib_emitido", "cclasstrib_aprovado", "enquadramento_aprovado", "codigo_aprovado", "casou_por",
              "situacao")
    return [{k: "" if v is None else v for k, v in zip(campos, linha)} for linha in linhas]


def _em_palavras(situacao: str) -> dict:
    return {"situacao_em_palavras": SITUACAO_EM_PALAVRAS[situacao], "o_que_fazer": O_QUE_FAZER[situacao]}


def _produtos_novos(itens: list[dict]) -> list[dict]:
    """Itens sem cClassTrib aprovado, um por produto, como em conferencia_mensal.conferir_notas (REQ-105)."""
    novos: dict = {}
    for i in itens:
        if i["cclasstrib_aprovado"]:
            continue
        chave = _codigo(i["codigo"]) or (_ncm(i["ncm"]), _normalizar(i["descricao"]))
        novo = novos.setdefault(chave, {"codigo": i["codigo"], "descricao": i["descricao"], "ncm": i["ncm"],
                                        "cclasstrib_emitido": i["cclasstrib_emitido"], "notas": []})
        if i["nota"] not in novo["notas"]:
            novo["notas"].append(i["nota"])
    return list(novos.values())


def _blocos(con: sqlite3.Connection, empresa_id: int, competencia: str | None = None) -> list[dict]:
    """Resumo por competência (formato do REQ-106), com a situação em palavras nas pendências, a data do último
    envio e quantos produtos novos."""
    itens = _itens(con, empresa_id, competencia)
    notas_por_mes: dict[str, set] = {}
    for i in itens:
        notas_por_mes.setdefault(i["competencia"], set()).add(i["chave"])
    for comp, chave in con.execute("SELECT competencia, chave FROM nota_fiscal WHERE empresa_id = ? AND "
                                   "(? IS NULL OR competencia = ?)", (empresa_id, competencia, competencia)):
        notas_por_mes.setdefault(comp, set()).add(chave)          # nota sem item também conta
    enviado = dict(con.execute(
        "SELECT n.competencia, MAX(e.enviado_em) FROM nota_fiscal n JOIN envio_nota e ON e.id = n.envio_id "
        "WHERE n.empresa_id = ? GROUP BY n.competencia", (empresa_id,)).fetchall())
    blocos = []
    for b in _resumo(itens, notas_por_mes):
        do_mes = [i for i in itens if i["competencia"] == b["competencia"]]
        b["pendencias"] = [{**p, **_em_palavras(p["situacao"])} for p in b["pendencias"]]
        b["produtos_novos"] = len(_produtos_novos(do_mes))
        b["enviado_em"] = para_brasilia(enviado.get(b["competencia"]))
        blocos.append(b)
    ordem = _ordenar(b["competencia"] for b in blocos)
    return sorted(blocos, key=lambda b: ordem.index(b["competencia"]))


def listar_competencias(con: sqlite3.Connection, empresa_id: int) -> list[dict]:
    """As competências gravadas do cliente, a mais recente primeiro, com o resumo de cada uma (REQ-113)."""
    return _blocos(con, empresa_id)


def _numero_da_nota(numero: str) -> tuple:
    """nNF como número quando for só dígitos ("999" antes de "1000"); o resto depois, em ordem de texto."""
    return (0, int(numero), "") if numero.isdigit() else (1, 0, numero)


def detalhe_competencia(con: sqlite3.Connection, empresa_id: int, competencia: str) -> dict | None:
    """Itens fora do OK, produtos novos e arquivos não lidos dos envios da competência; None se não houver notas."""
    blocos = _blocos(con, empresa_id, competencia)
    if not blocos:
        return None
    itens = _itens(con, empresa_id, competencia)
    prioridade = {s: n for n, s in enumerate(SITUACOES)}
    fora = sorted((i for i in itens if i["situacao"] != "OK"),
                  key=lambda i: (prioridade.get(i["situacao"], len(SITUACOES)), _numero_da_nota(i["nota"]), i["item"]))
    nao_lidos = []
    for (texto,) in con.execute("SELECT nao_lidos FROM envio_nota WHERE id IN (SELECT envio_id FROM nota_fiscal "
                                "WHERE empresa_id = ? AND competencia = ?) ORDER BY id", (empresa_id, competencia)):
        nao_lidos += json.loads(texto)
    return {"competencia": competencia, "resumo": blocos[0],
            "itens": [{**i, **_em_palavras(i["situacao"])} for i in fora if i["situacao"] in SITUACOES],
            "produtos_novos": _produtos_novos(itens), "nao_lidos": nao_lidos}


def produtos_novos_csv(con: sqlite3.Connection, empresa_id: int, competencia: str) -> bytes | None:
    """Planilha dos produtos novos da competência, no formato que a "Nova análise" aceita (codigo;descricao;ncm,
    ponto e vírgula e BOM, como lote.exportar_csv). None se a competência não tiver notas (REQ-119)."""
    detalhe = detalhe_competencia(con, empresa_id, competencia)
    if detalhe is None:
        return None
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    w.writerow(["codigo", "descricao", "ncm"])
    for p in detalhe["produtos_novos"]:
        w.writerow([p["codigo"], p["descricao"], p["ncm"]])
    return saida.getvalue().encode("utf-8-sig")


# ---------------------------------------------------------------- consulta do assistente de IA (REQ-117, REQ-118)

FORMATO_COMPETENCIA = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")   # [0-9]: \d aceitaria dígitos Unicode
# O mesmo aviso do portal (REQ-115): quem analisa os produtos novos é o escritório.
AVISO_PRODUTOS_NOVOS = ("Estes produtos foram vendidos no mês, mas ainda não têm código aprovado. O escritório de "
                        "contabilidade vai analisá-los e decidir o código de cada um; depois disso, eles passam a "
                        "ser conferidos.")


class CompetenciaInvalida(ValueError):
    """A competência pedida não está no formato AAAA-MM (REQ-118). A mensagem lista as competências gravadas e,
    se houver, avisa das notas sem data de emissão."""

    def __init__(self, competencias: list[str], sem_data: int = 0):
        gravadas = ", ".join(competencias) if competencias else "nenhuma ainda"
        mensagem = (f"Informe a competência no formato AAAA-MM (ano e mês, como 2026-11). "
                    f"Competências gravadas: {gravadas}.")
        if sem_data:
            mensagem += " " + _aviso_sem_data(sem_data)["aviso"]
        super().__init__(mensagem)


def _aviso_sem_data(quantidade: int) -> dict:
    if quantidade == 1:
        aviso = "Há 1 nota sem data de emissão. O escritório de contabilidade precisa conferi-la."
    else:
        aviso = f"Há {quantidade} notas sem data de emissão. O escritório de contabilidade precisa conferi-las."
    return {"quantidade": quantidade, "aviso": aviso}


def consulta_do_assistente(con: sqlite3.Connection, empresa_id: int, competencia: str = "",
                           cliente: bool = False) -> dict:
    """A conferência de uma competência para o assistente de IA (conector MCP), com os dados da tela e do portal.

    Sem competência, abre a mais recente. A competência "sem data" não é listada nem aberta; as notas sem data de
    emissão viram o aviso `notas_sem_data`. Competência sem notas, ou empresa sem notas, devolve só a mensagem e a
    lista de competências, sem contagens nem pendências (REQ-118). cliente=True (o dono do token é CLIENTE) põe o
    aviso de que o escritório vai analisar os produtos novos. Levanta CompetenciaInvalida fora do formato AAAA-MM.
    Só lê o banco.
    """
    blocos = listar_competencias(con, empresa_id)
    competencias = [b["competencia"] for b in blocos if b["competencia"] != SEM_DATA]
    sem_data = sum(b["notas"] for b in blocos if b["competencia"] == SEM_DATA)
    pedida = (competencia or "").strip()
    if pedida and not FORMATO_COMPETENCIA.fullmatch(pedida):
        raise CompetenciaInvalida(competencias, sem_data)
    pedida = pedida or (competencias[0] if competencias else "")
    if pedida in competencias:
        detalhe = detalhe_competencia(con, empresa_id, pedida)
        resumo = detalhe["resumo"]
        resposta = {
            "competencia": pedida, "notas": resumo["notas"], "itens": resumo["itens"],
            "contagens": resumo["contagens"], "tudo_certo": resumo["tudo_certo"],
            "itens_fora_do_ok": [{k: i[k] for k in ("nota", "item", "codigo", "descricao", "ncm", "situacao",
                                                    "situacao_em_palavras", "o_que_fazer", "cclasstrib_emitido",
                                                    "cclasstrib_aprovado")} for i in detalhe["itens"]],
            "produtos_novos": [{k: p[k] for k in ("codigo", "descricao", "ncm", "notas")}
                               for p in detalhe["produtos_novos"]],
            "nao_lidos": detalhe["nao_lidos"], "competencias": competencias}
        if cliente and resposta["produtos_novos"]:
            resposta["aviso_produtos_novos"] = AVISO_PRODUTOS_NOVOS
    elif not blocos:
        resposta = {"mensagem": "Ainda não há notas enviadas desta empresa.", "competencias": []}
    elif not pedida:
        resposta = {"mensagem": "Ainda não há competência com data de emissão para mostrar.", "competencias": []}
    else:
        resposta = {"mensagem": f"Não há notas enviadas na competência {pedida}.", "competencias": competencias}
    if sem_data:
        resposta["notas_sem_data"] = _aviso_sem_data(sem_data)
    return resposta
