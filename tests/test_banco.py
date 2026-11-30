"""Banco SQLite do Copiloto (REQ-34 a REQ-38)."""

from copiloto import banco, cenarios
from copiloto import lote as lt


def exemplo():
    itens = lt.preparar(lt.ler_planilha(lt.CADASTRO_EXEMPLO.read_bytes(), lt.CADASTRO_EXEMPLO.name))
    avisos = lt.classificar_lote(itens, "SIMULADA")
    return itens, avisos


def gravar(con, chave="abc", empresa="Distribuidora fictícia"):
    itens, avisos = exemplo()
    eid = banco.obter_empresa(con, empresa)
    banco.salvar_cadastro(con, eid, chave, "EXEMPLO", "cadastro.csv", "gravada", avisos, itens)
    return itens


def test_REQ34_grava_empresa_envio_produtos_e_enquadramentos(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    gravar(con)
    assert con.execute("SELECT apelido FROM empresa").fetchall() == [("Distribuidora fictícia",)]
    assert con.execute("SELECT origem, ia FROM cadastro").fetchone() == ("EXEMPLO", "gravada")
    assert con.execute("SELECT COUNT(*) FROM produto").fetchone()[0] == 34
    contagem = dict(con.execute("SELECT status, COUNT(*) FROM enquadramento GROUP BY status").fetchall())
    assert contagem == {"AUTOMATICO": 27, "REVISAR": 7}
    marg = con.execute("SELECT sugestao_ia, tabela_situacao, status FROM enquadramento e JOIN produto p "
                       "ON p.id = e.produto_id WHERE p.codigo = '1007'").fetchone()
    assert marg == ("PADRAO", "ATENCAO", "REVISAR")


def test_REQ34_empresa_sem_cnpj_no_banco(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    colunas = {c[1] for t in ("empresa", "nota_fiscal") for c in con.execute(f"PRAGMA table_info({t})")}
    assert not {c for c in colunas if "cnpj" in c or "cpf" in c or "nome" == c}


def test_REQ35_REQ36_decisao_gravada_e_envio_reaberto_igual(tmp_path):
    arquivo = tmp_path / "c.db"
    con = banco.conectar(arquivo)
    itens = gravar(con)
    margarina = next(i for i in itens if i.codigo == "1007")
    assert lt.aplicar_decisao(margarina, "ALIQUOTA_ZERO", "", "conferido no Anexo I") is None
    banco.registrar_decisao(con, "abc", margarina)
    con.close()

    reaberto = banco.carregar_cadastro(banco.conectar(arquivo), "abc")   # como depois de reiniciar
    assert reaberto["ia"] == "gravada" and reaberto["nome"] == "cadastro.csv"
    m2 = next(i for i in reaberto["itens"] if i.codigo == "1007")
    assert (m2.decisao, m2.cclasstrib, m2.decidido_por, m2.observacao) == (
        "ALIQUOTA_ZERO", margarina.cclasstrib, "contador", "conferido no Anexo I")
    assert lt.resumo(reaberto["itens"]) == lt.resumo(itens)
    assert lt.exportar_csv(reaberto["itens"]) == lt.exportar_csv(itens)
    data = banco.conectar(arquivo).execute(
        "SELECT decidido_em FROM enquadramento WHERE codigo_informado = '1007'").fetchone()[0]
    assert data


def test_REQ35_desfazer_volta_para_a_fila(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    itens = gravar(con)
    arroz = next(i for i in itens if i.codigo == "1001")
    arroz.decisao = arroz.cclasstrib = arroz.decidido_por = ""
    banco.registrar_decisao(con, "abc", arroz)
    assert con.execute("SELECT decisao, decidido_em FROM enquadramento WHERE codigo_informado = '1001'"
                       ).fetchone() == ("", None)


def test_REQ36_envio_inexistente(tmp_path):
    assert banco.carregar_cadastro(banco.conectar(tmp_path / "c.db"), "nao-existe") is None


def test_REQ37_produto_atualizado_sem_duplicar_e_historico_por_envio(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    gravar(con, "envio-1")
    gravar(con, "envio-2")
    assert con.execute("SELECT COUNT(*) FROM produto").fetchone()[0] == 34
    assert con.execute("SELECT COUNT(*) FROM cadastro").fetchone()[0] == 2
    assert con.execute("SELECT COUNT(*) FROM enquadramento").fetchone()[0] == 68
    gravar(con, "envio-3", empresa="Outra empresa")
    assert con.execute("SELECT COUNT(*) FROM produto").fetchone()[0] == 68


def test_REQ38_cenarios_iguais_ao_arquivo_sem_duplicar(tmp_path):
    banco.conectar(tmp_path / "c.db").close()
    con = banco.conectar(tmp_path / "c.db")
    linhas = con.execute("SELECT id, cbs, ibs, indicativo FROM cenario_aliquota ORDER BY rowid").fetchall()
    assert linhas == [(c.id, str(c.cbs), str(c.ibs), int(c.indicativo)) for c in cenarios.carregar()]


def test_REQ40_conferencia_dos_automaticos_gravada_e_desfeita(tmp_path):
    arquivo = tmp_path / "c.db"
    con = banco.conectar(arquivo)
    gravar(con)
    assert banco.carregar_cadastro(con, "abc")["automaticos_conferidos"] is False
    banco.registrar_conferencia(con, "abc", True)
    assert banco.carregar_cadastro(banco.conectar(arquivo), "abc")["automaticos_conferidos"] is True
    assert con.execute("SELECT automaticos_conferidos_em FROM cadastro").fetchone()[0]
    banco.registrar_conferencia(con, "abc", False)
    assert banco.carregar_cadastro(con, "abc")["automaticos_conferidos"] is False


def test_REQ40_banco_antigo_ganha_a_coluna(tmp_path):
    import sqlite3
    antigo = sqlite3.connect(tmp_path / "velho.db")
    antigo.execute("CREATE TABLE cadastro (id INTEGER PRIMARY KEY, empresa_id INTEGER NOT NULL, chave TEXT NOT NULL "
                   "UNIQUE, origem TEXT NOT NULL, nome_arquivo TEXT, ia TEXT NOT NULL, avisos TEXT NOT NULL DEFAULT "
                   "'[]', criado_em TEXT NOT NULL DEFAULT (datetime('now')))")
    antigo.commit()
    antigo.close()
    con = banco.conectar(tmp_path / "velho.db")
    assert "automaticos_conferidos_em" in {c[1] for c in con.execute("PRAGMA table_info(cadastro)")}
