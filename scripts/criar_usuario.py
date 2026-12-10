"""Cria um escritório (se não existir) e um usuário, pela linha de comando (REQ-85, REQ-91).

Uso no servidor, dentro do contêiner (a senha é digitada e não aparece na tela):
    docker exec -it copiloto python scripts/criar_usuario.py --escritorio "Grupo 4 (demonstração)" \
        --email pessoa@exemplo.com --nome "Nome" --papel ADMIN
Sem --senha-digitada, gera uma senha provisória (mostrada uma vez), com troca obrigatória no primeiro acesso.
Para CLIENTE, informe --empresa com o apelido do cliente no escritório.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from copiloto import acesso, banco  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--banco", default=os.environ.get("COPILOTO_DB", str(RAIZ / "dados" / "copiloto.db")))
    ap.add_argument("--escritorio", required=True)
    ap.add_argument("--email", required=True)
    ap.add_argument("--nome", required=True)
    ap.add_argument("--papel", choices=acesso.PAPEIS, required=True)
    ap.add_argument("--empresa", help="apelido do cliente (só para o papel CLIENTE)")
    ap.add_argument("--senha-digitada", action="store_true", help="digitar a senha em vez de gerar uma provisória")
    a = ap.parse_args()

    con = banco.conectar(a.banco)
    linha = con.execute("SELECT id FROM escritorio WHERE nome = ?", (a.escritorio.strip(),)).fetchone()
    eid = linha[0] if linha else acesso.criar_escritorio(con, a.escritorio)
    empresa_id = None
    if a.papel == "CLIENTE":
        if not a.empresa:
            sys.exit("Para CLIENTE, informe --empresa.")
        linha = con.execute("SELECT id FROM empresa WHERE escritorio_id = ? AND apelido = ?",
                            (eid, a.empresa.strip())).fetchone()
        if linha is None:
            sys.exit(f"O cliente {a.empresa!r} não existe no escritório {a.escritorio!r}.")
        empresa_id = linha[0]
    senha = None
    if a.senha_digitada:
        senha = getpass.getpass("Senha (mínimo 10 caracteres): ")
        if senha != getpass.getpass("Repita a senha: "):
            sys.exit("As senhas não conferem.")
    try:
        uid, provisoria = acesso.criar_usuario(con, eid, a.email, a.nome, a.papel, senha=senha, empresa_id=empresa_id,
                                               trocar_senha=senha is None)
    except (acesso.AcessoErro, sqlite3.Error) as e:
        sys.exit(str(e))
    print(f"Usuário {uid} criado no escritório {a.escritorio!r} ({a.papel}).")
    if provisoria:
        print(f"Senha provisória (aparece só agora; troca obrigatória no primeiro acesso): {provisoria}")


if __name__ == "__main__":
    main()
