"""Conector MCP do Copiloto (REQ-98, REQ-99): o contador e o cliente usam o Copiloto por um assistente de IA.

Transporte Streamable HTTP em /mcp, sem estado (cada pedido é independente) e com resposta JSON. A autenticação é o
token pessoal gerado em "Minha conta" (REQ-93), no cabeçalho `Authorization: Bearer cop_...`. Cada ferramenta age
como o dono do token: mesmo escritório, mesmo papel e, para o cliente, só a própria empresa. As decisões passam
pelas mesmas funções da tela (copiloto/lote.py), então valem as mesmas regras e ficam gravadas no mesmo banco.

Configurar no Claude Code:
    claude mcp add --transport http copiloto https://caioroberto.com.br/copiloto/mcp \
        --header "Authorization: Bearer cop_..."
"""

from __future__ import annotations

import contextvars

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from copiloto import acesso, banco
from copiloto import conferencia_historico
from copiloto import relatorio as calculo_relatorio
from copiloto import lote as lt
from copiloto.enquadramento import NOMES, formatar_ncm
from copiloto.tabela_oficial import opcoes_cclasstrib

_USUARIO: contextvars.ContextVar[acesso.Usuario | None] = contextvars.ContextVar("usuario_mcp", default=None)

servidor = MCPServer(
    name="Copiloto da Reforma Tributária",
    instructions=(
        "Ferramentas do Copiloto da Reforma Tributária (IBS e CBS, LC 214/2025). O Copiloto enquadra os produtos "
        "do cadastro de cada cliente do escritório: a IA sugere, a tabela oficial da Receita confere e o contador "
        "decide. Use 'meu_acesso' para saber quem você é. O contador vê os clientes, a fila de revisão e decide "
        "produtos; o cliente só consulta a própria empresa. Nunca invente código cClassTrib: use 'opcoes_de_codigo'. "
        "Para saber como saíram as notas emitidas de um mês, use 'conferencia_mensal'."),
)


def _api():
    from web import api            # import tardio: web.api importa este módulo para montar a rota
    return api


def _eu() -> acesso.Usuario:
    u = _USUARIO.get()
    if u is None:
        raise ToolError("Sem acesso: use um token pessoal válido.")
    return u


def _so_escritorio(u: acesso.Usuario) -> None:
    if u.cliente:
        raise ToolError("Seu acesso é de consulta: só o escritório pode fazer isto.")


CLIENTE_NAO_ENCONTRADO = "Cliente não encontrado neste escritório. Use 'listar_clientes'."
SO_A_SUA_EMPRESA = "Você só consulta a sua empresa. Chame de novo sem informar o cliente."


def _empresa_pedida(cliente: str) -> tuple[int, str]:
    """(id, apelido) da empresa que o dono do token pode consultar (INV-1, REQ-99).

    CLIENTE: sempre a própria empresa; o apelido informado só vale se for o dela, sem diferença de acento, de
    maiúsculas e de espaços nas pontas. Qualquer outro recebe a mesma frase, exista ou não a empresa, e sem indicar
    'listar_clientes'. Escritório: o apelido exato (após tirar os espaços das pontas), só no escritório do token;
    cliente de outro escritório recebe o mesmo texto de um apelido inexistente.
    """
    u = _eu()
    pedido = (cliente or "").strip()
    if u.cliente:
        if pedido and banco._normalizar(pedido) != banco._normalizar((u.empresa or "").strip()):
            raise ToolError(SO_A_SUA_EMPRESA)
        return u.empresa_id, u.empresa or ""
    linha = _api().con_banco().execute("SELECT id, apelido FROM empresa WHERE escritorio_id = ? AND apelido = ?",
                                       (u.escritorio_id, pedido)).fetchone()
    if not linha:
        raise ToolError(CLIENTE_NAO_ENCONTRADO)
    return linha[0], linha[1]


def _lote(analise: str) -> tuple[str, dict]:
    """A análise, se for do escritório (e da empresa, se for cliente). Cliente sem análise informada: a última dele."""
    api, u = _api(), _eu()
    lid = (analise or "").strip()
    if not lid and u.cliente:
        ultimas = api.no_banco(lambda con: banco.listar_analises(con, u.empresa_id, 1, escritorio_id=u.escritorio_id))
        lid = ultimas[0]["chave"] if ultimas else ""
    lote = api.obter_lote(lid) if lid else None
    if lote is None or lote.get("escritorio_id") != u.escritorio_id or (u.cliente and lote.get("empresa_id") != u.empresa_id):
        raise ToolError("Análise não encontrada.")
    return lid, lote


def _item(lote: dict, produto: int) -> lt.ItemLote:
    item = next((i for i in lote["itens"] if i.id == produto), None)
    if item is None:
        raise ToolError("Produto não encontrado nesta análise.")
    return item


def _pendentes(lote: dict) -> int:
    return lt.resumo(lote["itens"])["pendentes"]


@servidor.tool()
async def meu_acesso() -> dict:
    """Quem é o dono do token: nome, papel (ADMIN, CONTADOR ou CLIENTE), escritório e, se for cliente, a empresa."""
    return _eu().json()


@servidor.tool()
async def listar_clientes(busca: str = "") -> dict:
    """Clientes do escritório com a situação da última análise (pendentes, conferência, pronta). Só para o escritório.
    busca: parte do apelido do cliente, sem diferença de acento ou maiúscula."""
    u = _eu()
    _so_escritorio(u)
    painel = _api().no_banco(lambda con: banco.painel_clientes(con, busca[:80], por_pagina=200,
                                                               escritorio_id=u.escritorio_id)) or {"clientes": []}
    return {"clientes": [{"id": c["id"], "apelido": c["apelido"], "situacao": c["situacao"],
                          "pendentes": c["pendentes"], "ultima_analise": c["ultima"], "analise": c["chave_ultima"]}
                         for c in painel["clientes"]]}


@servidor.tool()
async def resumo_cliente(cliente: str = "") -> dict:
    """Situação do cliente: análises, a última (data, produtos, aprovados pela regra, decididos e pendentes).
    cliente: apelido do cliente (o escritório informa; para o cliente, é sempre a própria empresa)."""
    api, u = _api(), _eu()
    if u.cliente:
        empresa_id, apelido = u.empresa_id, u.empresa
    else:
        linha = api.no_banco(lambda con: con.execute(
            "SELECT id, apelido FROM empresa WHERE escritorio_id = ? AND apelido = ?",
            (u.escritorio_id, cliente.strip())).fetchone())
        if not linha:
            raise ToolError("Cliente não encontrado neste escritório. Use 'listar_clientes'.")
        empresa_id, apelido = linha
    analises = api.no_banco(lambda con: banco.listar_analises(con, empresa_id, escritorio_id=u.escritorio_id)) or []
    ultima = analises[0] if analises else None
    return {"cliente": apelido, "analises": len(analises), "ultima": ultima,
            "pendentes": ultima["pendentes"] if ultima else 0,
            "situacao": ultima["situacao"] if ultima else "SEM_ANALISE"}


@servidor.tool()
async def fila_de_revisao(analise: str) -> dict:
    """Produtos da análise que ainda esperam a decisão do contador, com o motivo e a sugestão da IA. Só para o escritório.
    analise: a chave da análise (vem de 'listar_clientes' ou 'resumo_cliente')."""
    _so_escritorio(_eu())
    lid, lote = _lote(analise)
    produtos = [{"id": i.id, "codigo": i.codigo, "descricao": i.descricao,
                 "ncm": formatar_ncm(i.ncm) if i.ncm else i.ncm_informado, "motivo": i.motivo,
                 "sugestao_da_ia": lt.sugestao_em_palavras(i), "duvida_marcada": i.duvida}
                for i in lote["itens"] if not i.decisao]
    return {"analise": lid, "cliente": lote.get("empresa") or "", "pendentes": len(produtos), "produtos": produtos}


@servidor.tool()
async def opcoes_de_codigo(analise: str, produto: int, decisao: str) -> dict:
    """Códigos cClassTrib oficiais para a decisão escolhida, na ordem de sugestão (os previstos para o NCM primeiro).
    decisao: ALIQUOTA_ZERO, REDUCAO_60, PADRAO ou REGIME_ESPECIFICO."""
    _so_escritorio(_eu())
    _, lote = _lote(analise)
    item = _item(lote, produto)
    decisao = decisao.strip().upper()
    if decisao not in lt.DECISOES:
        raise ToolError("Decisão inválida: use ALIQUOTA_ZERO, REDUCAO_60, PADRAO ou REGIME_ESPECIFICO.")
    if decisao == "PADRAO":
        return {"decisao": decisao, "codigos": [{"cclasstrib": "000001", "descricao": "Tributação integral",
                                                 "prevista": True}]}
    codigos = opcoes_cclasstrib(decisao, item.descricao, item.candidatos, item.ncm)[:15]
    return {"decisao": decisao, "nome": NOMES[decisao], "codigos": codigos}


@servidor.tool()
async def decidir_produto(analise: str, produto: int, decisao: str, cclasstrib: str = "", motivo: str = "") -> dict:
    """Grava a decisão do contador para um produto, pelas mesmas regras da tela: o código precisa existir na tabela
    oficial e ser da opção escolhida; se a tabela não ligar o código ao NCM, informe o motivo. Só para o escritório."""
    _so_escritorio(_eu())
    lid, lote = _lote(analise)
    item = _item(lote, produto)
    erro = lt.aplicar_decisao(item, decisao.strip().upper(), cclasstrib.strip(), motivo.strip() or None)
    _api().no_banco(banco.registrar_decisao, lid, item)     # como na tela: o banco fica igual ao que se vê
    if erro:
        raise ToolError(erro)
    return {"produto": item.id, "descricao": item.descricao, "decisao": item.decisao, "cclasstrib": item.cclasstrib,
            "pendentes": _pendentes(lote)}


@servidor.tool()
async def relatorio(analise: str = "") -> dict:
    """Economia estimada com o enquadramento certo, em 2027 e 2033 (sobre as vendas, antes dos créditos das compras).
    Só sai com a análise pronta. analise: a chave; o cliente pode deixar vazio para usar a última."""
    _, lote = _lote(analise)
    try:
        r = calculo_relatorio.montar(lote["itens"], lote.get("conferidos", False))
    except calculo_relatorio.NaoPronto as e:
        raise ToolError(f"O relatório sai quando a análise estiver pronta. {e}") from None
    return _api()._jsonavel({"cliente": lote.get("empresa") or "", "cenario": r["cenario"]["nome"],
                             "total": r["total"], "grupos": [{k: g[k] for k in ("nome", "quantidade", "economia",
                                                                                 "economia_2033")} for g in r["grupos"]]})


@servidor.tool()
async def conferencia_mensal(cliente: str = "", competencia: str = "") -> dict:
    """Como saíram as notas emitidas (NF-e e NFC-e) de um mês, conferidas contra o enquadramento aprovado: número de
    notas e de itens, contagem de cada situação, cada item fora do OK (nota, produto, situação em palavras e o que
    fazer), os produtos novos (código, descrição e NCM), os arquivos não lidos e as competências gravadas. Só lê:
    enviar as notas é na tela ou no portal.
    cliente: apelido do cliente (o escritório informa; para o cliente, é sempre a própria empresa).
    competencia: AAAA-MM, como 2026-11; vazia abre a mais recente."""
    empresa_id, apelido = _empresa_pedida(cliente)
    try:
        consulta = conferencia_historico.consulta_do_assistente(_api().con_banco(), empresa_id, competencia,
                                                                cliente=_eu().cliente)
    except conferencia_historico.CompetenciaInvalida as e:
        raise ToolError(str(e)) from None
    return {"cliente": apelido, **consulta}


# As ferramentas são async: rodam no mesmo loop das rotas da API, sem disputar o banco e o cache LOTES em outra
# thread (o SDK roda as funções comuns numa thread separada).


class ConectorMCP:
    """Aplicação ASGI de /mcp: confere o token pessoal e deixa o dono disponível para as ferramentas."""

    def __init__(self) -> None:
        self.montar()

    def montar(self) -> None:
        """Cria o app HTTP do MCP (e um gerenciador de sessões novo, que só roda uma vez por instância)."""
        self.app = servidor.streamable_http_app(
            streamable_http_path="/mcp", json_response=True, stateless_http=True, host="0.0.0.0",
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    async def __call__(self, scope, receive, send) -> None:
        cabecalhos = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        auth = cabecalhos.get("authorization", "")
        u = None
        if auth[:7].lower() == "bearer ":
            u = _api().no_banco(acesso.usuario_do_token, auth[7:].strip())
        if u is None or u.trocar_senha:
            resposta = JSONResponse({"erro": "Token ausente, inválido ou revogado. Gere um em Minha conta."},
                                    status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await resposta(scope, receive, send)
            return
        marca = _USUARIO.set(u)
        try:
            await self.app(scope, receive, send)
        finally:
            _USUARIO.reset(marca)


conector = ConectorMCP()
