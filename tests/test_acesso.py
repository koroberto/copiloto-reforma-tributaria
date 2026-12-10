"""Testes do núcleo de acesso: escritório, usuários, sessões e tokens (REQ-85 a REQ-87, REQ-91 a REQ-94)."""

import sqlite3

import pytest

from copiloto import acesso, banco
from tests.test_banco import exemplo, gravar


@pytest.fixture
def con(tmp_path):
    return banco.conectar(tmp_path / "c.db")


def escritorio_com_admin(con, nome="Escritório A", email="admin@a.test", senha="senha-forte-123"):
    eid = acesso.criar_escritorio(con, nome)
    uid, _ = acesso.criar_usuario(con, eid, email, "Admin A", "ADMIN", senha=senha, trocar_senha=False)
    return eid, uid


def test_REQ85_senha_guardada_so_como_hash_scrypt_com_sal(con):
    eid, uid = escritorio_com_admin(con)
    guardado = con.execute("SELECT senha_hash FROM usuario WHERE id = ?", (uid,)).fetchone()[0]
    assert guardado.startswith("scrypt$") and "senha-forte-123" not in guardado
    outro_eid = acesso.criar_escritorio(con, "Escritório B")
    uid2, _ = acesso.criar_usuario(con, outro_eid, "b@b.test", "B", "ADMIN", senha="senha-forte-123")
    guardado2 = con.execute("SELECT senha_hash FROM usuario WHERE id = ?", (uid2,)).fetchone()[0]
    assert guardado != guardado2                       # sal próprio: a mesma senha não dá o mesmo hash
    assert acesso.senha_confere("senha-forte-123", guardado)
    assert not acesso.senha_confere("senha-forte-124", guardado)
    assert not acesso.senha_confere("x", "lixo")


def test_REQ85_papel_e_empresa_do_cliente(con):
    eid, _ = escritorio_com_admin(con)
    with pytest.raises(acesso.AcessoErro):
        acesso.criar_usuario(con, eid, "x@a.test", "X", "DONO")
    with pytest.raises(acesso.AcessoErro, match="empresa"):
        acesso.criar_usuario(con, eid, "c@a.test", "Cliente", "CLIENTE")
    outro = acesso.criar_escritorio(con, "Escritório B")
    empresa_b = banco.obter_empresa(con, "Mercado B", escritorio_id=outro)
    with pytest.raises(acesso.AcessoErro, match="empresa"):
        acesso.criar_usuario(con, eid, "c@a.test", "Cliente", "CLIENTE", empresa_id=empresa_b)
    empresa_a = banco.obter_empresa(con, "Mercado A", escritorio_id=eid)
    uid, _ = acesso.criar_usuario(con, eid, "c@a.test", "Cliente", "CLIENTE", empresa_id=empresa_a)
    u = acesso.usuario_por_id(con, uid)
    assert (u.papel, u.empresa_id, u.empresa, u.escritorio) == ("CLIENTE", empresa_a, "Mercado A", "Escritório A")


def test_REQ86_sessao_guarda_so_o_hash_e_vence_em_12_horas(con):
    _, uid = escritorio_com_admin(con)
    token = acesso.criar_sessao(con, uid)
    assert len(token) >= 40
    guardados = [r[0] for r in con.execute("SELECT token_hash FROM sessao")]
    assert guardados and token not in guardados
    assert acesso.usuario_da_sessao(con, token).id == uid
    assert acesso.usuario_da_sessao(con, token + "x") is None
    con.execute("UPDATE sessao SET expira_em = datetime('now', '-1 minute')")
    assert acesso.usuario_da_sessao(con, token) is None


def test_REQ86_sair_encerra_a_sessao(con):
    _, uid = escritorio_com_admin(con)
    token = acesso.criar_sessao(con, uid)
    acesso.encerrar_sessao(con, token)
    assert acesso.usuario_da_sessao(con, token) is None


def test_REQ86_usuario_desativado_perde_a_sessao(con):
    eid, uid = escritorio_com_admin(con)
    outro, _ = acesso.criar_usuario(con, eid, "c2@a.test", "Contador", "CONTADOR", senha="senha-forte-999",
                                    trocar_senha=False)
    token = acesso.criar_sessao(con, outro)
    assert acesso.desativar_usuario(con, eid, outro)
    assert acesso.usuario_da_sessao(con, token) is None
    assert acesso.autenticar(con, "c2@a.test", "senha-forte-999") is None


def test_REQ87_autenticar_sem_distinguir_email_e_senha(con):
    _, uid = escritorio_com_admin(con)
    assert acesso.autenticar(con, "ADMIN@a.test ", "senha-forte-123").id == uid     # e-mail sem caixa e espaço
    assert acesso.autenticar(con, "admin@a.test", "errada-123456") is None
    assert acesso.autenticar(con, "ninguem@a.test", "senha-forte-123") is None


def test_REQ87_limitador_bloqueia_depois_de_5_erros_por_15_minutos():
    agora = [1000.0]
    lim = acesso.Limitador(relogio=lambda: agora[0])
    for _ in range(5):
        assert not lim.bloqueado("email:a", "ip:1")
        lim.falhou("email:a", "ip:1")
    assert lim.bloqueado("email:a") and lim.bloqueado("ip:1") and lim.bloqueado("email:outro", "ip:1")
    assert not lim.bloqueado("email:b", "ip:2")
    agora[0] += 15 * 60 + 1
    assert not lim.bloqueado("email:a", "ip:1")


def test_REQ91_senha_provisoria_mostrada_uma_vez_e_troca_obrigatoria(con):
    eid, _ = escritorio_com_admin(con)
    uid, provisoria = acesso.criar_usuario(con, eid, "contador@a.test", "Contador", "CONTADOR")
    assert provisoria and len(provisoria) >= 12
    u = acesso.autenticar(con, "contador@a.test", provisoria)
    assert u.id == uid and u.trocar_senha is True
    acesso.trocar_senha(con, uid, provisoria, "minha-senha-nova-1")
    assert acesso.usuario_por_id(con, uid).trocar_senha is False


def test_REQ91_email_repetido_e_recusado(con):
    eid, _ = escritorio_com_admin(con)
    outro = acesso.criar_escritorio(con, "Escritório B")
    with pytest.raises(acesso.AcessoErro, match="e-mail"):
        acesso.criar_usuario(con, outro, "Admin@A.test", "Outro", "ADMIN")


def test_REQ91_quem_pode_cadastrar_quem():
    assert acesso.pode_cadastrar("ADMIN", "CONTADOR") and acesso.pode_cadastrar("ADMIN", "ADMIN")
    assert acesso.pode_cadastrar("CONTADOR", "CLIENTE")
    assert not acesso.pode_cadastrar("CONTADOR", "CONTADOR") and not acesso.pode_cadastrar("CONTADOR", "ADMIN")
    assert not acesso.pode_cadastrar("CLIENTE", "CLIENTE")


@pytest.mark.parametrize("atual, nova, motivo", [("errada-123456", "outra-senha-boa", "atual"),
                                                 ("senha-forte-123", "curta", "10 caracteres"),
                                                 ("senha-forte-123", "senha-forte-123", "igual")])
def test_REQ92_troca_de_senha_recusada(con, atual, nova, motivo):
    _, uid = escritorio_com_admin(con)
    with pytest.raises(acesso.AcessoErro, match=motivo):
        acesso.trocar_senha(con, uid, atual, nova)
    assert acesso.autenticar(con, "admin@a.test", "senha-forte-123") is not None


def test_REQ92_trocar_a_senha_encerra_as_outras_sessoes(con):
    _, uid = escritorio_com_admin(con)
    velha = acesso.criar_sessao(con, uid)
    acesso.trocar_senha(con, uid, "senha-forte-123", "senha-nova-bem-longa")
    assert acesso.usuario_da_sessao(con, velha) is None
    assert acesso.autenticar(con, "admin@a.test", "senha-nova-bem-longa").id == uid


def test_REQ93_token_mostrado_uma_vez_guardado_so_o_hash(con):
    _, uid = escritorio_com_admin(con)
    tid, token = acesso.criar_token_api(con, uid, "Claude Desktop")
    assert token.startswith("cop_")
    linha = con.execute("SELECT token_hash, prefixo FROM token_api WHERE id = ?", (tid,)).fetchone()
    assert token not in linha and token.startswith(linha[1])
    lista = acesso.listar_tokens(con, uid)
    assert lista[0]["nome"] == "Claude Desktop" and lista[0]["ultimo_uso"] == "" and "token" not in lista[0]
    assert acesso.usuario_do_token(con, token).id == uid
    assert acesso.listar_tokens(con, uid)[0]["ultimo_uso"] != ""
    assert acesso.usuario_do_token(con, "cop_falso") is None


def test_REQ93_token_revogado_para_de_valer_e_so_o_dono_revoga(con):
    eid, uid = escritorio_com_admin(con)
    outro, _ = acesso.criar_usuario(con, eid, "c2@a.test", "Contador", "CONTADOR", senha="senha-forte-999")
    tid, token = acesso.criar_token_api(con, uid, "MCP")
    assert not acesso.revogar_token(con, outro, tid)
    assert acesso.usuario_do_token(con, token) is not None
    assert acesso.revogar_token(con, uid, tid)
    assert acesso.usuario_do_token(con, token) is None


def test_REQ94_banco_antigo_ganha_o_escritorio_de_demonstracao(tmp_path):
    arquivo = tmp_path / "antigo.db"
    con = banco.conectar(arquivo)
    gravar(con, "velha")
    banco.registrar_conferencia(con, "velha", True)
    con.close()
    # volta a tabela empresa ao formato antigo (apelido único no banco inteiro, sem escritório)
    velho = sqlite3.connect(arquivo)
    velho.executescript("""PRAGMA foreign_keys = OFF;
        CREATE TABLE empresa_velha (id INTEGER PRIMARY KEY, apelido TEXT NOT NULL UNIQUE,
            regime TEXT NOT NULL DEFAULT 'LUCRO_PRESUMIDO', uf TEXT, criada_em TEXT NOT NULL DEFAULT (datetime('now')));
        INSERT INTO empresa_velha SELECT id, apelido, regime, uf, criada_em FROM empresa;
        DROP TABLE empresa; ALTER TABLE empresa_velha RENAME TO empresa;
        DROP TABLE IF EXISTS usuario; DROP TABLE IF EXISTS sessao; DROP TABLE IF EXISTS token_api;
        DROP TABLE escritorio;""")
    velho.commit()
    velho.close()

    con = banco.conectar(arquivo)
    demo = con.execute("SELECT id FROM escritorio WHERE nome = ?", (banco.ESCRITORIO_DEMO,)).fetchone()[0]
    assert con.execute("SELECT DISTINCT escritorio_id FROM empresa").fetchall() == [(demo,)]
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    reaberta = banco.carregar_cadastro(con, "velha")
    assert len(reaberta["itens"]) == 34 and reaberta["automaticos_conferidos"] is True
    assert reaberta["escritorio_id"] == demo
    assert [a["chave"] for a in banco.listar_analises(con, escritorio_id=demo)] == ["velha"]


def test_REQ94_mesmo_apelido_em_escritorios_diferentes(con):
    a = acesso.criar_escritorio(con, "Escritório A")
    b = acesso.criar_escritorio(con, "Escritório B")
    ea = banco.obter_empresa(con, "Mercado Central", escritorio_id=a)
    eb = banco.obter_empresa(con, "Mercado Central", escritorio_id=b)
    assert ea != eb and banco.obter_empresa(con, "Mercado Central", escritorio_id=a) == ea
    itens, avisos = exemplo()
    banco.salvar_cadastro(con, ea, "la", "EXEMPLO", "x", "gravada", avisos, itens)
    assert banco.listar_analises(con, escritorio_id=b) == []
    assert [c["id"] for c in banco.listar_clientes(con, escritorio_id=a)] == [ea]
    assert banco.listar_clientes(con, escritorio_id=b) == []


def test_REQ92_senha_nova_longa_demais_e_recusada(con):
    _, uid = escritorio_com_admin(con)
    with pytest.raises(acesso.AcessoErro, match="200"):
        acesso.trocar_senha(con, uid, "senha-forte-123", "x" * 201)


def test_REQ93_trocar_a_senha_revoga_os_tokens(con):
    _, uid = escritorio_com_admin(con)
    _, token = acesso.criar_token_api(con, uid, "MCP")
    acesso.trocar_senha(con, uid, "senha-forte-123", "senha-nova-bem-longa")
    assert acesso.usuario_do_token(con, token) is None
