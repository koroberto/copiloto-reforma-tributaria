"""Omie de demonstração (REQ-76): o formato segue a documentação do ListarProdutos e o caminho é o do Omie real."""

import sqlite3

import pytest

from copiloto import banco, integracoes, omie, omie_demo
from copiloto import lote as lt

TIPOS_DOCUMENTADOS = {"00", "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "99", "KT"}
CAMPOS = {"codigo_produto", "codigo_produto_integracao", "codigo", "descricao", "unidade", "ncm", "ean",
          "valor_unitario", "tipoItem", "inativo"}


def pagina(n, por=100, pdv="N", metodo="ListarProdutos"):
    return omie_demo.chamar(metodo, {"pagina": n, "registros_por_pagina": por, "apenas_importado_api": "N",
                                     "filtrar_apenas_omiepdv": pdv}, "DEMO", "DEMO")


def test_REQ76_listar_produtos_no_formato_da_documentacao():
    p1, p2 = pagina(1), pagina(2)
    assert (p1["pagina"], p1["total_de_paginas"], p1["registros"], p1["total_de_registros"]) == (1, 2, 100, 110)
    assert (p2["pagina"], p2["registros"]) == (2, 10)
    todos = p1["produto_servico_cadastro"] + p2["produto_servico_cadastro"]
    assert all(CAMPOS <= set(p) for p in todos)
    assert not any(k.startswith("_") for p in todos for k in p)           # nada interno vaza na resposta
    assert {p["tipoItem"] for p in todos} <= TIPOS_DOCUMENTADOS
    assert {p["inativo"] for p in todos} == {"S", "N"}
    assert len({p["codigo_produto"] for p in todos}) == 110                 # id único, como no Omie
    arroz = next(p for p in todos if p["codigo"] == "1001")
    assert arroz["ncm"] == "1006.30.21" and arroz["ean"].startswith("200") and len(arroz["ean"]) == 13
    assert next(p for p in todos if p["codigo"] == "1016")["ean"] == ""     # banana: vendida na balança


def test_REQ76_registros_por_pagina_vai_ate_100_e_pagina_inexistente_e_erro():
    assert pagina(1, por=500)["registros"] == 100
    assert pagina(1, por=30)["total_de_paginas"] == 4
    with pytest.raises(omie.OmieErro, match="página \\[3\\]"):
        pagina(3)
    with pytest.raises(omie.OmieErro, match="método"):
        omie_demo.chamar("IncluirProduto", {}, "DEMO", "DEMO")


def test_REQ76_sem_filtrar_apenas_omiepdv_n_so_vem_o_pdv():
    """Pegadinha documentada: o padrão é "S" e devolve só os produtos do PDV."""
    assert pagina(1, pdv="S")["total_de_registros"] == len(omie_demo.PDV)
    sem_campo = omie_demo.chamar("ListarProdutos", {"pagina": 1}, "DEMO", "DEMO")
    assert sem_campo["total_de_registros"] == len(omie_demo.PDV)


def test_REQ76_resumido_traz_so_os_campos_documentados():
    r = pagina(1, por=2, metodo="ListarProdutosResumido")
    assert "produto_servico_cadastro" not in r and len(r["produto_servico_resumido"]) == 2
    assert set(r["produto_servico_resumido"][0]) == {"codigo_produto", "codigo_produto_integracao", "codigo",
                                                     "descricao", "valor_unitario"}


def test_REQ76_conector_traz_so_as_34_mercadorias_e_explica_o_resto():
    linhas, avisos = omie_demo.listar_produtos("DEMO", "DEMO")
    assert len(linhas) == 34 and omie_demo.testar_conexao("DEMO", "DEMO") == 110
    assert avisos == ["76 produtos ficaram de fora porque a empresa não os vende ou estão inativos (68 inativos, "
                      "1 de embalagem, 3 de uso e consumo, 2 de ativo imobilizado, 2 de serviço)."]


def test_REQ76_ponta_a_ponta_sem_chaves(tmp_path, monkeypatch):
    monkeypatch.delenv(integracoes.VARIAVEL, raising=False)
    con, chave = banco.conectar(tmp_path / "t.db"), integracoes.carregar_chave(tmp_path)
    i = integracoes.cadastrar(con, chave, "", integracoes.DEMONSTRACAO, "", "", "Mercado Bom Preço",
                              testar=lambda *a: pytest.fail("não pode chamar o Omie real"))
    assert (i["nome"], i["demonstracao"], i["produtos"]) == ("Omie de demonstração de Mercado Bom Preço", True, 110)
    integ, k, s = integracoes.credenciais_do_cliente(con, chave, "Mercado Bom Preço")
    testar, listar = integracoes.funcoes(integ["demonstracao"])
    linhas, _ = listar(k, s, 300)
    itens = lt.preparar(linhas)
    lt.classificar_lote(itens, "SIMULADA")
    r = lt.resumo(itens)
    assert (r["itens"], r["automáticos"], r["pendentes"]) == (34, 27, 7)    # igual ao cadastro de exemplo
    assert integracoes.testar_guardada(con, chave, i["id"], testar=lambda *a: pytest.fail("Omie real"))["produtos"] == 110
    with pytest.raises(integracoes.IntegracaoErro, match="não tem chaves para trocar"):
        integracoes.trocar_chaves(con, chave, i["id"], "1", "2")


def test_REQ76_banco_antigo_ganha_a_coluna_de_demonstracao(tmp_path):
    caminho = tmp_path / "antigo.db"
    velho = sqlite3.connect(caminho)
    velho.execute("CREATE TABLE integracao (id INTEGER PRIMARY KEY, nome TEXT NOT NULL, sistema TEXT NOT NULL, "
                  "credencial TEXT NOT NULL, final_chave TEXT NOT NULL, produtos INTEGER, testada_em TEXT, "
                  "criada_em TEXT NOT NULL DEFAULT (datetime('now')))")
    velho.execute("INSERT INTO integracao (nome, sistema, credencial, final_chave) VALUES ('A', 'OMIE', 'x', '1234')")
    velho.commit(); velho.close()
    con = banco.conectar(caminho)
    assert banco.listar_integracoes(con)[0]["demonstracao"] is False
