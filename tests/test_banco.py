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


# ---------------------------------------------------------------- homepage: histórico e clientes

def _historico(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    gravar(con, "a1", empresa="Distribuidora Silva")
    gravar(con, "a2", empresa="Mercado Bom Preço")
    itens = gravar(con, "a3", empresa="Distribuidora Silva")
    for i in itens:                       # a3 inteira decidida e conferida
        if not i.decisao:
            assert lt.aplicar_decisao(i, "PADRAO", "") is None
            banco.registrar_decisao(con, "a3", i)
    banco.registrar_conferencia(con, "a3", True)
    con.execute("UPDATE cadastro SET criado_em = '2026-11-30 22:10:00' WHERE chave = 'a1'")
    con.execute("UPDATE cadastro SET criado_em = '2026-11-30 22:20:00' WHERE chave = 'a2'")
    con.execute("UPDATE cadastro SET criado_em = '2026-12-01 01:30:00' WHERE chave = 'a3'")
    con.commit()
    return con


def test_REQ41_historico_mais_recente_primeiro_com_situacao_e_hora_de_brasilia(tmp_path):
    h = banco.listar_analises(_historico(tmp_path))
    assert [a["chave"] for a in h] == ["a3", "a2", "a1"]
    a3, a1 = h[0], h[2]
    assert a3["cliente"] == "Distribuidora Silva" and a3["origem"] == "EXEMPLO" and a3["produtos"] == 34
    assert a3["data"] == "30/11/2026 22:30"                  # 01h30 UTC de 01/12 = 22h30 de 30/11 em Brasília
    assert (a3["pela_regra"], a3["pelo_contador"], a3["pendentes"]) == (27, 7, 0)
    assert a3["situacao"] == "PRONTA" and a1["situacao"] == "EM_REVISAO" and a1["pendentes"] == 7


def test_REQ41_falta_conferir(tmp_path):
    con = _historico(tmp_path)
    banco.registrar_conferencia(con, "a3", False)
    assert banco.listar_analises(con)[0]["situacao"] == "FALTA_CONFERIR"


def test_REQ42_clientes_e_analises_de_um_cliente(tmp_path):
    con = _historico(tmp_path)
    clientes = banco.listar_clientes(con)
    assert [c["apelido"] for c in clientes] == ["Distribuidora Silva", "Mercado Bom Preço"]   # última análise primeiro
    silva = clientes[0]
    assert (silva["analises"], silva["produtos"], silva["ultima"]) == (2, 34, "30/11/2026 22:30")
    so_silva = banco.listar_analises(con, empresa_id=silva["id"])
    assert [a["chave"] for a in so_silva] == ["a3", "a1"]


def test_REQ43_analise_do_historico_reabre_com_decisoes(tmp_path):
    con = _historico(tmp_path)
    reaberta = banco.carregar_cadastro(con, banco.listar_analises(con)[0]["chave"])
    assert lt.resumo(reaberta["itens"])["pendentes"] == 0 and reaberta["automaticos_conferidos"] is True


def test_REQ41_banco_vazio(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    assert banco.listar_analises(con) == [] and banco.listar_clientes(con) == []


# ---------------------------------------------------------------- origem OMIE (REQ-48)

def test_REQ48_banco_novo_aceita_origem_omie(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    itens, avisos = exemplo()
    banco.salvar_cadastro(con, banco.obter_empresa(con, "Cliente Omie"), "om1", "OMIE", "Omie", "gemini", avisos, itens)
    assert banco.listar_analises(con)[0]["origem"] == "OMIE"


def test_REQ48_banco_antigo_reconstruido_sem_perder_analises(tmp_path):
    import sqlite3
    arquivo = tmp_path / "antigo.db"
    con = banco.conectar(arquivo)
    gravar(con, "velha")
    banco.registrar_conferencia(con, "velha", True)
    # volta a regra antiga (sem OMIE), como num banco criado antes do conector
    sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    con.execute("PRAGMA writable_schema = ON")
    con.execute("UPDATE sqlite_master SET sql = ? WHERE name = 'cadastro'", (sql.replace(", 'OMIE'", ""),))
    con.commit()
    con.close()
    velho = sqlite3.connect(arquivo)
    assert "'OMIE'" not in velho.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    velho.close()

    con = banco.conectar(arquivo)
    assert "'OMIE'" in con.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    reaberta = banco.carregar_cadastro(con, "velha")
    assert len(reaberta["itens"]) == 34 and reaberta["automaticos_conferidos"] is True
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    itens, avisos = exemplo()
    banco.salvar_cadastro(con, banco.obter_empresa(con, "Cliente Omie"), "om1", "OMIE", "Omie", "gemini", avisos, itens)
    assert [a["origem"] for a in banco.listar_analises(con)] == ["OMIE", "EXEMPLO"]


def test_REQ60_duvida_e_sugestao_original_gravadas_e_reabertas(tmp_path):
    arquivo = tmp_path / "c.db"
    con = banco.conectar(arquivo)
    itens = gravar(con)
    margarina = next(i for i in itens if i.codigo == "1007")
    lt.marcar_duvida(margarina, "Margarina ou creme vegetal?")
    banco.registrar_decisao(con, "abc", margarina)
    con.close()
    reaberto = banco.carregar_cadastro(banco.conectar(arquivo), "abc")["itens"]
    m2 = next(i for i in reaberto if i.codigo == "1007")
    assert m2.duvida and m2.observacao == "Margarina ou creme vegetal?" and m2.decisao == ""
    absorvente = next(i for i in reaberto if i.codigo == "1014")
    assert absorvente.sugestao_ia == "ALIQUOTA_ZERO"
    assert lt.resumo(reaberto) == lt.resumo(itens)


def test_REQ60_banco_antigo_ganha_as_colunas(tmp_path):
    import sqlite3
    arquivo = tmp_path / "velho.db"
    con = banco.conectar(arquivo)
    gravar(con)
    con.execute("ALTER TABLE enquadramento DROP COLUMN duvida")
    con.execute("ALTER TABLE enquadramento DROP COLUMN sugestao_ia_original")
    con.commit(); con.close()
    reaberto = banco.carregar_cadastro(banco.conectar(arquivo), "abc")
    assert len(reaberto["itens"]) == 34 and not any(i.duvida for i in reaberto["itens"])
    assert {c[1] for c in sqlite3.connect(arquivo).execute("PRAGMA table_info(enquadramento)")} >= {
        "duvida", "sugestao_ia_original"}


# ---- página inicial para muitos clientes (REQ-61 a REQ-64)

def _escritorio(tmp_path):
    """Três clientes: Silva (última análise pronta), Bom Preço (em revisão), Açougue São João (em revisão)."""
    con = _historico(tmp_path)
    gravar(con, "a4", empresa="Açougue São João")
    con.execute("UPDATE cadastro SET criado_em = '2026-12-02 12:00:00' WHERE chave = 'a4'")
    con.commit()
    return con


def test_REQ61_busca_sem_acento_e_sem_maiuscula(tmp_path):
    con = _escritorio(tmp_path)
    assert [c["apelido"] for c in banco.painel_clientes(con, busca="sao joao")["clientes"]] == ["Açougue São João"]
    assert [c["apelido"] for c in banco.painel_clientes(con, busca="PREÇO")["clientes"]] == ["Mercado Bom Preço"]
    assert banco.painel_clientes(con, busca="inexistente")["total"] == 0


def test_REQ62_situacao_pela_ultima_analise_e_filtros_com_contagem(tmp_path):
    con = _escritorio(tmp_path)
    p = banco.painel_clientes(con)
    por_nome = {c["apelido"]: c for c in p["clientes"]}
    assert por_nome["Distribuidora Silva"]["situacao"] == "PRONTA"          # a3 (a mais recente dela) está pronta
    assert por_nome["Mercado Bom Preço"]["situacao"] == "EM_REVISAO" and por_nome["Mercado Bom Preço"]["pendentes"] == 7
    assert por_nome["Distribuidora Silva"]["chave_ultima"] == "a3"
    assert p["contagem"] == {"todos": 3, "pendentes": 2, "prontos": 1}
    assert [c["apelido"] for c in banco.painel_clientes(con, filtro="prontos")["clientes"]] == ["Distribuidora Silva"]
    assert {c["apelido"] for c in banco.painel_clientes(con, filtro="pendentes")["clientes"]} == {
        "Mercado Bom Preço", "Açougue São João"}


def test_REQ62_falta_conferir_conta_como_pendencia(tmp_path):
    con = _escritorio(tmp_path)
    banco.registrar_conferencia(con, "a3", False)
    silva = next(c for c in banco.painel_clientes(con)["clientes"] if c["apelido"] == "Distribuidora Silva")
    assert silva["situacao"] == "FALTA_CONFERIR" and banco.painel_clientes(con)["contagem"]["pendentes"] == 3


def test_REQ63_paginas_de_20_com_total_e_ordem(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    itens, avisos = exemplo()
    for n in range(45):
        eid = banco.obter_empresa(con, f"Cliente {n:02d}")
        banco.salvar_cadastro(con, eid, f"k{n}", "EXEMPLO", "c.csv", "gravada", avisos, itens[:2])
        con.execute("UPDATE cadastro SET criado_em = ? WHERE chave = ?", (f"2026-12-01 10:{n:02d}:00", f"k{n}"))
    con.commit()
    p1 = banco.painel_clientes(con)
    assert p1["total"] == 45 and p1["pagina"] == 1 and p1["paginas"] == 3 and len(p1["clientes"]) == 20
    assert p1["clientes"][0]["apelido"] == "Cliente 44"                        # mais recente primeiro
    p3 = banco.painel_clientes(con, pagina=3)
    assert [c["apelido"] for c in p3["clientes"]][-1] == "Cliente 00" and len(p3["clientes"]) == 5
    assert banco.painel_clientes(con, pagina=99)["pagina"] == 3                # página além do fim vai para a última
    assert banco.painel_clientes(con, ordem="nome")["clientes"][0]["apelido"] == "Cliente 00"


def test_REQ63_ordem_por_pendencias(tmp_path):
    con = _escritorio(tmp_path)
    nomes = [c["apelido"] for c in banco.painel_clientes(con, ordem="pendencias")["clientes"]]
    assert nomes[-1] == "Distribuidora Silva"                                 # 0 pendências fica por último


def test_REQ64_para_continuar_uma_por_cliente_mais_recente_primeiro(tmp_path):
    con = _escritorio(tmp_path)
    fila = banco.para_continuar(con)
    assert [a["chave"] for a in fila["analises"]] == ["a4", "a2"] and fila["total"] == 2
    gravar(con, "a5", empresa="Mercado Bom Preço")                            # análise nova do mesmo cliente
    con.execute("UPDATE cadastro SET criado_em = '2026-12-03 09:00:00' WHERE chave = 'a5'")
    con.commit()
    assert [a["chave"] for a in banco.para_continuar(con)["analises"]] == ["a5", "a4"]
    assert len(banco.para_continuar(con, limite=1)["analises"]) == 1 and banco.para_continuar(con, limite=1)["total"] == 2


def test_REQ69_envio_ao_erp_gravado_e_estado_reaberto(tmp_path):
    from copiloto import erp
    con = banco.conectar(tmp_path / "c.db")
    itens = gravar(con)
    for i in itens:
        if not i.decisao:
            lt.aplicar_decisao(i, "PADRAO")
    estado = banco.estado_erp(con, "abc", "omie")
    assert estado == {}
    envio = erp.enviar(itens, "omie", estado, conferidos=True)
    banco.registrar_envio_erp(con, "abc", "omie", envio, estado)
    assert banco.estado_erp(con, "abc", "omie") == estado and len(estado) == 34
    envios = banco.envios_erp(con, "abc")
    assert envios[0]["protocolo"] == envio["protocolo"] and envios[0]["atualizados"] == 34


def test_REQ84_banco_novo_aceita_ia_jev(tmp_path):
    con = banco.conectar(tmp_path / "c.db")
    itens, avisos = exemplo()
    banco.salvar_cadastro(con, banco.obter_empresa(con, "Cliente"), "j1", "PLANILHA", "cadastro.csv", "jev", avisos, itens)
    assert banco.listar_analises(con)[0]["ia"] == "jev"


def test_REQ84_banco_antigo_reconstruido_sem_perder_analises(tmp_path):
    import sqlite3
    arquivo = tmp_path / "antigo.db"
    con = banco.conectar(arquivo)
    gravar(con, "velha")
    banco.registrar_conferencia(con, "velha", True)
    sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    con.execute("PRAGMA writable_schema = ON")
    con.execute("UPDATE sqlite_master SET sql = ? WHERE name = 'cadastro'", (sql.replace(", 'jev'", ""),))
    con.commit()
    con.close()
    velho = sqlite3.connect(arquivo)
    assert "'jev'" not in velho.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    velho.close()

    con = banco.conectar(arquivo)
    assert "'jev'" in con.execute("SELECT sql FROM sqlite_master WHERE name = 'cadastro'").fetchone()[0]
    reaberta = banco.carregar_cadastro(con, "velha")
    assert len(reaberta["itens"]) == 34 and reaberta["automaticos_conferidos"] is True
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    itens, avisos = exemplo()
    banco.salvar_cadastro(con, banco.obter_empresa(con, "Cliente"), "j1", "PLANILHA", "c.csv", "jev", avisos, itens)
    assert [a["ia"] for a in banco.listar_analises(con)][0] == "jev"
