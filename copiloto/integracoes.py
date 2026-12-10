"""Integrações com o ERP do cliente (REQ-70 a REQ-75): as chaves são informadas uma vez, ficam cifradas no servidor
e cada cliente é associado a uma integração. A nova análise desse cliente busca os produtos sem pedir as chaves.

Cifra: Fernet (AES-128-CBC + HMAC-SHA256, biblioteca cryptography). A chave da cifra fica fora do banco: na
variável COPILOTO_CHAVE_INTEGRACOES ou, sem ela, num arquivo chave-integracoes.key (permissão 600) na pasta do
banco. Quem copia só o banco não consegue ler as chaves. Elas nunca voltam para a tela nem vão para o log: a
lista mostra só os 4 últimos dígitos da App Key.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from copiloto import banco, omie, omie_demo

SISTEMAS = {"OMIE": "Omie"}                 # sistemas com importação de produtos (Bling e Tiny: próximas versões)
DEMONSTRACAO = "OMIE_DEMO"                  # Omie de demonstração: dados fictícios, sem chaves (REQ-76)
CHAVE_DEMO = "DEMO"


def funcoes(demonstracao: bool):
    """(testar_conexao, listar_produtos) do Omie real ou do de demonstração: o resto do caminho é o mesmo."""
    if demonstracao:
        return omie_demo.testar_conexao, omie_demo.listar_produtos
    return omie.testar_conexao, omie.listar_produtos
VARIAVEL = "COPILOTO_CHAVE_INTEGRACOES"
ARQUIVO_CHAVE = "chave-integracoes.key"


class IntegracaoErro(Exception):
    """Erro com mensagem pronta para o contador."""


def carregar_chave(pasta: str | Path) -> bytes:
    """Chave da cifra: da variável de ambiente ou do arquivo na pasta do banco (criado na primeira vez).
    Chave inválida ou pasta sem permissão viram IntegracaoErro com mensagem clara, não erro 500."""
    try:
        if os.environ.get(VARIAVEL):
            chave = os.environ[VARIAVEL].strip().encode()
            origem = f"a variável {VARIAVEL}"
        else:
            arquivo = Path(pasta) / ARQUIVO_CHAVE
            origem = f"o arquivo {arquivo}"
            if arquivo.exists():
                chave = arquivo.read_bytes().strip()
            else:
                Path(pasta).mkdir(parents=True, exist_ok=True)
                chave = Fernet.generate_key()
                fd = os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(chave)
    except OSError as e:
        raise IntegracaoErro("O servidor não conseguiu ler nem criar a chave de segurança das integrações "
                             f"({e.strerror}). Avise quem cuida do servidor.") from None
    try:
        Fernet(chave)
    except ValueError:
        raise IntegracaoErro(f"A chave de segurança das integrações ({origem}) é inválida. Avise quem cuida do "
                             "servidor: ela deve ter 44 caracteres, gerada com Fernet.generate_key().") from None
    return chave


def cifrar(chave: bytes, app_key: str, app_secret: str) -> str:
    return Fernet(chave).encrypt(json.dumps({"app_key": app_key, "app_secret": app_secret}).encode()).decode()


def decifrar(chave: bytes, texto: str) -> tuple[str, str]:
    try:
        dados = json.loads(Fernet(chave).decrypt(texto.encode()))
    except (InvalidToken, ValueError):
        raise IntegracaoErro("Não deu para ler as chaves guardadas desta integração (a chave de segurança do "
                             "servidor mudou). Em Integrações, use \"Trocar as chaves\" e informe de novo.") from None
    return dados["app_key"], dados["app_secret"]


def _limpar(app_key: str, app_secret: str) -> tuple[str, str]:
    app_key, app_secret = (app_key or "").strip(), (app_secret or "").strip()
    if not app_key or not app_secret:
        raise IntegracaoErro("Informe a App Key e o App Secret.")
    if len(app_key) > 100 or len(app_secret) > 200:
        raise IntegracaoErro("A App Key ou o App Secret estão longos demais. Confira se colou só a chave.")
    return app_key, app_secret


# Cada operação tem três partes: preparar (valida, lê o banco), testar no ERP (só rede, sem banco: é a única que
# a API roda em outra thread) e gravar (banco). A conexão do SQLite é uma só e fica na thread do servidor.

def testar_chaves(app_key: str, app_secret: str, testar=omie.testar_conexao,
                  erro: str = "As chaves não foram salvas. {}") -> int:
    """Só a chamada ao ERP. Devolve o total de produtos ou levanta IntegracaoErro com a mensagem do ERP."""
    try:
        return testar(app_key, app_secret)
    except omie.OmieErro as e:
        raise IntegracaoErro(erro.format(e)) from None


DE_NOVO = "{} Se as chaves mudaram no ERP, use \"Trocar as chaves\"."


def preparar_cadastro(nome: str, sistema: str, app_key: str, app_secret: str, cliente: str = "") -> dict:
    sistema = (sistema or "").upper()
    demonstracao = sistema == DEMONSTRACAO
    if demonstracao:                        # sem chaves: as digitadas, se houver, são ignoradas
        sistema, app_key, app_secret = "OMIE", CHAVE_DEMO, CHAVE_DEMO
    if sistema not in SISTEMAS:
        raise IntegracaoErro("Nesta versão a integração é com o Omie.")
    cliente = (cliente or "").strip()[:80]
    padrao = "Omie de demonstração" if demonstracao else SISTEMAS[sistema]
    nome = (nome or "").strip()[:80] or f"{padrao} de {cliente[:60] or 'um cliente'}"
    app_key, app_secret = _limpar(app_key, app_secret)
    return {"nome": nome, "sistema": sistema, "app_key": app_key, "app_secret": app_secret, "cliente": cliente,
            "demonstracao": demonstracao}


def gravar_cadastro(con: sqlite3.Connection, chave: bytes, dados: dict, produtos: int,
                    escritorio_id: int | None = None) -> dict:
    iid = banco.criar_integracao(con, dados["nome"], dados["sistema"],
                                 cifrar(chave, dados["app_key"], dados["app_secret"]), dados["app_key"][-4:], produtos,
                                 dados.get("demonstracao", False), escritorio_id)
    if dados["cliente"]:
        banco.associar_integracao(con, banco.obter_empresa(con, dados["cliente"], escritorio_id=escritorio_id), iid)
    return banco.obter_integracao(con, iid)


def cadastrar(con: sqlite3.Connection, chave: bytes, nome: str, sistema: str, app_key: str, app_secret: str,
              cliente: str = "", testar=omie.testar_conexao) -> dict:
    """Testa a conexão e, se o ERP aceitar, grava a integração cifrada e associa o cliente informado (REQ-70)."""
    dados = preparar_cadastro(nome, sistema, app_key, app_secret, cliente)
    if dados["demonstracao"]:
        testar = funcoes(True)[0]
    produtos = testar_chaves(dados["app_key"], dados["app_secret"], testar)
    return gravar_cadastro(con, chave, dados, produtos)


def preparar_troca(con: sqlite3.Connection, iid: int, app_key: str, app_secret: str) -> tuple[str, str]:
    atual = banco.obter_integracao(con, iid)
    if atual is None:
        raise IntegracaoErro("Esta integração não existe mais.")
    if atual["demonstracao"]:
        raise IntegracaoErro("A integração de demonstração usa dados fictícios e não tem chaves para trocar. "
                             "Para um Omie de verdade, cadastre uma integração nova.")
    return _limpar(app_key, app_secret)


def gravar_troca(con: sqlite3.Connection, chave: bytes, iid: int, app_key: str, app_secret: str, produtos: int) -> dict:
    banco.trocar_credencial(con, iid, cifrar(chave, app_key, app_secret), app_key[-4:], produtos)
    return banco.obter_integracao(con, iid)


def trocar_chaves(con: sqlite3.Connection, chave: bytes, iid: int, app_key: str, app_secret: str,
                  testar=omie.testar_conexao) -> dict:
    app_key, app_secret = preparar_troca(con, iid, app_key, app_secret)
    produtos = testar_chaves(app_key, app_secret, testar)
    return gravar_troca(con, chave, iid, app_key, app_secret, produtos)


def chaves_guardadas(con: sqlite3.Connection, chave: bytes, iid: int) -> tuple[dict, str, str]:
    """A integração (com a marca de demonstração) e as chaves decifradas."""
    texto = banco.credencial_integracao(con, iid)
    if texto is None:
        raise IntegracaoErro("Esta integração não existe mais.")
    return (banco.obter_integracao(con, iid), *decifrar(chave, texto))


def gravar_teste(con: sqlite3.Connection, iid: int, produtos: int) -> dict:
    banco.registrar_teste_integracao(con, iid, produtos)
    return banco.obter_integracao(con, iid)


def testar_guardada(con: sqlite3.Connection, chave: bytes, iid: int, testar=omie.testar_conexao) -> dict:
    """Testa de novo com as chaves guardadas e registra o resultado."""
    integ, app_key, app_secret = chaves_guardadas(con, chave, iid)
    if integ["demonstracao"]:
        testar = funcoes(True)[0]
    return gravar_teste(con, iid, testar_chaves(app_key, app_secret, testar, DE_NOVO))


def credenciais_do_cliente(con: sqlite3.Connection, chave: bytes, apelido: str,
                          escritorio_id: int | None = None) -> tuple[dict, str, str]:
    """Integração do cliente e as chaves decifradas, para importar os produtos (REQ-73). Só usar na importação."""
    integ = banco.integracao_do_cliente(con, apelido, escritorio_id)
    if integ is None:
        raise IntegracaoErro("Este cliente não tem integração. Cadastre em Integrações ou envie um arquivo.")
    app_key, app_secret = decifrar(chave, banco.credencial_integracao(con, integ["id"]))
    return integ, app_key, app_secret
