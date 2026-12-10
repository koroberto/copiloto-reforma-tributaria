"""Rotas da conferência mensal na página do cliente (REQ-109 a REQ-114, REQ-119; INV-1). Nenhum teste chama a internet."""

import pytest
from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from copiloto import acesso, banco
from copiloto.conferencia_mensal import O_QUE_FAZER
from test_conferencia_historico import analise, leite_200034, nota_de_outubro, xmls_do_exemplo

SENHA = "senha-forte-123"


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    from web import api
    for nome in ("TYPESAFE_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(nome, raising=False)
    con = banco.conectar(tmp_path / "c.db")
    monkeypatch.setattr(api, "_con", con)
    monkeypatch.setattr(api, "LOTES", {})
    monkeypatch.setattr(api, "_chave_cifra", Fernet.generate_key())
    monkeypatch.setattr(api, "LIMITADOR", acesso.Limitador())
    a = acesso.criar_escritorio(con, "Escritório A")
    b = acesso.criar_escritorio(con, "Escritório B")
    acesso.criar_usuario(con, a, "contador@a.test", "Contador A", "CONTADOR", senha=SENHA, trocar_senha=False)
    acesso.criar_usuario(con, b, "contador@b.test", "Contador B", "CONTADOR", senha=SENHA, trocar_senha=False)
    empresa = banco.obter_empresa(con, "Distribuidora A", escritorio_id=a)
    return api, con, a, empresa


def entrar(api, email):
    c = TestClient(api.app, base_url="https://testserver")
    assert c.post("/api/login", json={"email": email, "senha": SENHA}).status_code == 200
    return c


def enviar(c, empresa, arquivos):
    return c.post(f"/api/clientes/{empresa}/notas",
                  files=[("arquivos", (nome, dados, "text/xml")) for nome, dados in arquivos])


def notas_gravadas(con):
    return con.execute("SELECT COUNT(*) FROM nota_fiscal").fetchone()[0]


def situacoes(c, empresa, competencia="2026-11"):
    d = c.get(f"/api/clientes/{empresa}/conferencias?competencia={competencia}").json()
    return {(i["nota"], i["item"]): i["situacao"] for i in d["itens"]}


def test_REQ109_envio_pela_rota_acha_os_erros_plantados(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    r = enviar(c, empresa, xmls_do_exemplo())
    assert r.status_code == 200, r.text
    b = r.json()["resumo"][0]
    assert (b["competencia"], b["notas"], b["itens"]) == ("2026-11", 6, 14)
    assert b["contagens"] == {"OK": 9, "CCLASSTRIB_DIVERGENTE": 1, "CCLASSTRIB_AUSENTE": 1, "CODIGO_INEXISTENTE": 1,
                              "PRODUTO_SEM_ENQUADRAMENTO": 2}
    lista = c.get(f"/api/clientes/{empresa}/conferencias").json()["competencias"]
    assert [x["competencia"] for x in lista] == ["2026-11"] and lista[0]["produtos_novos"] == 1
    d = c.get(f"/api/clientes/{empresa}/conferencias?competencia=2026-11").json()
    assert len(d["itens"]) == 5 and [p["codigo"] for p in d["produtos_novos"]] == ["1035"]


def test_REQ109_arquivo_grande_recusa_o_envio_inteiro(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    r = enviar(c, empresa, xmls_do_exemplo() + [("enorme.xml", b"<x>" + b" " * (6 * 1024 * 1024) + b"</x>")])
    assert r.status_code == 400 and "enorme.xml" in r.json()["erro"]
    assert notas_gravadas(con) == 0
    assert con.execute("SELECT COUNT(*) FROM envio_nota").fetchone()[0] == 0


def test_REQ109_xml_com_defeito_vai_para_nao_lidos_e_os_outros_sao_conferidos(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    r = enviar(c, empresa, xmls_do_exemplo() + [("quebrado.xml", b"<nfeProc><NFe")])
    assert r.status_code == 200
    assert [(n["arquivo"], bool(n["motivo"])) for n in r.json()["nao_lidos"]] == [("quebrado.xml", True)]
    assert r.json()["resumo"][0]["notas"] == 6 and notas_gravadas(con) == 6


def test_REQ110_reenvio_pela_rota_nao_duplica(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    enviar(c, empresa, xmls_do_exemplo())
    r = enviar(c, empresa, xmls_do_exemplo())
    assert (r.json()["resumo"][0]["notas"], r.json()["resumo"][0]["itens"]) == (6, 14)
    assert notas_gravadas(con) == 6


def test_REQ111_decisao_nova_liberada_vale_no_reenvio(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    enviar(c, empresa, xmls_do_exemplo())
    assert situacoes(c, empresa)[("102", 1)] == "CCLASSTRIB_DIVERGENTE"
    analise(con, empresa, "nova", [leite_200034()])
    enviar(c, empresa, xmls_do_exemplo())
    assert ("102", 1) not in situacoes(c, empresa)        # saiu da lista dos fora do OK


def test_REQ112_sem_analise_liberada_responde_409_e_nao_grava(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa, pendente=True)
    c = entrar(api, "contador@a.test")
    r = enviar(c, empresa, xmls_do_exemplo())
    assert r.status_code == 409 and "terminar e liberar a análise" in r.json()["erro"]
    assert notas_gravadas(con) == 0


def test_REQ113_historico_pela_rota(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    enviar(c, empresa, [nota_de_outubro()])
    enviar(c, empresa, xmls_do_exemplo())
    lista = c.get(f"/api/clientes/{empresa}/conferencias").json()["competencias"]
    assert [x["competencia"] for x in lista] == ["2026-11", "2026-10"]
    assert lista[1]["tudo_certo"] is True and lista[0]["tudo_certo"] is False
    assert c.get(f"/api/clientes/{empresa}/conferencias?competencia=2026-01").status_code == 404


def test_REQ114_secao_na_pagina_e_situacoes_em_palavras(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    pagina = c.get("/").text
    assert "Conferência mensal" in pagina and 'id="h-conf"' in pagina
    assert "CCLASSTRIB_DIVERGENTE" not in pagina           # a tela usa o texto que vem da API
    enviar(c, empresa, xmls_do_exemplo())
    d = c.get(f"/api/clientes/{empresa}/conferencias?competencia=2026-11").json()
    for i in d["itens"]:
        assert i["situacao_em_palavras"] and i["o_que_fazer"] == O_QUE_FAZER[i["situacao"]]
    for p in d["resumo"]["pendencias"]:
        assert p["situacao_em_palavras"] and p["o_que_fazer"] == O_QUE_FAZER[p["situacao"]]


def test_REQ119_planilha_dos_produtos_novos_entra_na_nova_analise(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    c = entrar(api, "contador@a.test")
    enviar(c, empresa, xmls_do_exemplo())
    r = c.get(f"/api/clientes/{empresa}/conferencias/produtos-novos.csv?competencia=2026-11")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "2026-11" in r.headers["content-disposition"]
    assert r.content.decode("utf-8-sig").splitlines() == ["codigo;descricao;ncm", "1035;GRANOLA COM CASTANHAS 800G;19042000"]
    lote = c.post("/api/lotes", data={"empresa": "Distribuidora A"},
                  files=[("arquivos", ("produtos-novos-2026-11.csv", r.content, "text/csv"))])
    assert lote.status_code == 200, lote.text
    assert [(i["codigo"], i["erros"]) for i in lote.json()["itens"]] == [("1035", [])]
    assert c.get(f"/api/clientes/{empresa}/conferencias/produtos-novos.csv?competencia=2026-01").status_code == 404


def test_INV1_outro_escritorio_recebe_404_nas_tres_rotas(ambiente):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    enviar(entrar(api, "contador@a.test"), empresa, xmls_do_exemplo())
    cb = entrar(api, "contador@b.test")
    assert enviar(cb, empresa, xmls_do_exemplo()).status_code == 404
    assert cb.get(f"/api/clientes/{empresa}/conferencias").status_code == 404
    assert cb.get(f"/api/clientes/{empresa}/conferencias?competencia=2026-11").status_code == 404
    assert cb.get(f"/api/clientes/{empresa}/conferencias/produtos-novos.csv?competencia=2026-11").status_code == 404
    assert notas_gravadas(con) == 6


def test_INV1_cliente_recebe_403_no_envio(ambiente):
    api, con, a, empresa = ambiente
    analise(con, empresa)
    acesso.criar_usuario(con, a, "dono@a.test", "Dono", "CLIENTE", senha=SENHA, empresa_id=empresa, trocar_senha=False)
    cli = entrar(api, "dono@a.test")
    assert enviar(cli, empresa, xmls_do_exemplo()).status_code == 403
    assert cli.get(f"/api/clientes/{empresa}/conferencias").status_code == 403
    assert notas_gravadas(con) == 0


def test_REQ109_limite_de_arquivos_por_envio_tem_mensagem_propria(ambiente, monkeypatch):
    api, con, _, empresa = ambiente
    analise(con, empresa)
    monkeypatch.setattr(api, "MAX_NOTAS", 3)
    r = enviar(entrar(api, "contador@a.test"), empresa, xmls_do_exemplo())
    assert r.status_code == 400 and "até 3 notas" in r.json()["erro"]
    assert notas_gravadas(con) == 0


def test_REQ112_recusa_antes_de_ler_os_arquivos(ambiente, monkeypatch):
    api, con, _, empresa = ambiente
    analise(con, empresa, pendente=True)
    def nao_pode_ler(*_):
        raise AssertionError("leu os XMLs antes de recusar")
    monkeypatch.setattr(api.conferencia_historico, "ler_envio", nao_pode_ler)
    r = enviar(entrar(api, "contador@a.test"), empresa, xmls_do_exemplo())
    assert r.status_code == 409 and "terminar e liberar a análise" in r.json()["erro"]
