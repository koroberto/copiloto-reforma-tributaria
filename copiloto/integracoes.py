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

from copiloto import banco, omie

SISTEMAS = {"OMIE": "Omie"}                 # sistemas com importação de produtos (Bling e Tiny: próximas versões)
VARIAVEL = "COPILOTO_CHAVE_INTEGRACOES"
ARQUIVO_CHAVE = "chave-integracoes.key"


class IntegracaoErro(Exception):
    """Erro com mensagem pronta para o contador."""


def carregar_chave(pasta: str | Path) -> bytes:
    """Chave da cifra: da variável de ambiente ou do arquivo na pasta do banco (criado na primeira vez)."""
    if os.environ.get(VARIAVEL):
        return os.environ[VARIAVEL].strip().encode()
    arquivo = Path(pasta) / ARQUIVO_CHAVE
    if arquivo.exists():
        return arquivo.read_bytes().strip()
    Path(pasta).mkdir(parents=True, exist_ok=True)
    chave = Fernet.generate_key()
    fd = os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(chave)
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


def _testar(sistema: str, app_key: str, app_secret: str, testar) -> int:
    try:
        return testar(app_key, app_secret)
    except omie.OmieErro as e:
        raise IntegracaoErro(f"As chaves não foram salvas. {e}") from None


def cadastrar(con: sqlite3.Connection, chave: bytes, nome: str, sistema: str, app_key: str, app_secret: str,
              cliente: str = "", testar=omie.testar_conexao) -> dict:
    """Testa a conexão e, se o ERP aceitar, grava a integração cifrada e associa o cliente informado (REQ-70)."""
    sistema = (sistema or "").upper()
    if sistema not in SISTEMAS:
        raise IntegracaoErro("Nesta versão a integração é com o Omie.")
    nome = (nome or "").strip()[:80] or f"{SISTEMAS[sistema]} de {cliente.strip()[:60] or 'um cliente'}"
    app_key, app_secret = _limpar(app_key, app_secret)
    produtos = _testar(sistema, app_key, app_secret, testar)
    iid = banco.criar_integracao(con, nome, sistema, cifrar(chave, app_key, app_secret), app_key[-4:], produtos)
    if cliente.strip():
        banco.associar_integracao(con, banco.obter_empresa(con, cliente[:80]), iid)
    return banco.obter_integracao(con, iid)


def trocar_chaves(con: sqlite3.Connection, chave: bytes, iid: int, app_key: str, app_secret: str,
                  testar=omie.testar_conexao) -> dict:
    atual = banco.obter_integracao(con, iid)
    if atual is None:
        raise IntegracaoErro("Esta integração não existe mais.")
    app_key, app_secret = _limpar(app_key, app_secret)
    produtos = _testar(atual["sistema"], app_key, app_secret, testar)
    banco.trocar_credencial(con, iid, cifrar(chave, app_key, app_secret), app_key[-4:], produtos)
    return banco.obter_integracao(con, iid)


def testar_guardada(con: sqlite3.Connection, chave: bytes, iid: int, testar=omie.testar_conexao) -> dict:
    """Testa de novo com as chaves guardadas e registra o resultado."""
    texto = banco.credencial_integracao(con, iid)
    if texto is None:
        raise IntegracaoErro("Esta integração não existe mais.")
    app_key, app_secret = decifrar(chave, texto)
    try:
        produtos = testar(app_key, app_secret)
    except omie.OmieErro as e:
        raise IntegracaoErro(f"{e} Se as chaves mudaram no ERP, use \"Trocar as chaves\".") from None
    banco.registrar_teste_integracao(con, iid, produtos)
    return banco.obter_integracao(con, iid)


def credenciais_do_cliente(con: sqlite3.Connection, chave: bytes, apelido: str) -> tuple[dict, str, str]:
    """Integração do cliente e as chaves decifradas, para importar os produtos (REQ-73). Só usar na importação."""
    integ = banco.integracao_do_cliente(con, apelido)
    if integ is None:
        raise IntegracaoErro("Este cliente não tem integração. Cadastre em Integrações ou envie um arquivo.")
    app_key, app_secret = decifrar(chave, banco.credencial_integracao(con, integ["id"]))
    return integ, app_key, app_secret
