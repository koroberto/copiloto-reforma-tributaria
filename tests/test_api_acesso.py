"""Testes das rotas com login, papéis e escritórios (REQ-86 a REQ-93, REQ-95). Nenhum teste chama a internet."""

import csv

import pytest
from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from copiloto import acesso, banco
from copiloto import lote as lt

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
    acesso.criar_usuario(con, a, "admin@a.test", "Admin A", "ADMIN", senha=SENHA, trocar_senha=False)
    acesso.criar_usuario(con, a, "contador@a.test", "Contador A", "CONTADOR", senha=SENHA, trocar_senha=False)
    acesso.criar_usuario(con, b, "contador@b.test", "Contador B", "CONTADOR", senha=SENHA, trocar_senha=False)
    return api, con, a, b


def entrar(api, email, senha=SENHA):
    c = TestClient(api.app, base_url="https://testserver")
    r = c.post("/api/login", json={"email": email, "senha": senha})
    assert r.status_code == 200, r.text
    return c


def analise_exemplo(c, empresa="Distribuidora A"):
    r = c.post("/api/lotes", data={"exemplo": "1", "empresa": empresa})
    assert r.status_code == 200, r.text
    return r.json()


def cliente_da_empresa(api, con, escritorio, empresa_id, email="cliente@a.test"):
    acesso.criar_usuario(con, escritorio, email, "Dono", "CLIENTE", senha=SENHA, empresa_id=empresa_id,
                         trocar_senha=False)
    return entrar(api, email)


def test_REQ88_sem_login_a_api_responde_401(ambiente):
    api = ambiente[0]
    c = TestClient(api.app, base_url="https://testserver")
    for metodo, rota in (("get", "/api/info"), ("get", "/api/clientes"), ("get", "/api/historico"),
                         ("get", "/api/integracoes"), ("post", "/api/lotes"), ("get", "/api/lotes/abc"),
                         ("get", "/api/me"), ("get", "/api/tokens"), ("get", "/api/usuarios")):
        assert getattr(c, metodo)(rota).status_code == 401, rota
    assert c.get("/").status_code == 200


def test_REQ86_login_abre_sessao_em_cookie_protegido_e_sair_fecha(ambiente):
    api = ambiente[0]
    c = TestClient(api.app, base_url="https://testserver")
    r = c.post("/api/login", json={"email": "contador@a.test", "senha": SENHA})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie and "max-age=43200" in cookie
    me = c.get("/api/me").json()
    assert (me["papel"], me["escritorio"], me["nome"]) == ("CONTADOR", "Escritório A", "Contador A")
    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/me").status_code == 401


def test_REQ87_mesma_mensagem_e_bloqueio_depois_de_5_erros(ambiente):
    api = ambiente[0]
    c = TestClient(api.app, base_url="https://testserver")
    r1 = c.post("/api/login", json={"email": "contador@a.test", "senha": "errada-000000"})
    r2 = c.post("/api/login", json={"email": "ninguem@a.test", "senha": SENHA})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()
    for _ in range(3):
        c.post("/api/login", json={"email": "contador@a.test", "senha": "errada-000000"})
    r = c.post("/api/login", json={"email": "contador@a.test", "senha": SENHA})
    assert r.status_code == 429 and "15 minutos" in r.json()["erro"]


def test_REQ89_outro_escritorio_nao_ve_nem_mexe(ambiente):
    api, con, a, b = ambiente
    ca = entrar(api, "contador@a.test")
    lid = analise_exemplo(ca)["id"]
    cb = entrar(api, "contador@b.test")
    assert cb.get(f"/api/lotes/{lid}").status_code == 404
    assert cb.post(f"/api/lotes/{lid}/itens/1", json={"decisao": "PADRAO"}).status_code == 404
    assert cb.get(f"/api/lotes/{lid}/planilha.csv").status_code == 404
    assert cb.get(f"/api/lotes/{lid}/relatorio").status_code == 404
    assert cb.get("/api/historico").json()["analises"] == []
    assert cb.get("/api/clientes").json()["total"] == 0
    empresa_a = ca.get("/api/historico").json()["clientes"][0]["id"]
    assert cb.get(f"/api/historico?empresa={empresa_a}").json()["clientes"] == []
    integ = ca.post("/api/integracoes", json={"sistema": "OMIE_DEMO", "nome": "Demo A",
                                              "cliente": "Distribuidora A"}).json()
    assert cb.get("/api/integracoes").json()["integracoes"] == []
    assert cb.post(f"/api/integracoes/{integ['id']}/testar").status_code == 404
    assert cb.delete(f"/api/integracoes/{integ['id']}").status_code == 404
    assert cb.post("/api/clientes/integracao", json={"empresa_id": empresa_a, "integracao_id": None}).status_code == 404
    # o mesmo apelido no escritório B é outro cliente
    lid_b = analise_exemplo(cb)["id"]
    assert cb.get("/api/historico").json()["clientes"][0]["id"] != empresa_a
    assert ca.get(f"/api/lotes/{lid_b}").status_code == 404


def test_REQ90_cliente_so_ve_a_propria_empresa_e_nao_decide(ambiente):
    api, con, a, _ = ambiente
    ca = entrar(api, "contador@a.test")
    lid = analise_exemplo(ca)["id"]
    outra = analise_exemplo(ca, "Outra empresa A")["id"]
    empresa = next(c["id"] for c in ca.get("/api/historico").json()["clientes"] if c["apelido"] == "Distribuidora A")
    cli = cliente_da_empresa(api, con, a, empresa)
    assert cli.get(f"/api/lotes/{lid}").status_code == 200
    assert cli.get(f"/api/lotes/{lid}/duvidas.csv").status_code == 200
    assert cli.get(f"/api/lotes/{outra}").status_code == 404
    h = cli.get("/api/historico").json()
    assert {x["cliente"] for x in h["analises"]} == {"Distribuidora A"} and len(h["clientes"]) == 1
    for metodo, rota, corpo in (("post", f"/api/lotes/{lid}/itens/1", {"decisao": "PADRAO"}),
                                ("post", f"/api/lotes/{lid}/conferencia", {"conferido": True}),
                                ("post", f"/api/lotes/{lid}/erp", {"erp": "omie"}),
                                ("post", "/api/consulta", {"descricao": "Arroz", "ncm": "10063021"}),
                                ("get", "/api/integracoes", None), ("get", "/api/clientes", None),
                                ("get", "/api/usuarios", None), ("post", "/api/credito", None)):
        r = getattr(cli, metodo)(rota, json=corpo) if corpo is not None else getattr(cli, metodo)(rota)
        assert r.status_code == 403, rota
    assert cli.post("/api/lotes", data={"exemplo": "1"}).status_code == 403


def test_REQ91_senha_provisoria_e_quem_cadastra_quem(ambiente):
    api, con, a, _ = ambiente
    ca = entrar(api, "contador@a.test")
    analise_exemplo(ca)
    empresa = ca.get("/api/historico").json()["clientes"][0]["id"]
    assert ca.post("/api/usuarios", json={"email": "c2@a.test", "nome": "C2", "papel": "CONTADOR"}).status_code == 403
    r = ca.post("/api/usuarios", json={"email": "dono@a.test", "nome": "Dono", "papel": "CLIENTE",
                                       "empresa_id": empresa})
    assert r.status_code == 200 and len(r.json()["senha_provisoria"]) >= 12
    assert ca.post("/api/usuarios", json={"email": "dono@a.test", "nome": "Dono", "papel": "CLIENTE",
                                          "empresa_id": empresa}).status_code == 400
    novo = entrar(api, "dono@a.test", r.json()["senha_provisoria"])
    assert novo.get("/api/me").json()["trocar_senha"] is True
    lista = ca.get("/api/usuarios").json()["usuarios"]
    assert all("senha" not in u for u in lista) and {u["email"] for u in lista} >= {"dono@a.test"}
    adm = entrar(api, "admin@a.test")
    assert adm.post("/api/usuarios", json={"email": "c3@a.test", "nome": "C3", "papel": "CONTADOR"}).status_code == 200
    cb = entrar(api, "contador@b.test")       # empresa de outro escritório
    assert cb.post("/api/usuarios", json={"email": "x@b.test", "nome": "X", "papel": "CLIENTE",
                                          "empresa_id": empresa}).status_code == 404


def test_REQ92_troca_de_senha_pela_api(ambiente):
    api = ambiente[0]
    c = entrar(api, "contador@a.test")
    r = c.post("/api/senha", json={"atual": "errada-0000000", "nova": "outra-senha-boa"})
    assert r.status_code == 400 and "atual" in r.json()["erro"]
    assert c.post("/api/senha", json={"atual": SENHA, "nova": "outra-senha-boa"}).status_code == 200
    assert c.get("/api/me").status_code == 200           # a sessão de quem trocou continua
    entrar(api, "contador@a.test", "outra-senha-boa")


def test_REQ93_token_pessoal_vale_como_o_usuario_e_pode_ser_revogado(ambiente):
    api = ambiente[0]
    c = entrar(api, "contador@a.test")
    r = c.post("/api/tokens", json={"nome": "Claude Desktop"}).json()
    token = r["token"]
    assert token.startswith("cop_") and all("token" not in t for t in c.get("/api/tokens").json()["tokens"])
    sem_cookie = TestClient(api.app, base_url="https://testserver")
    me = sem_cookie.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["email"] == "contador@a.test"
    assert c.delete(f"/api/tokens/{r['id']}").status_code == 200
    assert sem_cookie.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_REQ95_relatorio_usa_o_nome_gravado(ambiente):
    api = ambiente[0]
    c = entrar(api, "contador@a.test")
    lote = analise_exemplo(c)
    lid = lote["id"]
    with lt.EXEMPLOS.joinpath("gabarito-cadastro-exemplo.csv").open(encoding="utf-8-sig") as f:
        gabarito = {l["codigo"]: l for l in csv.DictReader(f, delimiter=";")}
    for item in lote["itens"]:
        if item["status"] != "AUTOMATICO":
            g = gabarito[item["codigo"]]
            r = c.post(f"/api/lotes/{lid}/itens/{item['id']}",
                       json={"decisao": g["enquadramento"], "cclasstrib": g["cclasstrib"],
                             "observacao": g["observacao"] or "conferido pelo contador"}).json()
            assert "erro_item" not in r, r.get("erro_item")
    assert c.post(f"/api/lotes/{lid}/conferencia", json={"conferido": True}).json()["pronto"] is True
    html = c.get(f"/api/lotes/{lid}/relatorio.html?cliente=Empresa+Inventada").text
    assert "Distribuidora A" in html and "Empresa Inventada" not in html


def test_REQ96_portal_abre_e_o_cliente_le_a_analise_pronta(ambiente):
    api, con, a, _ = ambiente
    sem_login = TestClient(api.app, base_url="https://testserver")
    pagina = sem_login.get("/portal")
    assert pagina.status_code == 200 and "Portal do cliente" in pagina.text
    c = entrar(api, "contador@a.test")
    lote = analise_exemplo(c)
    lid = lote["id"]
    with lt.EXEMPLOS.joinpath("gabarito-cadastro-exemplo.csv").open(encoding="utf-8-sig") as f:
        gabarito = {l["codigo"]: l for l in csv.DictReader(f, delimiter=";")}
    for item in lote["itens"]:
        if item["status"] != "AUTOMATICO":
            g = gabarito[item["codigo"]]
            c.post(f"/api/lotes/{lid}/itens/{item['id']}", json={"decisao": g["enquadramento"], "cclasstrib":
                   g["cclasstrib"], "observacao": g["observacao"] or "conferido pelo contador"})
    c.post(f"/api/lotes/{lid}/conferencia", json={"conferido": True})
    empresa = c.get("/api/historico").json()["clientes"][0]["id"]
    cli = cliente_da_empresa(api, con, a, empresa)
    h = cli.get("/api/historico").json()
    assert h["analises"][0]["situacao"] == "PRONTA"
    assert cli.get(f"/api/lotes/{lid}/relatorio").json()["total"]["economia"] is not None
    assert cli.get(f"/api/lotes/{lid}/planilha.csv").status_code == 200
    assert cli.get(f"/api/lotes/{lid}/relatorio.html").status_code == 200


def test_REQ97_analise_incompleta_nao_mostra_valores(ambiente):
    api, con, a, _ = ambiente
    c = entrar(api, "contador@a.test")
    lid = analise_exemplo(c)["id"]
    empresa = c.get("/api/historico").json()["clientes"][0]["id"]
    cli = cliente_da_empresa(api, con, a, empresa)
    assert cli.get("/api/historico").json()["analises"][0]["situacao"] == "EM_REVISAO"
    assert cli.get(f"/api/lotes/{lid}/relatorio").status_code == 409
    assert cli.get(f"/api/lotes/{lid}/planilha.csv").status_code == 409


def test_REQ86_escrita_com_sessao_vinda_de_outra_origem_e_recusada(ambiente):
    api = ambiente[0]
    c = entrar(api, "admin@a.test")
    r = c.post("/api/tokens", json={"nome": "x"}, headers={"Origin": "https://outro.caioroberto.com.br"})
    assert r.status_code == 403
    assert c.post("/api/tokens", json={"nome": "x"}, headers={"Origin": "https://testserver"}).status_code == 200
    fora = TestClient(api.app, base_url="https://testserver")
    r = fora.post("/api/login", json={"email": "admin@a.test", "senha": SENHA}, headers={"Origin": "https://mal.example"})
    assert r.status_code == 403
