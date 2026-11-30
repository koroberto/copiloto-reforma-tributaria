"""Banco SQLite do Copiloto (REQ-34 a REQ-38). Esquema em copiloto/schema.sql; diagrama em docs/modelo-de-dados.svg.

Só a biblioteca padrão (sqlite3): nada para instalar. Cada envio do cadastro fica gravado como chegou, com a
sugestão da IA, a conferência da tabela oficial e a decisão do contador, e pode ser reaberto depois de reiniciar.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from copiloto import cenarios
from copiloto import lote as lt
from copiloto.enquadramento import Sugestao
from copiloto.tabela_oficial import Conferencia, candidatos

SCHEMA = Path(__file__).resolve().parent / "schema.sql"
BRASILIA = timezone(timedelta(hours=-3))      # sem horário de verão desde 2019


def conectar(caminho: str | Path) -> sqlite3.Connection:
    """Abre (ou cria) o banco, aplica o esquema e grava os cenários de alíquota aprovados."""
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, check_same_thread=False)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    colunas = {c[1] for c in con.execute("PRAGMA table_info(cadastro)")}
    if "automaticos_conferidos_em" not in colunas:          # banco criado antes de 30/11 (REQ-40)
        con.execute("ALTER TABLE cadastro ADD COLUMN automaticos_conferidos_em TEXT")
    _migrar_origem_omie(con)
    with con:
        for c in cenarios.carregar():
            con.execute(
                "INSERT INTO cenario_aliquota (id, ano, nome, cbs, ibs, indicativo, fonte) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET ano=excluded.ano, nome=excluded.nome, cbs=excluded.cbs, "
                "ibs=excluded.ibs, indicativo=excluded.indicativo, fonte=excluded.fonte",
                (c.id, c.ano, c.nome, str(c.cbs), str(c.ibs), int(c.indicativo), c.fonte))
    return con


def _migrar_origem_omie(con: sqlite3.Connection) -> None:
    """Banco criado antes do conector Omie: a regra (CHECK) da origem não aceita OMIE. O SQLite não altera CHECK,
    então a tabela cadastro é refeita numa transação, com todas as linhas copiadas (REQ-48)."""
    atual = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'cadastro'").fetchone()[0]
    if "'OMIE'" in atual:
        return
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS cadastro \(.*?\n\);", SCHEMA.read_text(encoding="utf-8"), re.S).group(0)
    novo = ddl.replace("CREATE TABLE IF NOT EXISTS cadastro (", "CREATE TABLE cadastro_novo (")
    antigas = [c[1] for c in con.execute("PRAGMA table_info(cadastro)")]
    novas = re.findall(r"^\s{4}(\w+)\s", ddl, re.M)
    colunas = ", ".join(c for c in antigas if c in novas)
    con.commit()
    con.executescript(f"""PRAGMA foreign_keys = OFF;
BEGIN;
{novo}
INSERT INTO cadastro_novo ({colunas}) SELECT {colunas} FROM cadastro;
DROP TABLE cadastro;
ALTER TABLE cadastro_novo RENAME TO cadastro;
COMMIT;
PRAGMA foreign_keys = ON;""")


def obter_empresa(con: sqlite3.Connection, apelido: str, regime: str = "LUCRO_PRESUMIDO") -> int:
    apelido = apelido.strip() or "Cliente sem apelido"
    with con:
        con.execute("INSERT INTO empresa (apelido, regime) VALUES (?, ?) ON CONFLICT(apelido) DO NOTHING",
                    (apelido, regime))
    return con.execute("SELECT id FROM empresa WHERE apelido = ?", (apelido,)).fetchone()[0]


def _codigo(item: lt.ItemLote) -> str:
    return item.codigo.strip() or f"(sem código) {item.descricao.strip()}"[:200]


def salvar_cadastro(con: sqlite3.Connection, empresa_id: int, chave: str, origem: str, nome_arquivo: str,
                    ia: str, avisos: list[str], itens: list[lt.ItemLote]) -> int:
    with con:
        cur = con.execute("INSERT INTO cadastro (empresa_id, chave, origem, nome_arquivo, ia, avisos) "
                          "VALUES (?,?,?,?,?,?)",
                          (empresa_id, chave, origem, nome_arquivo, ia, json.dumps(avisos, ensure_ascii=False)))
        cadastro_id = cur.lastrowid
        for i in itens:
            con.execute(
                "INSERT INTO produto (empresa_id, codigo, descricao, ncm) VALUES (?,?,?,?) "
                "ON CONFLICT(empresa_id, codigo) DO UPDATE SET descricao=excluded.descricao, ncm=excluded.ncm",
                (empresa_id, _codigo(i), i.descricao, i.ncm or None))
            produto_id = con.execute("SELECT id FROM produto WHERE empresa_id = ? AND codigo = ?",
                                     (empresa_id, _codigo(i))).fetchone()[0]
            s, c = i.sugestao, i.conferencia
            con.execute(
                "INSERT INTO enquadramento (cadastro_id, produto_id, ordem, codigo_informado, descricao_informada, "
                "ncm_informado, erros_entrada, sugestao_ia, confianca_ia, justificativa_ia, alertas_ia, origem_ia, "
                "tabela_situacao, tabela_mensagem, status, motivo, decisao, cclasstrib, decidido_por, observacao, "
                "decidido_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, CASE WHEN ? = '' THEN NULL "
                "ELSE datetime('now') END)",
                (cadastro_id, produto_id, i.id, i.codigo, i.descricao, i.ncm_informado,
                 json.dumps(i.erros, ensure_ascii=False),
                 s.enquadramento if s else None, s.confianca if s else None, s.justificativa if s else None,
                 json.dumps(s.alertas if s else [], ensure_ascii=False), s.origem if s else None,
                 c.situacao if c else None, c.mensagem if c else None,
                 i.status, i.motivo, i.decisao, i.cclasstrib, i.decidido_por, i.observacao, i.decisao))
    return cadastro_id


def registrar_decisao(con: sqlite3.Connection, chave: str, item: lt.ItemLote) -> None:
    with con:
        con.execute(
            "UPDATE enquadramento SET decisao = ?, cclasstrib = ?, decidido_por = ?, observacao = ?, "
            "decidido_em = CASE WHEN ? = '' THEN NULL ELSE datetime('now') END "
            "WHERE ordem = ? AND cadastro_id = (SELECT id FROM cadastro WHERE chave = ?)",
            (item.decisao, item.cclasstrib, item.decidido_por, item.observacao, item.decisao, item.id, chave))


def registrar_conferencia(con: sqlite3.Connection, chave: str, conferido: bool) -> None:
    """Contador confirmou (ou desfez) a conferência dos aprovados pela regra (REQ-40)."""
    with con:
        con.execute("UPDATE cadastro SET automaticos_conferidos_em = CASE WHEN ? THEN datetime('now') ELSE NULL END "
                    "WHERE chave = ?", (1 if conferido else 0, chave))


def carregar_cadastro(con: sqlite3.Connection, chave: str) -> dict | None:
    """Reabre um envio gravado. A verificação da entrada é refeita pelo mesmo código (é determinística)."""
    cab = con.execute("SELECT id, nome_arquivo, ia, avisos, automaticos_conferidos_em FROM cadastro WHERE chave = ?",
                      (chave,)).fetchone()
    if cab is None:
        return None
    linhas = con.execute(
        "SELECT ordem, codigo_informado, descricao_informada, ncm_informado, sugestao_ia, confianca_ia, "
        "justificativa_ia, alertas_ia, origem_ia, tabela_situacao, tabela_mensagem, status, motivo, decisao, "
        "cclasstrib, decidido_por, observacao FROM enquadramento WHERE cadastro_id = ? ORDER BY ordem",
        (cab[0],)).fetchall()
    itens = lt.preparar([{"codigo": l[1], "descricao": l[2], "ncm": l[3]} for l in linhas])
    for item, l in zip(itens, linhas):
        (item.id, _, _, _, sug, conf, just, alertas, origem, situacao, mensagem, status, motivo, decisao,
         cclasstrib, decidido_por, observacao) = l
        if sug:
            item.sugestao = Sugestao(sug, conf or "", just or "", origem or "", json.loads(alertas or "[]"))
        if situacao:
            item.conferencia = Conferencia(situacao, mensagem or "", candidatos(item.ncm))
        item.status, item.motivo = status, motivo or ""
        item.decisao, item.cclasstrib, item.decidido_por = decisao or "", cclasstrib or "", decidido_por or ""
        item.observacao = observacao or ""
    return {"nome": cab[1], "ia": cab[2], "avisos": json.loads(cab[3]), "itens": itens,
            "automaticos_conferidos": cab[4] is not None}


# ---------------------------------------------------------------- homepage: histórico e clientes (REQ-41 a 43)

def para_brasilia(utc: str | None) -> str:
    """'2026-12-01 01:30:00' (UTC, como o SQLite grava) → '30/11/2026 22:30' (Brasília)."""
    if not utc:
        return ""
    momento = datetime.strptime(utc, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return momento.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M")


def listar_analises(con: sqlite3.Connection, empresa_id: int | None = None, limite: int = 200) -> list[dict]:
    """Análises (envios) da mais recente para a mais antiga, com as contagens e a situação."""
    linhas = con.execute(
        "SELECT c.chave, e.id, e.apelido, c.origem, c.nome_arquivo, c.ia, c.criado_em, c.automaticos_conferidos_em, "
        "COUNT(q.id), COALESCE(SUM(q.decidido_por = 'automático'), 0), COALESCE(SUM(q.decidido_por = 'contador'), 0), "
        "COALESCE(SUM(COALESCE(q.decisao, '') = ''), 0) "
        "FROM cadastro c JOIN empresa e ON e.id = c.empresa_id LEFT JOIN enquadramento q ON q.cadastro_id = c.id "
        "WHERE (? IS NULL OR c.empresa_id = ?) GROUP BY c.id ORDER BY c.criado_em DESC, c.id DESC LIMIT ?",
        (empresa_id, empresa_id, limite)).fetchall()
    analises = []
    for (chave, eid, apelido, origem, arquivo, ia, criado, conferido, produtos, regra, contador, pendentes) in linhas:
        situacao = ("EM_REVISAO" if pendentes else "FALTA_CONFERIR" if regra and not conferido else "PRONTA")
        analises.append({"chave": chave, "empresa_id": eid, "cliente": apelido, "origem": origem, "arquivo": arquivo,
                         "ia": ia, "data": para_brasilia(criado), "produtos": produtos, "pela_regra": regra,
                         "pelo_contador": contador, "pendentes": pendentes, "conferido": conferido is not None,
                         "situacao": situacao})
    return analises


def listar_clientes(con: sqlite3.Connection) -> list[dict]:
    """Clientes com pelo menos uma análise, do que teve análise mais recente para o mais antigo."""
    linhas = con.execute(
        "SELECT e.id, e.apelido, e.regime, COUNT(c.id), "
        "(SELECT COUNT(*) FROM produto p WHERE p.empresa_id = e.id), MAX(c.criado_em) "
        "FROM empresa e JOIN cadastro c ON c.empresa_id = e.id GROUP BY e.id ORDER BY MAX(c.criado_em) DESC").fetchall()
    return [{"id": i, "apelido": a, "regime": r, "analises": n, "produtos": p, "ultima": para_brasilia(u)}
            for i, a, r, n, p, u in linhas]
