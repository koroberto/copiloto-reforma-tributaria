"""Conferência mensal pelo conector MCP (REQ-117, REQ-118; INV-1, INV-2, INV-3).

A ferramenta `conferencia_mensal` só lê o que a tela e o portal gravaram (REQ-109 a REQ-116). Os dados são os do
exemplo do mês (exemplos/notas-mes-exemplo/, CNPJs só de zeros), enviados pela rota, mais a nota de outubro e uma
nota sem data de emissão geradas aqui. Nenhum teste chama a internet.
"""

from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from copiloto import acesso, banco
from copiloto import conferencia_historico as ch
from copiloto.conferencia_mensal import O_QUE_FAZER
from tests.test_mcp import chamar, ferramenta
from test_api_conferencia import SENHA, ambiente, entrar, enviar  # noqa: F401 (fixture)
from test_conferencia_historico import NOTAS, analise, nota_de_outubro, xmls_do_exemplo

CONTAGENS_DO_EXEMPLO = {"OK": 9, "CCLASSTRIB_DIVERGENTE": 1, "CCLASSTRIB_AUSENTE": 1, "CODIGO_INEXISTENTE": 1,
                        "PRODUTO_SEM_ENQUADRAMENTO": 2}
FORA_DO_OK = {("102", 1, "CCLASSTRIB_DIVERGENTE"), ("103", 1, "CCLASSTRIB_AUSENTE"), ("104", 1, "CODIGO_INEXISTENTE"),
              ("105", 1, "PRODUTO_SEM_ENQUADRAMENTO"), ("106", 1, "PRODUTO_SEM_ENQUADRAMENTO")}
CAMPOS_DO_ITEM = {"nota", "item", "codigo", "descricao", "ncm", "situacao", "situacao_em_palavras", "o_que_fazer",
                  "cclasstrib_emitido", "cclasstrib_aprovado"}
SEM_PENDENCIAS = ("contagens", "itens_fora_do_ok", "produtos_novos", "tudo_certo", "notas", "itens")
SO_A_SUA = "Você só consulta a sua empresa"
TABELAS = ("produto", "cadastro", "enquadramento", "nota_fiscal", "item_nota", "envio_nota")


def nota_sem_data(prefixo: bytes = b'Id="NFe352601', nome: str = "nfe-102-sem-data.xml") -> tuple[str, bytes]:
    """A NF-e 102 sem a data de emissão, com outra chave de acesso (não substitui a 102 de novembro)."""
    xml = (NOTAS / "nfe-102.xml").read_bytes()
    data, chave = b"<dhEmi>2026-11-07T10:00:00-03:00</dhEmi>", b'Id="NFe352611'
    assert data in xml and chave in xml
    return nome, xml.replace(data, b"").replace(chave, prefixo)


def token(api, email):
    return entrar(api, email).post("/api/tokens", json={"nome": "teste"}).json()["token"]


@pytest.fixture
def mcp(ambiente):  # noqa: F811
    api, con, a, empresa = ambiente
    analise(con, empresa)
    acesso.criar_usuario(con, a, "dono@a.test", "Dono", "CLIENTE", senha=SENHA, empresa_id=empresa,
                         trocar_senha=False)
    with TestClient(api.app, base_url="https://testserver") as c:
        yield SimpleNamespace(api=api, con=con, a=a, empresa=empresa, c=c, contador=entrar(api, "contador@a.test"),
                              tokens={"contador": token(api, "contador@a.test"), "cliente": token(api, "dono@a.test"),
                                      "contador_b": token(api, "contador@b.test")})


def conferencia(m, quem, **args):
    return ferramenta(m.c, m.tokens[quem], "conferencia_mensal", **args)


def enviar_o_mes(m, *extras):
    """Outubro (1 nota, tudo OK) e novembro (os 6 XMLs do exemplo), pela rota do contador."""
    assert enviar(m.contador, m.empresa, [nota_de_outubro()]).status_code == 200
    r = enviar(m.contador, m.empresa, xmls_do_exemplo() + list(extras))
    assert r.status_code == 200, r.text
    return r.json()


def outra_empresa(m, *arquivos):
    """Uma segunda empresa no escritório A, com a análise liberada e as notas informadas."""
    outra = banco.obter_empresa(m.con, "Outra empresa A", escritorio_id=m.a)
    analise(m.con, outra, "gabarito-outra")
    if arquivos:
        assert enviar(m.contador, outra, list(arquivos)).status_code == 200
    return outra


# ---------------------------------------------------------------- REQ-117

def test_REQ117_ferramenta_na_lista_do_contador_e_do_cliente(mcp):
    for quem in ("contador", "cliente"):
        nomes = {f["name"] for f in chamar(mcp.c, mcp.tokens[quem], "tools/list").json()["result"]["tools"]}
        assert "conferencia_mensal" in nomes, quem


def test_REQ117_contador_ve_o_resumo_as_pendencias_e_os_produtos_novos(mcp):
    enviar_o_mes(mcp)
    r = conferencia(mcp, "contador", cliente="Distribuidora A", competencia="2026-11")
    assert (r["cliente"], r["competencia"], r["notas"], r["itens"]) == ("Distribuidora A", "2026-11", 6, 14)
    assert r["contagens"] == CONTAGENS_DO_EXEMPLO and r["tudo_certo"] is False
    assert {(i["nota"], i["item"], i["situacao"]) for i in r["itens_fora_do_ok"]} == FORA_DO_OK
    for i in r["itens_fora_do_ok"]:
        assert set(i) == CAMPOS_DO_ITEM
        assert i["situacao_em_palavras"] == ch.SITUACAO_EM_PALAVRAS[i["situacao"]]
        assert i["o_que_fazer"] == O_QUE_FAZER[i["situacao"]]
        assert i["codigo"] and i["descricao"] and i["ncm"]
    leite = next(i for i in r["itens_fora_do_ok"] if i["nota"] == "102")
    assert (leite["codigo"], leite["cclasstrib_emitido"], leite["cclasstrib_aprovado"]) == ("1003", "200034", "200003")
    assert r["produtos_novos"] == [{"codigo": "1035", "descricao": "GRANOLA COM CASTANHAS 800G", "ncm": "19042000",
                                    "notas": ["105", "106"]}]
    assert r["nao_lidos"] == [] and r["competencias"] == ["2026-11", "2026-10"]
    assert "aviso_produtos_novos" not in r and "notas_sem_data" not in r      # o aviso é para o CLIENTE


def test_REQ117_mesmas_contagens_e_itens_da_tela_do_contador(mcp):
    enviar_o_mes(mcp)
    for comp in ("2026-11", "2026-10"):
        r = conferencia(mcp, "contador", cliente="Distribuidora A", competencia=comp)
        tela = mcp.contador.get(f"/api/clientes/{mcp.empresa}/conferencias?competencia={comp}").json()
        assert (r["notas"], r["itens"], r["contagens"], r["tudo_certo"]) == (
            tela["resumo"]["notas"], tela["resumo"]["itens"], tela["resumo"]["contagens"], tela["resumo"]["tudo_certo"])
        assert [(i["nota"], i["item"], i["situacao"]) for i in r["itens_fora_do_ok"]] == [
            (i["nota"], i["item"], i["situacao"]) for i in tela["itens"]]
        assert [p["codigo"] for p in r["produtos_novos"]] == [p["codigo"] for p in tela["produtos_novos"]]


def test_REQ117_arquivos_nao_lidos_com_o_motivo(mcp):
    enviar_o_mes(mcp, ("quebrado.xml", b"<nfeProc><NFe"))
    r = conferencia(mcp, "contador", cliente="Distribuidora A", competencia="2026-11")
    assert [n["arquivo"] for n in r["nao_lidos"]] == ["quebrado.xml"] and r["nao_lidos"][0]["motivo"]


def test_REQ117_cliente_ve_a_propria_empresa_sem_apelido_e_com_outra_grafia(mcp):
    enviar_o_mes(mcp)
    do_contador = conferencia(mcp, "contador", cliente="Distribuidora A", competencia="2026-11")
    for apelido in ("", "Distribuidora A", " distribuidora a ", "DISTRIBUIDORA Á"):
        r = conferencia(mcp, "cliente", cliente=apelido, competencia="2026-11")
        assert "erro" not in r, (apelido, r)
        aviso = r.pop("aviso_produtos_novos")
        assert "escritório" in aviso and "analis" in aviso
        assert r == do_contador, apelido


def test_REQ117_cliente_sem_produtos_novos_nao_recebe_o_aviso(mcp):
    enviar_o_mes(mcp)
    r = conferencia(mcp, "cliente", competencia="2026-10")
    assert r["produtos_novos"] == [] and r["tudo_certo"] is True and "aviso_produtos_novos" not in r


def test_REQ117_sem_competencia_abre_a_mais_recente(mcp):
    enviar_o_mes(mcp)
    for quem, args in (("contador", {"cliente": "Distribuidora A"}), ("cliente", {})):
        r = conferencia(mcp, quem, **args)
        assert r["competencia"] == "2026-11", quem
        assert r == conferencia(mcp, quem, competencia="2026-11", **args)


def test_REQ117_contador_sem_cliente_recebe_cliente_nao_encontrado(mcp):
    enviar_o_mes(mcp)
    for apelido in ("", "   ", "Apelido inventado"):
        erro = conferencia(mcp, "contador", cliente=apelido, competencia="2026-11")["erro"]
        assert "não encontrado" in erro and "listar_clientes" in erro, apelido


# ---------------------------------------------------------------- INV-1

def test_INV1_cliente_que_pede_outra_empresa_recebe_a_mesma_frase(mcp):
    enviar_o_mes(mcp)
    outra_empresa(mcp, nota_de_outubro())
    respostas = [conferencia(mcp, "cliente", cliente=apelido, competencia="2026-10")
                 for apelido in ("Outra empresa A", "Empresa que não existe")]
    assert respostas[0] == respostas[1]
    erro = respostas[0]["erro"]
    assert SO_A_SUA in erro and "listar_clientes" not in erro and "Outra empresa A" not in erro


def test_INV1_contador_de_outro_escritorio_recebe_cliente_nao_encontrado(mcp):
    enviar_o_mes(mcp)
    pedido = conferencia(mcp, "contador_b", cliente="Distribuidora A", competencia="2026-11")
    inventado = conferencia(mcp, "contador_b", cliente="Apelido inventado", competencia="2026-11")
    assert set(pedido) == {"erro"} and pedido == inventado
    assert "não encontrado" in pedido["erro"] and "listar_clientes" in pedido["erro"]


# ---------------------------------------------------------------- REQ-118

def test_REQ118_competencia_sem_notas_traz_so_a_mensagem_e_a_lista(mcp):
    enviar_o_mes(mcp)
    for quem, args in (("contador", {"cliente": "Distribuidora A"}), ("cliente", {})):
        r = conferencia(mcp, quem, competencia="2026-09", **args)
        assert set(r) == {"cliente", "mensagem", "competencias"}, quem
        assert "2026-09" in r["mensagem"] and "não há notas enviadas" in r["mensagem"].lower()
        assert r["competencias"] == ["2026-11", "2026-10"]


def test_REQ118_empresa_sem_notas_diz_que_ainda_nao_ha_notas(mcp):
    for quem, args in (("contador", {"cliente": "Distribuidora A"}), ("cliente", {})):
        for comp in ("", "2026-11"):
            r = conferencia(mcp, quem, competencia=comp, **args)
            assert set(r) == {"cliente", "mensagem", "competencias"}, (quem, comp)
            assert "ainda não há notas enviadas" in r["mensagem"].lower() and r["competencias"] == []
            assert not any(campo in r for campo in SEM_PENDENCIAS)


def test_REQ118_competencia_fora_do_formato_diz_o_formato_e_lista_as_gravadas(mcp):
    enviar_o_mes(mcp, nota_sem_data())
    for comp in ("novembro", "sem data", "2026-13", "2026-1", "11/2026", "２０２６-11"):
        r = conferencia(mcp, "contador", cliente="Distribuidora A", competencia=comp)
        assert set(r) == {"erro"}, comp
        assert "AAAA-MM" in r["erro"], comp
        assert "Competências gravadas: 2026-11, 2026-10." in r["erro"], comp     # a lista não traz "sem data"
        assert "1 nota sem data de emissão" in r["erro"], comp


def test_REQ118_formato_errado_sem_notas_gravadas(mcp):
    r = conferencia(mcp, "cliente", competencia="novembro")
    assert "AAAA-MM" in r["erro"] and "nenhuma" in r["erro"]


def test_REQ118_notas_sem_data_ficam_fora_da_lista_com_aviso(mcp):
    enviar_o_mes(mcp, nota_sem_data())
    for quem, args in (("contador", {"cliente": "Distribuidora A"}), ("cliente", {})):
        aberta = conferencia(mcp, quem, **args)
        assert aberta["competencia"] == "2026-11" and aberta["competencias"] == ["2026-11", "2026-10"]
        assert aberta["notas"] == 6                              # a nota sem data não entra em novembro
        vazia = conferencia(mcp, quem, competencia="2026-09", **args)
        assert set(vazia) == {"cliente", "mensagem", "competencias", "notas_sem_data"}
        assert vazia["competencias"] == ["2026-11", "2026-10"]
        for r in (aberta, vazia):
            assert r["notas_sem_data"]["quantidade"] == 1
            aviso = r["notas_sem_data"]["aviso"]
            assert "1 nota sem data de emissão" in aviso and "escritório" in aviso and "conferi" in aviso


def test_REQ118_so_notas_sem_data_nao_diz_que_nao_ha_notas(mcp):
    outra_empresa(mcp, nota_sem_data())
    r = conferencia(mcp, "contador", cliente="Outra empresa A")
    assert set(r) == {"cliente", "mensagem", "competencias", "notas_sem_data"}
    assert r["competencias"] == [] and "competência com data" in r["mensagem"]
    assert "não há notas enviadas" not in r["mensagem"].lower()
    assert r["notas_sem_data"]["quantidade"] == 1 and "escritório" in r["notas_sem_data"]["aviso"]


def test_REQ118_formato_errado_so_com_notas_sem_data_avisa_delas(mcp):
    outra_empresa(mcp, nota_sem_data())
    erro = conferencia(mcp, "contador", cliente="Outra empresa A", competencia="novembro")["erro"]
    assert "AAAA-MM" in erro and "1 nota sem data de emissão" in erro


def test_REQ118_aviso_no_plural_com_duas_notas_sem_data(mcp):
    outra_empresa(mcp, nota_sem_data(), nota_sem_data(b'Id="NFe352602', "nfe-102-sem-data-2.xml"))
    r = conferencia(mcp, "contador", cliente="Outra empresa A")
    assert r["notas_sem_data"]["quantidade"] == 2
    aviso = r["notas_sem_data"]["aviso"]
    assert "2 notas sem data de emissão" in aviso and "conferi-las" in aviso


# ---------------------------------------------------------------- INV-2

def test_INV2_consultas_nao_gravam_nada(mcp):
    enviar_o_mes(mcp, nota_sem_data(), ("quebrado.xml", b"<a"))
    outra_empresa(mcp, nota_de_outubro())

    def foto():
        return {t: mcp.con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in TABELAS}

    antes = foto()
    for quem, args in (("contador", {"cliente": "Distribuidora A"}), ("contador", {"cliente": "Outra empresa A"}),
                       ("contador", {}), ("cliente", {}), ("cliente", {"cliente": "Outra empresa A"}),
                       ("contador_b", {"cliente": "Distribuidora A"})):
        for comp in ("", "2026-11", "2026-10", "2026-09", "novembro"):
            conferencia(mcp, quem, competencia=comp, **args)
    assert foto() == antes
