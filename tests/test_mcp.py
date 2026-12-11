"""Testes do conector MCP com token pessoal (REQ-98, REQ-99). Protocolo JSON-RPC sobre Streamable HTTP."""

import json

import pytest
from starlette.testclient import TestClient

from copiloto import acesso
from tests.test_api_acesso import SENHA, analise_exemplo, ambiente, entrar  # noqa: F401 (fixture)

CABECALHOS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
              "MCP-Protocol-Version": "2025-06-18"}


def chamar(c, token, metodo, params=None):
    cab = dict(CABECALHOS)
    if token:
        cab["Authorization"] = f"Bearer {token}"
    r = c.post("/mcp", headers=cab, json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}})
    return r


def ferramenta(c, token, nome, **args):
    r = chamar(c, token, "tools/call", {"name": nome, "arguments": args})
    assert r.status_code == 200, r.text
    corpo = r.json()["result"]
    texto = corpo["content"][0]["text"] if corpo.get("content") else ""
    if corpo.get("isError"):
        return {"erro": texto}
    return corpo.get("structuredContent") or json.loads(texto)


def token_de(api, email):
    c = entrar(api, email)
    return c.post("/api/tokens", json={"nome": "teste"}).json()


@pytest.fixture
def mcp(ambiente):  # noqa: F811
    api, con, a, b = ambiente
    with TestClient(api.app, base_url="https://testserver") as c:
        contador = entrar(api, "contador@a.test")
        lid = analise_exemplo(contador)["id"]
        empresa = contador.get("/api/historico").json()["clientes"][0]["id"]
        acesso.criar_usuario(con, a, "cliente@a.test", "Dono", "CLIENTE", senha=SENHA, empresa_id=empresa,
                             trocar_senha=False)
        yield api, c, lid, contador


def test_REQ98_sem_token_ou_token_revogado_responde_401(mcp):
    api, c, _, contador = mcp
    assert chamar(c, None, "tools/list").status_code == 401
    assert chamar(c, "cop_inventado", "tools/list").status_code == 401
    t = contador.post("/api/tokens", json={"nome": "x"}).json()
    assert chamar(c, t["token"], "tools/list").status_code == 200
    contador.delete(f"/api/tokens/{t['id']}")
    assert chamar(c, t["token"], "tools/list").status_code == 401


def test_REQ98_ferramentas_e_identidade_do_dono_do_token(mcp):
    api, c, lid, _ = mcp
    token = token_de(api, "contador@a.test")["token"]
    nomes = {f["name"] for f in chamar(c, token, "tools/list").json()["result"]["tools"]}
    assert {"meu_acesso", "listar_clientes", "resumo_cliente", "fila_de_revisao", "opcoes_de_codigo",
            "decidir_produto", "relatorio"} <= nomes
    eu = ferramenta(c, token, "meu_acesso")
    assert (eu["papel"], eu["escritorio"]) == ("CONTADOR", "Escritório A")
    clientes = ferramenta(c, token, "listar_clientes")
    assert [x["apelido"] for x in clientes["clientes"]] == ["Distribuidora A"]
    fila = ferramenta(c, token, "fila_de_revisao", analise=lid)
    assert fila["pendentes"] == 7 and any("MARGARINA" in p["descricao"] for p in fila["produtos"])


def test_REQ98_contador_decide_pelas_regras_da_tela(mcp):
    api, c, lid, contador = mcp
    token = token_de(api, "contador@a.test")["token"]
    fila = ferramenta(c, token, "fila_de_revisao", analise=lid)
    margarina = next(p for p in fila["produtos"] if "MARGARINA" in p["descricao"])
    recusa = ferramenta(c, token, "decidir_produto", analise=lid, produto=margarina["id"], decisao="ALIQUOTA_ZERO",
                        cclasstrib="999999")
    assert "erro" in recusa
    opcoes = ferramenta(c, token, "opcoes_de_codigo", analise=lid, produto=margarina["id"], decisao="ALIQUOTA_ZERO")
    codigo = opcoes["codigos"][0]["cclasstrib"]
    ok = ferramenta(c, token, "decidir_produto", analise=lid, produto=margarina["id"], decisao="ALIQUOTA_ZERO",
                    cclasstrib=codigo, motivo="Margarina é Anexo I.")
    assert ok["pendentes"] == 6
    tela = contador.get(f"/api/lotes/{lid}").json()          # a tela vê a mesma decisão
    item = next(i for i in tela["itens"] if i["id"] == margarina["id"])
    assert (item["decisao"], item["cclasstrib"], item["decidido_por"]) == ("ALIQUOTA_ZERO", codigo, "contador")


def test_REQ99_cliente_le_so_a_propria_empresa_e_nao_decide(mcp):
    api, c, lid, contador = mcp
    outra = analise_exemplo(contador, "Outra empresa A")["id"]
    token = token_de(api, "cliente@a.test")["token"]
    nomes = {f["name"] for f in chamar(c, token, "tools/list").json()["result"]["tools"]}
    assert "meu_acesso" in nomes
    resumo = ferramenta(c, token, "resumo_cliente")
    assert resumo["cliente"] == "Distribuidora A" and resumo["pendentes"] == 7
    assert "erro" in ferramenta(c, token, "listar_clientes")
    assert "erro" in ferramenta(c, token, "decidir_produto", analise=lid, produto=1, decisao="PADRAO")
    assert "erro" in ferramenta(c, token, "fila_de_revisao", analise=outra)
    assert "erro" in ferramenta(c, token, "relatorio", analise=outra)


def test_REQ99_outro_escritorio_nao_enxerga_a_analise(mcp):
    api, c, lid, _ = mcp
    token = token_de(api, "contador@b.test")["token"]
    assert ferramenta(c, token, "listar_clientes")["clientes"] == []
    assert "erro" in ferramenta(c, token, "fila_de_revisao", analise=lid)
    assert "erro" in ferramenta(c, token, "resumo_cliente", cliente="Distribuidora A")


SO_A_SUA = "Você só consulta a sua empresa"
NAO_ENCONTRADO = "Cliente não encontrado neste escritório. Use 'listar_clientes'."


def test_REQ99_resumo_recusa_ao_cliente_o_apelido_de_outra_empresa(mcp):
    """Bug do resumo_cliente: o apelido de outra empresa, deste escritório, de outro ou inexistente, recebe a mesma
    recusa, sem dados de empresa nenhuma e sem indicar 'listar_clientes' (BUG-01 a BUG-04)."""
    api, c, _, contador = mcp
    analise_exemplo(contador, "Outra empresa A")
    analise_exemplo(entrar(api, "contador@b.test"), "Empresa do B")
    token = token_de(api, "cliente@a.test")["token"]
    for apelido in ("Outra empresa A", "Empresa do B", "Empresa que não existe", "Distribuidora"):
        resposta = ferramenta(c, token, "resumo_cliente", cliente=apelido)
        assert set(resposta) == {"erro"}, (apelido, resposta)
        assert SO_A_SUA in resposta["erro"], apelido
        assert "listar_clientes" not in resposta["erro"] and "Distribuidora A" not in resposta["erro"], apelido
    erros = {ferramenta(c, token, "resumo_cliente", cliente=a)["erro"]
             for a in ("Outra empresa A", "Empresa do B", "Empresa que não existe")}
    assert len(erros) == 1                                  # a mesma frase, exista ou não a empresa


def test_REQ99_resumo_reconhece_o_apelido_da_propria_empresa(mcp):
    """Sem apelido, ou com o da própria empresa sem diferença de acento, maiúsculas e espaços nas pontas, o CLIENTE
    recebe a situação da empresa dele (BUG-05, BUG-06)."""
    api, c, _, contador = mcp
    analise_exemplo(contador, "Outra empresa A")
    token = token_de(api, "cliente@a.test")["token"]
    for apelido in ("", "Distribuidora A", " distribuidora a ", "DISTRIBUIDORA Á"):
        resumo = ferramenta(c, token, "resumo_cliente", cliente=apelido)
        assert (resumo["cliente"], resumo["pendentes"], resumo["analises"]) == ("Distribuidora A", 7, 1), apelido


def test_REQ98_resumo_do_contador_segue_com_a_busca_exata(mcp):
    """O contador continua com a busca exata do apelido (só os espaços das pontas saem) e a mesma mensagem de cliente
    não encontrado, que indica 'listar_clientes', também para cliente de outro escritório (BUG-07)."""
    api, c, _, contador = mcp
    analise_exemplo(contador, "Outra empresa A")
    token = token_de(api, "contador@a.test")["token"]
    for apelido, esperado in (("Distribuidora A", "Distribuidora A"), (" Distribuidora A ", "Distribuidora A"),
                              ("Outra empresa A", "Outra empresa A")):
        assert ferramenta(c, token, "resumo_cliente", cliente=apelido)["cliente"] == esperado, apelido
    for apelido in ("", "distribuidora a", "DISTRIBUIDORA Á", "Empresa que não existe"):
        resposta = ferramenta(c, token, "resumo_cliente", cliente=apelido)
        assert set(resposta) == {"erro"} and resposta["erro"].endswith(NAO_ENCONTRADO), apelido
    token_b = token_de(api, "contador@b.test")["token"]
    assert ferramenta(c, token_b, "resumo_cliente", cliente="Distribuidora A")["erro"].endswith(NAO_ENCONTRADO)


def test_REQ98_decisao_recusada_pelo_mcp_fica_igual_na_tela_e_no_banco(mcp):
    api, c, lid, contador = mcp
    token = token_de(api, "contador@a.test")["token"]
    fila = ferramenta(c, token, "fila_de_revisao", analise=lid)
    margarina = next(p for p in fila["produtos"] if "MARGARINA" in p["descricao"])
    codigo = ferramenta(c, token, "opcoes_de_codigo", analise=lid, produto=margarina["id"],
                        decisao="ALIQUOTA_ZERO")["codigos"][0]["cclasstrib"]
    ferramenta(c, token, "decidir_produto", analise=lid, produto=margarina["id"], decisao="ALIQUOTA_ZERO",
               cclasstrib=codigo, motivo="Anexo I.")
    assert "erro" in ferramenta(c, token, "decidir_produto", analise=lid, produto=margarina["id"],
                                decisao="ALIQUOTA_ZERO", cclasstrib="123")
    na_tela = next(i for i in contador.get(f"/api/lotes/{lid}").json()["itens"] if i["id"] == margarina["id"])
    api.LOTES.clear()                                    # reabre do banco, como depois de reiniciar
    no_banco = next(i for i in contador.get(f"/api/lotes/{lid}").json()["itens"] if i["id"] == margarina["id"])
    assert na_tela["decisao"] == no_banco["decisao"]


def test_REQ98_ferramentas_rodam_no_loop_e_nao_em_outra_thread():
    import inspect
    from web import mcp as conector
    for nome in ("meu_acesso", "listar_clientes", "resumo_cliente", "fila_de_revisao", "opcoes_de_codigo",
                 "decidir_produto", "relatorio", "conferencia_mensal"):
        assert inspect.iscoroutinefunction(getattr(conector, nome)), nome
