"""Quem entra no Copiloto: escritórios, usuários, sessões e tokens pessoais (REQ-85 a REQ-93).

- Senha só como hash scrypt com sal próprio (hashlib, biblioteca padrão). Conferência em tempo constante.
- Sessão do navegador e token pessoal (para o conector MCP): o valor vai uma vez para o usuário; no banco fica só o
  SHA-256 dele, então um vazamento do banco não abre sessão nenhuma.
- Papéis: ADMIN e CONTADOR trabalham no escritório; CLIENTE é o empresário e só vê a própria empresa.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass

from copiloto.banco import escritorio_da_empresa, para_brasilia

PAPEIS = ("ADMIN", "CONTADOR", "CLIENTE")
SESSAO_HORAS = 12
SENHA_MINIMA = 10
SENHA_MAXIMA = 200                            # o login lê até 200 caracteres
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}       # ~16 MB de memória e ~50 ms por conferência
TENTATIVAS = 5                                # REQ-87
JANELA_S = 15 * 60
PREFIXO_TOKEN = "cop_"


class AcessoErro(Exception):
    """Pedido recusado, com a mensagem pronta para a pessoa."""


@dataclass(frozen=True)
class Usuario:
    id: int
    escritorio_id: int
    escritorio: str
    email: str
    nome: str
    papel: str
    empresa_id: int | None
    empresa: str | None
    trocar_senha: bool

    @property
    def cliente(self) -> bool:
        return self.papel == "CLIENTE"

    def json(self) -> dict:
        return {"id": self.id, "email": self.email, "nome": self.nome, "papel": self.papel,
                "escritorio": self.escritorio, "empresa_id": self.empresa_id, "empresa": self.empresa,
                "trocar_senha": self.trocar_senha}


# ---------------------------------------------------------------- senha

def hash_senha(senha: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(senha.encode(), salt=sal, dklen=32, **SCRYPT)
    return "scrypt${n}${r}${p}${sal}${h}".format(**SCRYPT, sal=base64.b64encode(sal).decode(),
                                                 h=base64.b64encode(h).decode())


def senha_confere(senha: str, guardado: str) -> bool:
    try:
        nome, n, r, p, sal, h = guardado.split("$")
        if nome != "scrypt":
            return False
        calculado = hashlib.scrypt(senha.encode(), salt=base64.b64decode(sal), n=int(n), r=int(r), p=int(p),
                                   dklen=32)
        return hmac.compare_digest(calculado, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


_HASH_FALSO = hash_senha(secrets.token_urlsafe(16))    # e-mail inexistente gasta o mesmo tempo (REQ-87)


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _email(email: str) -> str:
    return (email or "").strip().lower()


# ---------------------------------------------------------------- escritório e usuários

def criar_escritorio(con: sqlite3.Connection, nome: str) -> int:
    nome = (nome or "").strip()[:120]
    if not nome:
        raise AcessoErro("Informe o nome do escritório.")
    with con:
        try:
            return con.execute("INSERT INTO escritorio (nome) VALUES (?)", (nome,)).lastrowid
        except sqlite3.IntegrityError:
            raise AcessoErro("Já existe um escritório com esse nome.") from None


def pode_cadastrar(papel_de_quem_cadastra: str, papel_novo: str) -> bool:
    """REQ-91: o ADMIN cadastra qualquer papel; o CONTADOR só libera o acesso de clientes."""
    if papel_de_quem_cadastra == "ADMIN":
        return papel_novo in PAPEIS
    return papel_de_quem_cadastra == "CONTADOR" and papel_novo == "CLIENTE"


def criar_usuario(con: sqlite3.Connection, escritorio_id: int, email: str, nome: str, papel: str,
                  senha: str | None = None, empresa_id: int | None = None,
                  trocar_senha: bool = True) -> tuple[int, str | None]:
    """Cria o usuário. Sem senha, gera uma provisória e a devolve (mostrar uma vez só). Devolve (id, provisória)."""
    email, nome = _email(email), (nome or "").strip()[:120]
    if papel not in PAPEIS:
        raise AcessoErro("Papel inválido: use ADMIN, CONTADOR ou CLIENTE.")
    if "@" not in email or len(email) > 200:
        raise AcessoErro("Informe um e-mail válido.")
    if not nome:
        raise AcessoErro("Informe o nome.")
    if papel == "CLIENTE":
        if empresa_id is None or escritorio_da_empresa(con, empresa_id) != escritorio_id:
            raise AcessoErro("O acesso de cliente precisa de uma empresa deste escritório.")
    else:
        empresa_id = None
    provisoria = None
    if senha is None:
        provisoria = senha = secrets.token_urlsafe(12)
    elif not SENHA_MINIMA <= len(senha) <= SENHA_MAXIMA:
        raise AcessoErro(f"A senha precisa ter pelo menos {SENHA_MINIMA} caracteres e no máximo {SENHA_MAXIMA}.")
    with con:
        try:
            uid = con.execute("INSERT INTO usuario (escritorio_id, email, nome, papel, empresa_id, senha_hash, "
                              "trocar_senha) VALUES (?,?,?,?,?,?,?)",
                              (escritorio_id, email, nome, papel, empresa_id, hash_senha(senha),
                               int(trocar_senha))).lastrowid
        except sqlite3.IntegrityError:
            raise AcessoErro("Este e-mail já tem acesso ao Copiloto.") from None
    return uid, provisoria


_COLUNAS = ("u.id, u.escritorio_id, s.nome, u.email, u.nome, u.papel, u.empresa_id, e.apelido, u.trocar_senha "
            "FROM usuario u JOIN escritorio s ON s.id = u.escritorio_id LEFT JOIN empresa e ON e.id = u.empresa_id")


def _usuario(linha) -> Usuario | None:
    if linha is None:
        return None
    uid, eid, escritorio, email, nome, papel, empresa_id, empresa, trocar = linha
    return Usuario(uid, eid, escritorio, email, nome, papel, empresa_id, empresa, bool(trocar))


def usuario_por_id(con: sqlite3.Connection, uid: int) -> Usuario | None:
    return _usuario(con.execute(f"SELECT {_COLUNAS} WHERE u.id = ? AND u.ativo = 1", (uid,)).fetchone())


def autenticar(con: sqlite3.Connection, email: str, senha: str) -> Usuario | None:
    """Usuário ativo com essa senha, ou None. Mesmo caminho e tempo para e-mail errado e senha errada (REQ-87)."""
    linha = con.execute("SELECT id, senha_hash FROM usuario WHERE email = ? AND ativo = 1", (_email(email),)).fetchone()
    confere = senha_confere(senha or "", linha[1] if linha else _HASH_FALSO)
    return usuario_por_id(con, linha[0]) if linha and confere else None


def trocar_senha(con: sqlite3.Connection, uid: int, atual: str, nova: str, manter_sessao: str | None = None) -> None:
    """REQ-92. Encerra as outras sessões do usuário (fica só a de quem trocou, se informada) e revoga os tokens
    pessoais (REQ-93): quem roubou uma sessão e gerou um token perde o acesso junto."""
    linha = con.execute("SELECT senha_hash FROM usuario WHERE id = ? AND ativo = 1", (uid,)).fetchone()
    if linha is None or not senha_confere(atual or "", linha[0]):
        raise AcessoErro("A senha atual não confere.")
    if not SENHA_MINIMA <= len(nova or "") <= SENHA_MAXIMA:
        raise AcessoErro(f"A senha nova precisa ter pelo menos {SENHA_MINIMA} caracteres e no máximo {SENHA_MAXIMA}.")
    if nova == atual:
        raise AcessoErro("A senha nova é igual à atual.")
    with con:
        con.execute("UPDATE usuario SET senha_hash = ?, trocar_senha = 0 WHERE id = ?", (hash_senha(nova), uid))
        con.execute("DELETE FROM sessao WHERE usuario_id = ? AND token_hash != ?",
                    (uid, _sha(manter_sessao) if manter_sessao else ""))
        con.execute("UPDATE token_api SET revogado_em = datetime('now') WHERE usuario_id = ? AND revogado_em IS NULL",
                    (uid,))


def listar_usuarios(con: sqlite3.Connection, escritorio_id: int, so_clientes: bool = False) -> list[dict]:
    linhas = con.execute(
        "SELECT u.id, u.email, u.nome, u.papel, u.empresa_id, e.apelido, u.ativo, u.trocar_senha, u.criado_em "
        "FROM usuario u LEFT JOIN empresa e ON e.id = u.empresa_id WHERE u.escritorio_id = ? "
        "AND (? = 0 OR u.papel = 'CLIENTE') ORDER BY u.ativo DESC, u.papel, u.nome COLLATE NOCASE",
        (escritorio_id, int(so_clientes))).fetchall()
    return [{"id": i, "email": em, "nome": n, "papel": p, "empresa_id": eid, "empresa": ap, "ativo": bool(at),
             "primeiro_acesso_pendente": bool(tr), "criado_em": para_brasilia(c)}
            for i, em, n, p, eid, ap, at, tr, c in linhas]


def desativar_usuario(con: sqlite3.Connection, escritorio_id: int, uid: int) -> bool:
    """Desativa e derruba as sessões e os tokens. Só dentro do mesmo escritório."""
    with con:
        ok = con.execute("UPDATE usuario SET ativo = 0 WHERE id = ? AND escritorio_id = ?",
                         (uid, escritorio_id)).rowcount > 0
        if ok:
            con.execute("DELETE FROM sessao WHERE usuario_id = ?", (uid,))
            con.execute("UPDATE token_api SET revogado_em = datetime('now') WHERE usuario_id = ? AND revogado_em IS NULL",
                        (uid,))
    return ok


def papel_do_usuario(con: sqlite3.Connection, escritorio_id: int, uid: int) -> str | None:
    linha = con.execute("SELECT papel FROM usuario WHERE id = ? AND escritorio_id = ?", (uid, escritorio_id)).fetchone()
    return linha[0] if linha else None


# ---------------------------------------------------------------- sessão (REQ-86)

def criar_sessao(con: sqlite3.Connection, uid: int) -> str:
    token = secrets.token_urlsafe(32)
    with con:
        con.execute("DELETE FROM sessao WHERE expira_em < datetime('now')")
        con.execute("INSERT INTO sessao (token_hash, usuario_id, expira_em) VALUES (?, ?, datetime('now', ?))",
                    (_sha(token), uid, f"+{SESSAO_HORAS} hours"))
    return token


def usuario_da_sessao(con: sqlite3.Connection, token: str | None) -> Usuario | None:
    if not token:
        return None
    linha = con.execute("SELECT usuario_id FROM sessao WHERE token_hash = ? AND expira_em > datetime('now')",
                        (_sha(token),)).fetchone()
    return usuario_por_id(con, linha[0]) if linha else None


def encerrar_sessao(con: sqlite3.Connection, token: str | None) -> None:
    if token:
        with con:
            con.execute("DELETE FROM sessao WHERE token_hash = ?", (_sha(token),))


# ---------------------------------------------------------------- token pessoal (REQ-93)

def criar_token_api(con: sqlite3.Connection, uid: int, nome: str) -> tuple[int, str]:
    nome = (nome or "").strip()[:80] or "Conector MCP"
    token = PREFIXO_TOKEN + secrets.token_urlsafe(32)
    with con:
        tid = con.execute("INSERT INTO token_api (usuario_id, nome, prefixo, token_hash) VALUES (?,?,?,?)",
                          (uid, nome, token[:10], _sha(token))).lastrowid
    return tid, token


def usuario_do_token(con: sqlite3.Connection, token: str | None) -> Usuario | None:
    if not token or not token.startswith(PREFIXO_TOKEN):
        return None
    linha = con.execute("SELECT id, usuario_id FROM token_api WHERE token_hash = ? AND revogado_em IS NULL",
                        (_sha(token),)).fetchone()
    if linha is None:
        return None
    usuario = usuario_por_id(con, linha[1])
    if usuario:
        with con:
            con.execute("UPDATE token_api SET ultimo_uso_em = datetime('now') WHERE id = ?", (linha[0],))
    return usuario


def listar_tokens(con: sqlite3.Connection, uid: int) -> list[dict]:
    linhas = con.execute("SELECT id, nome, prefixo, criado_em, ultimo_uso_em FROM token_api "
                         "WHERE usuario_id = ? AND revogado_em IS NULL ORDER BY id DESC", (uid,)).fetchall()
    return [{"id": i, "nome": n, "prefixo": p, "criado_em": para_brasilia(c), "ultimo_uso": para_brasilia(u)}
            for i, n, p, c, u in linhas]


def revogar_token(con: sqlite3.Connection, uid: int, tid: int) -> bool:
    with con:
        return con.execute("UPDATE token_api SET revogado_em = datetime('now') WHERE id = ? AND usuario_id = ? "
                           "AND revogado_em IS NULL", (tid, uid)).rowcount > 0


# ---------------------------------------------------------------- limite de tentativas (REQ-87)

class Limitador:
    """Erros de login por e-mail e por IP, em memória (um processo só). 5 erros em 15 min bloqueiam por 15 min."""

    def __init__(self, relogio=time.monotonic):
        self._relogio = relogio
        self._erros: dict[str, list[float]] = {}
        self._trava = threading.Lock()

    def _recentes(self, chave: str) -> list[float]:
        limite = self._relogio() - JANELA_S
        recentes = [t for t in self._erros.get(chave, []) if t > limite]
        if recentes:
            self._erros[chave] = recentes
        else:
            self._erros.pop(chave, None)
        return recentes

    def bloqueado(self, *chaves: str) -> bool:
        with self._trava:
            return any(len(self._recentes(c)) >= TENTATIVAS for c in chaves)

    def falhou(self, *chaves: str) -> None:
        with self._trava:
            agora = self._relogio()
            for c in chaves:
                self._erros.setdefault(c, []).append(agora)
