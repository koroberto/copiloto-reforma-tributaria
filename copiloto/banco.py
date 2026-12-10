"""Banco SQLite do Copiloto (REQ-34 a REQ-38). Esquema em copiloto/schema.sql; diagrama em docs/modelo-de-dados.svg.

Só a biblioteca padrão (sqlite3): nada para instalar. Cada envio do cadastro fica gravado como chegou, com a
sugestão da IA, a conferência da tabela oficial e a decisão do contador, e pode ser reaberto depois de reiniciar.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from copiloto import cenarios
from copiloto import lote as lt
from copiloto.enquadramento import Sugestao
from copiloto.tabela_oficial import Conferencia, candidatos

SCHEMA = Path(__file__).resolve().parent / "schema.sql"
BRASILIA = timezone(timedelta(hours=-3))      # sem horário de verão desde 2019
ESCRITORIO_DEMO = "Grupo 4 (demonstração)"    # dono dos dados de antes do login (REQ-94)


def conectar(caminho: str | Path) -> sqlite3.Connection:
    """Abre (ou cria) o banco, aplica o esquema e grava os cenários de alíquota aprovados."""
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, check_same_thread=False)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    colunas = {c[1] for c in con.execute("PRAGMA table_info(cadastro)")}
    if "automaticos_conferidos_em" not in colunas:          # banco criado antes de 30/11 (REQ-40)
        con.execute("ALTER TABLE cadastro ADD COLUMN automaticos_conferidos_em TEXT")
    _refazer_cadastro(con)
    _migrar_escritorios(con)
    colunas = {c[1] for c in con.execute("PRAGMA table_info(enquadramento)")}   # banco criado antes de 09/12 (REQ-60)
    if "sugestao_ia_original" not in colunas:
        con.execute("ALTER TABLE enquadramento ADD COLUMN sugestao_ia_original TEXT")
    if "duvida" not in colunas:
        con.execute("ALTER TABLE enquadramento ADD COLUMN duvida INTEGER NOT NULL DEFAULT 0")
    if "receita" not in colunas:
        con.execute("ALTER TABLE enquadramento ADD COLUMN receita TEXT")
    if "demonstracao" not in {c[1] for c in con.execute("PRAGMA table_info(integracao)")}:   # antes de 10/12 (REQ-76)
        con.execute("ALTER TABLE integracao ADD COLUMN demonstracao INTEGER NOT NULL DEFAULT 0")
    _refazer_notas(con)
    with con:
        for c in cenarios.carregar():
            con.execute(
                "INSERT INTO cenario_aliquota (id, ano, nome, cbs, ibs, indicativo, fonte) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET ano=excluded.ano, nome=excluded.nome, cbs=excluded.cbs, "
                "ibs=excluded.ibs, indicativo=excluded.indicativo, fonte=excluded.fonte",
                (c.id, c.ano, c.nome, str(c.cbs), str(c.ibs), int(c.indicativo), c.fonte))
    return con


def _refazer_cadastro(con: sqlite3.Connection) -> None:
    """Banco criado antes do conector Omie (REQ-48) ou do Jev (REQ-84): a regra (CHECK) da origem não aceita OMIE ou
    a da IA não aceita jev. O SQLite não altera CHECK, então a tabela cadastro é refeita numa transação, com todas
    as linhas copiadas."""
    atual = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'cadastro'").fetchone()[0]
    if "'OMIE'" in atual and "'jev'" in atual:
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


def _refazer_notas(con: sqlite3.Connection) -> None:
    """Banco de antes da conferência mensal gravada (REQ-109): nota_fiscal e item_nota eram previstas, com a chave
    única no banco todo e sem envio nem situação. As duas tabelas são refeitas numa transação, com as linhas que
    houver copiadas nas colunas que continuam."""
    if "envio_id" in {c[1] for c in con.execute("PRAGMA table_info(nota_fiscal)")}:
        return
    esquema = SCHEMA.read_text(encoding="utf-8")
    partes = []
    for tabela in ("nota_fiscal", "item_nota"):
        ddl = re.search(rf"CREATE TABLE IF NOT EXISTS {tabela} \(.*?\n\);", esquema, re.S).group(0)
        antigas = [c[1] for c in con.execute(f"PRAGMA table_info({tabela})")]
        colunas = ", ".join(c for c in antigas if c in re.findall(r"^\s{4}(\w+)\s", ddl, re.M))
        partes.append(f"""{ddl.replace(f"CREATE TABLE IF NOT EXISTS {tabela} (", f"CREATE TABLE {tabela}_nova (")}
INSERT INTO {tabela}_nova ({colunas}) SELECT {colunas} FROM {tabela};""")
    con.commit()
    con.executescript(f"""PRAGMA foreign_keys = OFF;
BEGIN;
{partes[0]}
{partes[1]}
DROP TABLE item_nota;
DROP TABLE nota_fiscal;
ALTER TABLE nota_fiscal_nova RENAME TO nota_fiscal;
ALTER TABLE item_nota_nova RENAME TO item_nota;
COMMIT;
PRAGMA foreign_keys = ON;""")


def escritorio_padrao(con: sqlite3.Connection) -> int:
    """Escritório de demonstração: recebe os dados de antes do login e o que for gravado sem escritório (REQ-94)."""
    with con:
        con.execute("INSERT INTO escritorio (nome) VALUES (?) ON CONFLICT(nome) DO NOTHING", (ESCRITORIO_DEMO,))
    return con.execute("SELECT id FROM escritorio WHERE nome = ?", (ESCRITORIO_DEMO,)).fetchone()[0]


def _migrar_escritorios(con: sqlite3.Connection) -> None:
    """Banco de antes do login: a empresa não tinha escritório e o apelido era único no banco inteiro. A tabela é
    refeita com o escritório de demonstração, com os mesmos ids (as análises continuam ligadas) (REQ-94)."""
    if "escritorio_id" not in {c[1] for c in con.execute("PRAGMA table_info(empresa)")}:
        demo = escritorio_padrao(con)
        ddl = re.search(r"CREATE TABLE IF NOT EXISTS empresa \(.*?\n\);", SCHEMA.read_text(encoding="utf-8"),
                        re.S).group(0)
        novo = ddl.replace("CREATE TABLE IF NOT EXISTS empresa (", "CREATE TABLE empresa_nova (")
        con.commit()
        con.executescript(f"""PRAGMA foreign_keys = OFF;
BEGIN;
{novo}
INSERT INTO empresa_nova (id, escritorio_id, apelido, regime, uf, criada_em)
    SELECT id, {int(demo)}, apelido, regime, uf, criada_em FROM empresa;
DROP TABLE empresa;
ALTER TABLE empresa_nova RENAME TO empresa;
COMMIT;
PRAGMA foreign_keys = ON;""")
    if "escritorio_id" not in {c[1] for c in con.execute("PRAGMA table_info(integracao)")}:
        con.execute("ALTER TABLE integracao ADD COLUMN escritorio_id INTEGER REFERENCES escritorio(id)")
    if con.execute("SELECT 1 FROM integracao WHERE escritorio_id IS NULL LIMIT 1").fetchone():
        demo = escritorio_padrao(con)
        with con:
            con.execute("UPDATE integracao SET escritorio_id = ? WHERE escritorio_id IS NULL", (demo,))


def obter_empresa(con: sqlite3.Connection, apelido: str, regime: str = "LUCRO_PRESUMIDO",
                  escritorio_id: int | None = None) -> int:
    """Id do cliente pelo apelido dentro do escritório; cria se não existir. Sem escritório: o de demonstração."""
    apelido = apelido.strip() or "Cliente sem apelido"
    escritorio_id = escritorio_id or escritorio_padrao(con)
    with con:
        con.execute("INSERT INTO empresa (escritorio_id, apelido, regime) VALUES (?, ?, ?) "
                    "ON CONFLICT(escritorio_id, apelido) DO NOTHING", (escritorio_id, apelido, regime))
    return con.execute("SELECT id FROM empresa WHERE escritorio_id = ? AND apelido = ?",
                       (escritorio_id, apelido)).fetchone()[0]


def escritorio_da_empresa(con: sqlite3.Connection, empresa_id: int) -> int | None:
    linha = con.execute("SELECT escritorio_id FROM empresa WHERE id = ?", (empresa_id,)).fetchone()
    return linha[0] if linha else None


def dono_do_cadastro(con: sqlite3.Connection, chave: str) -> tuple[int, int] | None:
    """(escritório, empresa) da análise, para conferir quem pode abrir (REQ-89, REQ-90)."""
    linha = con.execute("SELECT e.escritorio_id, e.id FROM cadastro c JOIN empresa e ON e.id = c.empresa_id "
                        "WHERE c.chave = ?", (chave,)).fetchone()
    return (linha[0], linha[1]) if linha else None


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
                "sugestao_ia_original, duvida, receita, "
                "decidido_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, CASE WHEN ? = '' THEN NULL "
                "ELSE datetime('now') END)",
                (cadastro_id, produto_id, i.id, i.codigo, i.descricao, i.ncm_informado,
                 json.dumps(i.erros, ensure_ascii=False),
                 s.enquadramento if s else None, s.confianca if s else None, s.justificativa if s else None,
                 json.dumps(s.alertas if s else [], ensure_ascii=False), s.origem if s else None,
                 c.situacao if c else None, c.mensagem if c else None,
                 i.status, i.motivo, i.decisao, i.cclasstrib, i.decidido_por, i.observacao,
                 i.sugestao_ia or None, int(i.duvida), None if i.receita is None else str(i.receita), i.decisao))
    return cadastro_id


def registrar_decisao(con: sqlite3.Connection, chave: str, item: lt.ItemLote) -> None:
    with con:
        con.execute(
            "UPDATE enquadramento SET decisao = ?, cclasstrib = ?, decidido_por = ?, observacao = ?, duvida = ?, "
            "decidido_em = CASE WHEN ? = '' THEN NULL ELSE datetime('now') END "
            "WHERE ordem = ? AND cadastro_id = (SELECT id FROM cadastro WHERE chave = ?)",
            (item.decisao, item.cclasstrib, item.decidido_por, item.observacao, int(item.duvida), item.decisao,
             item.id, chave))


def registrar_conferencia(con: sqlite3.Connection, chave: str, conferido: bool) -> None:
    """Contador confirmou (ou desfez) a conferência dos aprovados pela regra (REQ-40)."""
    with con:
        con.execute("UPDATE cadastro SET automaticos_conferidos_em = CASE WHEN ? THEN datetime('now') ELSE NULL END "
                    "WHERE chave = ?", (1 if conferido else 0, chave))


def carregar_cadastro(con: sqlite3.Connection, chave: str) -> dict | None:
    """Reabre um envio gravado. A verificação da entrada é refeita pelo mesmo código (é determinística)."""
    cab = con.execute("SELECT c.id, c.nome_arquivo, c.ia, c.avisos, c.automaticos_conferidos_em, e.apelido, "
                      "e.escritorio_id, e.id "
                      "FROM cadastro c JOIN empresa e ON e.id = c.empresa_id WHERE c.chave = ?", (chave,)).fetchone()
    if cab is None:
        return None
    linhas = con.execute(
        "SELECT ordem, codigo_informado, descricao_informada, ncm_informado, sugestao_ia, confianca_ia, "
        "justificativa_ia, alertas_ia, origem_ia, tabela_situacao, tabela_mensagem, status, motivo, decisao, "
        "cclasstrib, decidido_por, observacao, sugestao_ia_original, duvida, receita FROM enquadramento "
        "WHERE cadastro_id = ? ORDER BY ordem",
        (cab[0],)).fetchall()
    itens = lt.preparar([{"codigo": l[1], "descricao": l[2], "ncm": l[3]} for l in linhas])
    for item, l in zip(itens, linhas):
        (item.id, _, _, _, sug, conf, just, alertas, origem, situacao, mensagem, status, motivo, decisao,
         cclasstrib, decidido_por, observacao, sug_original, duvida, receita) = l
        if sug:
            item.sugestao = Sugestao(sug, conf or "", just or "", origem or "", json.loads(alertas or "[]"))
        if situacao:
            item.conferencia = Conferencia(situacao, mensagem or "", candidatos(item.ncm))
        item.status, item.motivo = status, motivo or ""
        item.decisao, item.cclasstrib, item.decidido_por = decisao or "", cclasstrib or "", decidido_por or ""
        item.observacao = observacao or ""
        item.sugestao_ia, item.duvida = sug_original or (sug or ""), bool(duvida)
        item.receita = Decimal(receita) if receita else None
    return {"nome": cab[1], "ia": cab[2], "avisos": json.loads(cab[3]), "itens": itens,
            "automaticos_conferidos": cab[4] is not None, "empresa": cab[5], "escritorio_id": cab[6],
            "empresa_id": cab[7]}


# ---------------------------------------------------------------- homepage: histórico e clientes (REQ-41 a 43)

def para_brasilia(utc: str | None) -> str:
    """'2026-12-01 01:30:00' (UTC, como o SQLite grava) → '30/11/2026 22:30' (Brasília)."""
    if not utc:
        return ""
    momento = datetime.strptime(utc, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return momento.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M")


def listar_analises(con: sqlite3.Connection, empresa_id: int | None = None, limite: int = 200,
                    escritorio_id: int | None = None) -> list[dict]:
    """Análises (envios) da mais recente para a mais antiga, com as contagens e a situação. Com escritório, só as
    dele (REQ-89)."""
    linhas = con.execute(
        "SELECT c.chave, e.id, e.apelido, c.origem, c.nome_arquivo, c.ia, c.criado_em, c.automaticos_conferidos_em, "
        "COUNT(q.id), COALESCE(SUM(q.decidido_por = 'automático'), 0), COALESCE(SUM(q.decidido_por = 'contador'), 0), "
        "COALESCE(SUM(COALESCE(q.decisao, '') = ''), 0) "
        "FROM cadastro c JOIN empresa e ON e.id = c.empresa_id LEFT JOIN enquadramento q ON q.cadastro_id = c.id "
        "WHERE (? IS NULL OR c.empresa_id = ?) AND (? IS NULL OR e.escritorio_id = ?) "
        "GROUP BY c.id ORDER BY c.criado_em DESC, c.id DESC LIMIT ?",
        (empresa_id, empresa_id, escritorio_id, escritorio_id, limite)).fetchall()
    analises = []
    for (chave, eid, apelido, origem, arquivo, ia, criado, conferido, produtos, regra, contador, pendentes) in linhas:
        situacao = ("EM_REVISAO" if pendentes else "FALTA_CONFERIR" if regra and not conferido else "PRONTA")
        analises.append({"chave": chave, "empresa_id": eid, "cliente": apelido, "origem": origem, "arquivo": arquivo,
                         "ia": ia, "data": para_brasilia(criado), "produtos": produtos, "pela_regra": regra,
                         "pelo_contador": contador, "pendentes": pendentes, "conferido": conferido is not None,
                         "situacao": situacao})
    return analises


def _resumo_clientes(con: sqlite3.Connection, escritorio_id: int | None = None) -> list[dict]:
    """Cada cliente com a situação da análise mais recente dele (REQ-62). Uma consulta só, para muitos clientes."""
    linhas = con.execute(
        "WITH st AS (SELECT c.id AS cid, c.empresa_id, c.chave, c.criado_em, c.automaticos_conferidos_em AS conf, "
        "  COALESCE(SUM(q.decidido_por = 'automático'), 0) AS regra, "
        "  COALESCE(SUM(COALESCE(q.decisao, '') = ''), 0) AS pendentes, COUNT(q.id) AS itens "
        "  FROM cadastro c LEFT JOIN enquadramento q ON q.cadastro_id = c.id GROUP BY c.id), "
        "ult AS (SELECT st.*, ROW_NUMBER() OVER (PARTITION BY empresa_id ORDER BY criado_em DESC, cid DESC) AS rn, "
        "  COUNT(*) OVER (PARTITION BY empresa_id) AS analises FROM st) "
        "SELECT e.id, e.apelido, e.regime, u.analises, "
        "(SELECT COUNT(*) FROM produto p WHERE p.empresa_id = e.id), u.criado_em, u.chave, u.pendentes, u.regra, "
        "u.conf, u.itens "
        "FROM empresa e JOIN ult u ON u.empresa_id = e.id AND u.rn = 1 WHERE (? IS NULL OR e.escritorio_id = ?) "
        "ORDER BY u.criado_em DESC, u.cid DESC", (escritorio_id, escritorio_id)
    ).fetchall()
    clientes = []
    for eid, apelido, regime, analises, produtos, criado, chave, pendentes, regra, conf, itens in linhas:
        situacao = "EM_REVISAO" if pendentes else "FALTA_CONFERIR" if regra and not conf else "PRONTA"
        clientes.append({"id": eid, "apelido": apelido, "regime": regime, "analises": analises, "produtos": produtos,
                         "ultima": para_brasilia(criado), "criado_utc": criado, "chave_ultima": chave,
                         "itens_ultima": itens, "pendentes": pendentes, "situacao": situacao})
    return clientes


def cliente_sem_analise(con: sqlite3.Connection, empresa_id: int, escritorio_id: int | None = None) -> dict | None:
    """Cliente criado sem análise (ex.: na integração), no mesmo formato da lista de clientes."""
    linha = con.execute("SELECT id, apelido, regime FROM empresa WHERE id = ? AND (? IS NULL OR escritorio_id = ?)",
                        (empresa_id, escritorio_id, escritorio_id)).fetchone()
    if linha is None:
        return None
    return {"id": linha[0], "apelido": linha[1], "regime": linha[2], "analises": 0, "produtos": 0, "ultima": "",
            "criado_utc": None, "chave_ultima": None, "itens_ultima": 0, "pendentes": 0, "situacao": None}


def listar_clientes(con: sqlite3.Connection, escritorio_id: int | None = None) -> list[dict]:
    """Clientes com pelo menos uma análise, do que teve análise mais recente para o mais antigo."""
    return _resumo_clientes(con, escritorio_id)


def _normalizar(texto: str) -> str:
    """Para a busca: sem acento e sem diferença de maiúsculas (REQ-61)."""
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if unicodedata.category(c) != "Mn")


ORDENS = ("recentes", "nome", "pendencias")
FILTROS = ("todos", "pendentes", "prontos")


def painel_clientes(con: sqlite3.Connection, busca: str = "", filtro: str = "todos", ordem: str = "recentes",
                    pagina: int = 1, por_pagina: int = 20, escritorio_id: int | None = None) -> dict:
    """Lista de clientes da página inicial: busca, filtro com contagem, ordem e páginas de 20 (REQ-61 a REQ-63)."""
    termo = _normalizar(busca.strip())
    achados = [c for c in _resumo_clientes(con, escritorio_id) if not termo or termo in _normalizar(c["apelido"])]
    contagem = {"todos": len(achados), "pendentes": sum(c["situacao"] != "PRONTA" for c in achados),
                "prontos": sum(c["situacao"] == "PRONTA" for c in achados)}
    if filtro == "pendentes":
        achados = [c for c in achados if c["situacao"] != "PRONTA"]
    elif filtro == "prontos":
        achados = [c for c in achados if c["situacao"] == "PRONTA"]
    if ordem == "nome":
        achados.sort(key=lambda c: _normalizar(c["apelido"]))
    elif ordem == "pendencias":
        peso = {"EM_REVISAO": 0, "FALTA_CONFERIR": 1, "PRONTA": 2}
        achados.sort(key=lambda c: (peso[c["situacao"]], -c["pendentes"]))
    total = len(achados)
    paginas = max(1, -(-total // por_pagina))
    pagina = min(max(1, pagina), paginas)
    inicio = (pagina - 1) * por_pagina
    return {"clientes": achados[inicio:inicio + por_pagina], "total": total, "pagina": pagina, "paginas": paginas,
            "por_pagina": por_pagina, "contagem": contagem}


def para_continuar(con: sqlite3.Connection, limite: int = 5, escritorio_id: int | None = None) -> dict:
    """Análises que ainda precisam de alguém, uma por cliente (a mais recente dele), da mais nova à mais antiga (REQ-64)."""
    abertas = [c for c in _resumo_clientes(con, escritorio_id) if c["situacao"] != "PRONTA"]
    return {"total": len(abertas),
            "analises": [{"chave": c["chave_ultima"], "empresa_id": c["id"], "cliente": c["apelido"],
                          "data": c["ultima"], "produtos": c["itens_ultima"], "pendentes": c["pendentes"],
                          "situacao": c["situacao"]} for c in abertas[:limite]]}


# ---------------------------------------------------------------- envio ao ERP, simulado (REQ-69)

def _empresa_do_cadastro(con: sqlite3.Connection, chave: str) -> tuple[int, int]:
    linha = con.execute("SELECT id, empresa_id FROM cadastro WHERE chave = ?", (chave,)).fetchone()
    if linha is None:
        raise KeyError(chave)
    return linha


def estado_erp(con: sqlite3.Connection, chave: str, erp: str) -> dict[str, str]:
    """Cadastro do ERP simulado do cliente desta análise: código do produto → cClassTrib."""
    _, empresa_id = _empresa_do_cadastro(con, chave)
    return dict(con.execute("SELECT codigo, cclasstrib FROM erp_simulado_produto WHERE empresa_id = ? AND erp = ?",
                            (empresa_id, erp)).fetchall())


def registrar_envio_erp(con: sqlite3.Connection, chave: str, erp: str, envio: dict, estado: dict[str, str]) -> None:
    cadastro_id, empresa_id = _empresa_do_cadastro(con, chave)
    with con:
        con.execute("INSERT INTO envio_erp (cadastro_id, erp, protocolo, enviado_em, atualizados, sem_mudanca, erros, "
                    "resultados) VALUES (?,?,?,?,?,?,?,?)",
                    (cadastro_id, erp, envio["protocolo"], envio["enviado_em"], envio["atualizados"],
                     envio["sem_mudanca"], envio["erros"], json.dumps(envio["resultados"], ensure_ascii=False)))
        con.executemany("INSERT INTO erp_simulado_produto (empresa_id, erp, codigo, cclasstrib) VALUES (?,?,?,?) "
                        "ON CONFLICT(empresa_id, erp, codigo) DO UPDATE SET cclasstrib = excluded.cclasstrib",
                        [(empresa_id, erp, c, v) for c, v in estado.items()])


def envios_erp(con: sqlite3.Connection, chave: str) -> list[dict]:
    """Envios desta análise, do mais recente para o mais antigo."""
    linhas = con.execute(
        "SELECT v.erp, v.protocolo, v.enviado_em, v.atualizados, v.sem_mudanca, v.erros FROM envio_erp v "
        "JOIN cadastro c ON c.id = v.cadastro_id WHERE c.chave = ? ORDER BY v.enviado_em DESC, v.id DESC",
        (chave,)).fetchall()
    return [{"erp": e, "protocolo": p, "enviado_em": para_brasilia(t), "atualizados": a, "sem_mudanca": s,
             "erros": x} for e, p, t, a, s, x in linhas]


# ---------------------------------------------------------------- integrações com o ERP (REQ-70 a REQ-75)
# A credencial cifrada só sai por credencial_integracao(); as outras funções nunca a devolvem.

def criar_integracao(con: sqlite3.Connection, nome: str, sistema: str, credencial: str, final_chave: str,
                     produtos: int | None, demonstracao: bool = False, escritorio_id: int | None = None) -> int:
    escritorio_id = escritorio_id or escritorio_padrao(con)
    with con:
        return con.execute("INSERT INTO integracao (escritorio_id, nome, sistema, credencial, final_chave, produtos, "
                           "testada_em, demonstracao) VALUES (?,?,?,?,?,?, datetime('now'), ?)",
                           (escritorio_id, nome, sistema, credencial, final_chave, produtos,
                            int(demonstracao))).lastrowid


def trocar_credencial(con: sqlite3.Connection, iid: int, credencial: str, final_chave: str, produtos: int) -> None:
    with con:
        con.execute("UPDATE integracao SET credencial = ?, final_chave = ?, produtos = ?, testada_em = datetime('now') "
                    "WHERE id = ?", (credencial, final_chave, produtos, iid))


def registrar_teste_integracao(con: sqlite3.Connection, iid: int, produtos: int) -> None:
    with con:
        con.execute("UPDATE integracao SET produtos = ?, testada_em = datetime('now') WHERE id = ?", (produtos, iid))


def credencial_integracao(con: sqlite3.Connection, iid: int) -> str | None:
    linha = con.execute("SELECT credencial FROM integracao WHERE id = ?", (iid,)).fetchone()
    return linha[0] if linha else None


def _integracoes(con: sqlite3.Connection, onde: str = "", args: tuple = ()) -> list[dict]:
    linhas = con.execute(f"SELECT id, nome, sistema, final_chave, produtos, testada_em, criada_em, demonstracao "
                         f"FROM integracao {onde} ORDER BY nome COLLATE NOCASE, id", args).fetchall()
    vinculos: dict[int, list[dict]] = {}
    for iid, eid, apelido in con.execute("SELECT ci.integracao_id, e.id, e.apelido FROM cliente_integracao ci "
                                         "JOIN empresa e ON e.id = ci.empresa_id ORDER BY e.apelido COLLATE NOCASE"):
        vinculos.setdefault(iid, []).append({"id": eid, "apelido": apelido})
    return [{"id": i, "nome": n, "sistema": s, "final_chave": f, "produtos": p, "testada_em": para_brasilia(t),
             "criada_em": para_brasilia(c), "demonstracao": bool(d), "clientes": vinculos.get(i, [])}
            for i, n, s, f, p, t, c, d in linhas]


def listar_integracoes(con: sqlite3.Connection, escritorio_id: int | None = None) -> list[dict]:
    return _integracoes(con, "WHERE (? IS NULL OR escritorio_id = ?)", (escritorio_id, escritorio_id))


def obter_integracao(con: sqlite3.Connection, iid: int, escritorio_id: int | None = None) -> dict | None:
    achadas = _integracoes(con, "WHERE id = ? AND (? IS NULL OR escritorio_id = ?)", (iid, escritorio_id, escritorio_id))
    return achadas[0] if achadas else None


def remover_integracao(con: sqlite3.Connection, iid: int) -> bool:
    """Apaga a integração (com as chaves) e desfaz as associações; as análises ficam (REQ-74)."""
    with con:
        con.execute("DELETE FROM cliente_integracao WHERE integracao_id = ?", (iid,))
        return con.execute("DELETE FROM integracao WHERE id = ?", (iid,)).rowcount > 0


def associar_integracao(con: sqlite3.Connection, empresa_id: int, iid: int | None) -> None:
    """Liga o cliente a uma integração (troca a anterior) ou desfaz, com iid None (REQ-72)."""
    with con:
        if iid is None:
            con.execute("DELETE FROM cliente_integracao WHERE empresa_id = ?", (empresa_id,))
            return
        if con.execute("SELECT 1 FROM integracao WHERE id = ?", (iid,)).fetchone() is None:
            raise KeyError(iid)
        con.execute("INSERT INTO cliente_integracao (empresa_id, integracao_id) VALUES (?, ?) "
                    "ON CONFLICT(empresa_id) DO UPDATE SET integracao_id = excluded.integracao_id", (empresa_id, iid))


def integracao_do_cliente(con: sqlite3.Connection, apelido: str, escritorio_id: int | None = None) -> dict | None:
    escritorio_id = escritorio_id or escritorio_padrao(con)
    linha = con.execute("SELECT ci.integracao_id FROM cliente_integracao ci JOIN empresa e ON e.id = ci.empresa_id "
                        "WHERE e.apelido = ? AND e.escritorio_id = ?", (apelido.strip(), escritorio_id)).fetchone()
    return obter_integracao(con, linha[0]) if linha else None


def listar_empresas(con: sqlite3.Connection, escritorio_id: int | None = None) -> list[dict]:
    """Todos os clientes, com ou sem análise (para escolher na integração e na nova análise)."""
    return [{"id": i, "apelido": a} for i, a in
            con.execute("SELECT id, apelido FROM empresa WHERE (? IS NULL OR escritorio_id = ?) "
                        "ORDER BY apelido COLLATE NOCASE", (escritorio_id, escritorio_id))]
