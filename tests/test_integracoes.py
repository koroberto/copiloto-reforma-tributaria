"""Integrações com o ERP do cliente (REQ-70 a REQ-75). O Omie é simulado: nenhum teste chama a API de verdade."""

import json
import os
import stat

import pytest
from cryptography.fernet import Fernet

from copiloto import banco, integracoes, omie


@pytest.fixture
def con(tmp_path):
    return banco.conectar(tmp_path / "t.db")


@pytest.fixture
def chave(tmp_path, monkeypatch):
    monkeypatch.delenv(integracoes.VARIAVEL, raising=False)
    return integracoes.carregar_chave(tmp_path / "pasta-do-banco")


def omie_ok(total=42, chamadas=None):
    def testar(app_key, app_secret):
        if chamadas is not None:
            chamadas.append((app_key, app_secret))
        return total
    return testar


def omie_recusa(app_key, app_secret):
    raise omie.OmieErro("O Omie recusou a chamada: ERROR: A chave de acesso não é válida.")


def test_REQ70_testa_as_chaves_antes_de_gravar(con, chave):
    chamadas = []
    i = integracoes.cadastrar(con, chave, "Omie da Distribuidora", "omie", " 1234567890 ", " segredo ",
                              "Distribuidora Silva", testar=omie_ok(42, chamadas))
    assert chamadas == [("1234567890", "segredo")]           # espaços tirados antes de testar
    assert i["nome"] == "Omie da Distribuidora" and i["sistema"] == "OMIE" and i["produtos"] == 42
    assert i["testada_em"] and [c["apelido"] for c in i["clientes"]] == ["Distribuidora Silva"]


def test_REQ70_chave_recusada_nao_grava_nada(con, chave):
    with pytest.raises(integracoes.IntegracaoErro, match="não foram salvas.*não é válida"):
        integracoes.cadastrar(con, chave, "X", "OMIE", "123", "errado", "Cliente A", testar=omie_recusa)
    assert banco.listar_integracoes(con) == []
    assert banco.listar_empresas(con) == []                   # nem o cliente foi criado


def test_REQ70_campos_obrigatorios_e_sistema(con, chave):
    with pytest.raises(integracoes.IntegracaoErro, match="App Key e o App Secret"):
        integracoes.cadastrar(con, chave, "X", "OMIE", "123", "  ", testar=omie_ok())
    with pytest.raises(integracoes.IntegracaoErro, match="Omie"):
        integracoes.cadastrar(con, chave, "X", "SAP", "123", "s", testar=omie_ok())


def test_REQ70_nome_vazio_vira_sistema_mais_cliente(con, chave):
    i = integracoes.cadastrar(con, chave, " ", "OMIE", "123", "s", "Mercadinho", testar=omie_ok())
    assert i["nome"] == "Omie de Mercadinho"


def test_REQ71_chaves_cifradas_e_nunca_devolvidas(con, chave, tmp_path):
    i = integracoes.cadastrar(con, chave, "Omie", "OMIE", "9876543210", "segredo-muito-secreto", "Cliente",
                              testar=omie_ok())
    gravado = con.execute("SELECT credencial FROM integracao").fetchone()[0]
    assert "segredo-muito-secreto" not in gravado and "9876543210" not in gravado
    assert integracoes.decifrar(chave, gravado) == ("9876543210", "segredo-muito-secreto")
    lista = json.dumps(banco.listar_integracoes(con) + [i, banco.integracao_do_cliente(con, "Cliente")])
    assert "segredo" not in lista and "9876543210" not in lista and "credencial" not in lista
    assert i["final_chave"] == "3210"
    con.commit()
    assert b"segredo-muito-secreto" not in (tmp_path / "t.db").read_bytes()


def test_REQ71_chave_da_cifra_fora_do_banco_com_permissao_600(tmp_path, monkeypatch):
    monkeypatch.delenv(integracoes.VARIAVEL, raising=False)
    pasta = tmp_path / "banco"
    k1 = integracoes.carregar_chave(pasta)
    arquivo = pasta / integracoes.ARQUIVO_CHAVE
    assert stat.S_IMODE(os.stat(arquivo).st_mode) == 0o600
    assert integracoes.carregar_chave(pasta) == k1               # a mesma chave depois de reiniciar
    outra = Fernet.generate_key()
    monkeypatch.setenv(integracoes.VARIAVEL, f"  {outra.decode()}  ")
    assert integracoes.carregar_chave(pasta) == outra             # a variável de ambiente tem preferência


def test_REQ71_chave_da_cifra_invalida_ou_pasta_sem_permissao_vira_mensagem(tmp_path, monkeypatch):
    monkeypatch.setenv(integracoes.VARIAVEL, "curta-demais")
    with pytest.raises(integracoes.IntegracaoErro, match="inválida.*44 caracteres"):
        integracoes.carregar_chave(tmp_path)
    monkeypatch.delenv(integracoes.VARIAVEL)
    (tmp_path / integracoes.ARQUIVO_CHAVE).write_bytes(b"")          # arquivo vazio ou corrompido
    with pytest.raises(integracoes.IntegracaoErro, match="inválida"):
        integracoes.carregar_chave(tmp_path)
    bloqueada = tmp_path / "sem-permissao"
    bloqueada.mkdir(mode=0o500)
    try:
        with pytest.raises(integracoes.IntegracaoErro, match="não conseguiu ler nem criar"):
            integracoes.carregar_chave(bloqueada)
    finally:
        bloqueada.chmod(0o700)


def test_REQ70_teste_no_erp_separado_do_banco(con, chave):
    """A API roda só testar_chaves em outra thread: preparar e gravar não chamam o ERP, e testar não usa o banco."""
    dados = integracoes.preparar_cadastro("", "omie", " 123 ", " s ", "  Loja  ")
    assert dados == {"nome": "Omie de Loja", "sistema": "OMIE", "app_key": "123", "app_secret": "s", "cliente": "Loja",
                     "demonstracao": False}
    assert integracoes.testar_chaves("123", "s", omie_ok(9)) == 9
    with pytest.raises(integracoes.IntegracaoErro, match="Trocar as chaves"):
        integracoes.testar_chaves("123", "s", omie_recusa, integracoes.DE_NOVO)
    i = integracoes.gravar_cadastro(con, chave, dados, 9)
    assert i["produtos"] == 9 and [c["apelido"] for c in i["clientes"]] == ["Loja"]
    k, s = integracoes.preparar_troca(con, i["id"], " 4444 ", " novo ")
    assert integracoes.gravar_troca(con, chave, i["id"], k, s, 3)["final_chave"] == "4444"
    assert integracoes.chaves_guardadas(con, chave, i["id"])[1:] == ("4444", "novo")
    assert integracoes.gravar_teste(con, i["id"], 5)["produtos"] == 5
    with pytest.raises(integracoes.IntegracaoErro, match="não existe"):
        integracoes.preparar_troca(con, 999, "1", "2")


def test_REQ72_um_cliente_uma_integracao_e_uma_integracao_varios_clientes(con, chave):
    a = integracoes.cadastrar(con, chave, "A", "OMIE", "1111", "s", "Cliente 1", testar=omie_ok())
    b = integracoes.cadastrar(con, chave, "B", "OMIE", "2222", "s", testar=omie_ok())
    c2 = banco.obter_empresa(con, "Cliente 2")
    banco.associar_integracao(con, c2, a["id"])
    assert [c["apelido"] for c in banco.obter_integracao(con, a["id"])["clientes"]] == ["Cliente 1", "Cliente 2"]
    banco.associar_integracao(con, c2, b["id"])                  # trocar: sai da A e entra na B
    assert [c["apelido"] for c in banco.obter_integracao(con, a["id"])["clientes"]] == ["Cliente 1"]
    assert banco.integracao_do_cliente(con, "Cliente 2")["id"] == b["id"]
    banco.associar_integracao(con, c2, None)                     # desfazer
    assert banco.integracao_do_cliente(con, "Cliente 2") is None
    with pytest.raises(KeyError):
        banco.associar_integracao(con, c2, 999)


def test_REQ73_importacao_usa_as_chaves_guardadas_do_cliente(con, chave):
    integracoes.cadastrar(con, chave, "Omie da Silva", "OMIE", "5555", "segredo", "Silva", testar=omie_ok())
    integ, k, s = integracoes.credenciais_do_cliente(con, chave, " Silva ")
    assert (integ["nome"], k, s) == ("Omie da Silva", "5555", "segredo")
    with pytest.raises(integracoes.IntegracaoErro, match="não tem integração"):
        integracoes.credenciais_do_cliente(con, chave, "Outro cliente")


def test_REQ74_remover_apaga_chaves_e_associacoes_e_mantem_analises(con, chave):
    i = integracoes.cadastrar(con, chave, "A", "OMIE", "1111", "s", "Cliente 1", testar=omie_ok())
    empresa = banco.obter_empresa(con, "Cliente 1")
    banco.salvar_cadastro(con, empresa, "chave-1", "OMIE", "Omie", "gravada", [], [])
    assert banco.remover_integracao(con, i["id"]) is True
    assert con.execute("SELECT COUNT(*) FROM integracao").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM cliente_integracao").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM cadastro").fetchone()[0] == 1
    assert banco.remover_integracao(con, i["id"]) is False


def test_REQ75_chave_do_servidor_trocada_pede_para_informar_de_novo(con, chave, tmp_path):
    integracoes.cadastrar(con, chave, "A", "OMIE", "1111", "s", "Cliente 1", testar=omie_ok())
    outra = integracoes.carregar_chave(tmp_path / "outro-servidor")
    with pytest.raises(integracoes.IntegracaoErro, match="Trocar as chaves"):
        integracoes.credenciais_do_cliente(con, outra, "Cliente 1")


def test_REQ75_trocar_e_testar_de_novo(con, chave):
    i = integracoes.cadastrar(con, chave, "A", "OMIE", "1111", "s", testar=omie_ok(10))
    with pytest.raises(integracoes.IntegracaoErro, match="Trocar as chaves"):
        integracoes.testar_guardada(con, chave, i["id"], testar=omie_recusa)
    with pytest.raises(integracoes.IntegracaoErro, match="não foram salvas"):
        integracoes.trocar_chaves(con, chave, i["id"], "2222", "errado", testar=omie_recusa)
    assert banco.obter_integracao(con, i["id"])["final_chave"] == "1111"   # recusada: as antigas ficam
    novo = integracoes.trocar_chaves(con, chave, i["id"], "99992222", "novo", testar=omie_ok(77))
    assert (novo["final_chave"], novo["produtos"]) == ("2222", 77)
    assert integracoes.testar_guardada(con, chave, i["id"], testar=omie_ok(78))["produtos"] == 78
    with pytest.raises(integracoes.IntegracaoErro, match="não existe"):
        integracoes.testar_guardada(con, chave, 999, testar=omie_ok())


def test_REQ72_cliente_criado_na_integracao_abre_sem_analise(con, chave):
    i = integracoes.cadastrar(con, chave, "", "OMIE", "123", "s", "Cliente novo", testar=omie_ok())
    eid = i["clientes"][0]["id"]
    assert banco.listar_clientes(con) == []                       # a lista inicial só mostra quem tem análise
    sem = banco.cliente_sem_analise(con, eid)
    assert (sem["apelido"], sem["analises"], sem["situacao"]) == ("Cliente novo", 0, None)
    assert banco.cliente_sem_analise(con, 999) is None
