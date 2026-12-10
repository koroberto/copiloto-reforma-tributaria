"""Front web do Copiloto (versão para o usuário final): API em Starlette sobre o mesmo copiloto/.

O app.py (Streamlit) continua sendo a versão de laboratório, com os três modos de IA à mostra.
Aqui o contador vê só o percurso: enviar o cadastro → revisar o que a tabela e a IA não confirmaram
→ baixar a planilha. A IA é o Jev quando há TYPESAFE_API_KEY (com o Gemini de reserva), senão o Gemini quando há
GEMINI_API_KEY; o cadastro de exemplo usa a resposta real do Gemini gravada (modo Simulada), para a
demonstração não depender da internet.

Rodar:  .venv/bin/uvicorn web.api:app --port 8000   (a página fica em http://localhost:8000/)
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from copiloto import banco, credito, erp, integracoes, omie, relatorio
from copiloto import lote as lt
from copiloto.tabela_oficial import opcoes_cclasstrib
from web import relatorio_html
from copiloto.enquadramento import ROTULOS, IAIndisponivel, chamar_gemini, formatar_ncm

PASTA = Path(__file__).resolve().parent
MAX_ITENS = int(os.environ.get("COPILOTO_MAX_ITENS", "300"))   # teto por envio (custo do Gemini)
MAX_BYTES = 5 * 1024 * 1024
MAX_BYTES_SPED = 60 * 1024 * 1024                              # a EFD inteira vem junto do 0200
MAX_LOTES = 200                                                # lotes guardados em memória
LOTES: dict[str, dict] = {}                                    # cache em memória; o banco guarda tudo
BANCO = Path(os.environ.get("COPILOTO_DB", PASTA.parent / "dados" / "copiloto.db"))
log = logging.getLogger("copiloto")
_con = None


def con_banco():
    """Conexão única com o banco (aberta na primeira vez). Se o banco falhar, o app segue só em memória."""
    global _con
    if _con is None:
        _con = banco.conectar(BANCO)
    return _con


def no_banco(acao, *args):
    try:
        return acao(con_banco(), *args)
    except Exception:  # noqa: BLE001 - falha do banco não pode derrubar o fluxo do contador
        log.exception("Falha ao usar o banco (%s); seguindo em memória", getattr(acao, "__name__", acao))
        return None


def obter_lote(lid: str) -> dict | None:
    """Envio da memória; se não estiver (ex.: depois de reiniciar), reabre do banco."""
    if lid not in LOTES:
        gravado = no_banco(banco.carregar_cadastro, lid)
        if not gravado:
            return None
        conferidos = gravado.pop("automaticos_conferidos", False)
        LOTES[lid] = {**gravado, "falhas": [], "conferidos": conferidos, "criado": time.time()}
    return LOTES[lid]


# Modelos em ordem de preferência. Em 30/11/2026 o gemini-2.5-flash (padrão do núcleo) já não era liberado
# para chaves novas; o flash-lite respondeu igual ao 3.5-flash no teste, em 1 s contra 33 s.
MODELOS = [m.strip() for m in os.environ.get("GEMINI_MODELS", "gemini-flash-lite-latest,gemini-3.5-flash").split(",")
           if m.strip()]


def chamar_com_reserva(prompt: str) -> str:
    """Tenta cada modelo da lista; o seguinte entra quando o anterior está fora, sobrecarregado ou sem cota."""
    ultimo: Exception | None = None
    for modelo in MODELOS:
        try:
            return chamar_gemini(prompt, modelo=modelo, timeout=90)
        except IAIndisponivel as erro:
            ultimo = erro
    raise ultimo or IAIndisponivel("Nenhum modelo configurado.")


def modo_ia() -> str:
    """REQ-83: com a chave do Jev, ele é a IA principal (o Gemini fica de reserva); sem chave nenhuma, demonstração."""
    if os.environ.get("TYPESAFE_API_KEY"):
        return "jev"
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    return "simulada"


MODO_LOTE = {"jev": "JEV", "gemini": "INTEGRADA", "simulada": "SIMULADA"}      # modo de lt.classificar_lote
IA_DA_ANALISE = {"JEV": "jev", "INTEGRADA": "gemini", "SIMULADA": "gravada"}  # o que fica gravado na análise


# ---------------------------------------------------------------- conversão para JSON

def item_json(i: lt.ItemLote) -> dict:
    desc_cc, anexo = lt.descricao_cclasstrib(i) if i.cclasstrib else ("", "")
    s, c = i.sugestao, i.conferencia
    return {
        "id": i.id, "codigo": i.codigo, "descricao": i.descricao,
        "ncm": formatar_ncm(i.ncm) if i.ncm else i.ncm_informado,
        "erros": i.erros, "observacao": i.observacao,
        "sugestao": None if s is None else {
            "enquadramento": s.enquadramento, "confianca": s.confianca,
            "justificativa": s.justificativa, "alertas": s.alertas, "origem": s.origem},
        "conferencia": None if c is None else {"situacao": c.situacao, "mensagem": c.mensagem},
        "status": i.status, "motivo": i.motivo,
        "decisao": i.decisao, "cclasstrib": i.cclasstrib, "cclasstrib_descricao": desc_cc, "anexo": anexo,
        "decidido_por": i.decidido_por,
        "sugestao_ia": i.sugestao_ia, "sugestao_em_palavras": lt.sugestao_em_palavras(i), "duvida": i.duvida,
        "candidatos": [{"cclasstrib": t.cclasstrib, "descricao": t.descricao, "anexo": t.anexo,
                        "categoria": t.categoria, "depende_da_operacao": t.depende_da_operacao}
                       for t in (i.candidatos if i.ncm else [])],
    }


def lote_json(lid: str) -> dict:
    lote = LOTES[lid]
    itens = lote["itens"]
    r = lt.resumo(itens)
    pronto, bloqueio = lt.pronto_para_exportar(itens, lote.get("conferidos", False))
    return {"id": lid, "nome": lote["nome"], "ia": lote["ia"], "avisos": lote["avisos"], "falhas": lote["falhas"],
            "automaticos_conferidos": lote.get("conferidos", False), "pronto": pronto, "bloqueio": bloqueio,
            "resumo": {"itens": r["itens"], "automaticos": r["automáticos"], "revisados": r["revisados"],
                       "pendentes": r["pendentes"], "duvidas": r["dúvidas"]},
            "tem_receita": any(i.receita is not None for i in itens), "empresa": lote.get("empresa") or "",
            "envios_erp": (no_banco(banco.envios_erp, lid) or []) if pronto else [],
            "itens": [item_json(i) for i in itens]}


def erro(msg: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"erro": msg}, status_code=status)


def guardar(itens, nome: str, ia: str, avisos: list[str], falhas: list[str], empresa: str = "",
            origem: str = "PLANILHA") -> str:
    if len(LOTES) >= MAX_LOTES:   # descarta o mais antigo
        LOTES.pop(min(LOTES, key=lambda k: LOTES[k]["criado"]))
    lid = uuid.uuid4().hex
    LOTES[lid] = {"itens": itens, "nome": nome, "ia": ia, "avisos": avisos, "falhas": falhas, "conferidos": False,
                  "criado": time.time(), "empresa": empresa}
    no_banco(lambda con: banco.salvar_cadastro(con, banco.obter_empresa(con, empresa), lid, origem, nome, ia,
                                               avisos + [f"Arquivo ignorado: {f}" for f in falhas], itens))
    return lid


# ---------------------------------------------------------------- rotas

async def info(_: Request) -> JSONResponse:
    return JSONResponse({"ia": modo_ia(), "max_itens": MAX_ITENS,
                         "rotulos": ROTULOS, "decisoes": list(lt.DECISOES)})


# ---------------------------------------------------------------- integrações com o ERP (REQ-70 a REQ-75)
_chave_cifra: bytes | None = None


def chave_cifra() -> bytes:
    global _chave_cifra
    if _chave_cifra is None:
        _chave_cifra = integracoes.carregar_chave(BANCO.parent)
    return _chave_cifra


def _id_integracao(request: Request) -> int:
    return int(request.path_params["iid"])


async def _corpo(request: Request) -> dict:
    try:
        corpo = await request.json()
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


async def listar_integracoes(_: Request) -> JSONResponse:
    try:
        con = con_banco()
        return JSONResponse({"sistemas": integracoes.SISTEMAS, "integracoes": banco.listar_integracoes(con),
                             "clientes": banco.listar_empresas(con)})
    except Exception:  # noqa: BLE001
        log.exception("Falha ao listar integrações")
        return erro("As integrações estão indisponíveis agora. Dá para enviar o cadastro por arquivo.", 503)


async def nova_integracao(request: Request) -> JSONResponse:
    c = await _corpo(request)
    try:
        dados = integracoes.preparar_cadastro(str(c.get("nome") or ""), str(c.get("sistema") or "OMIE"),
                                              str(c.get("app_key") or ""), str(c.get("app_secret") or ""),
                                              str(c.get("cliente") or ""))
        chave = chave_cifra()
        # só a chamada ao ERP vai para outra thread; o banco fica na thread do servidor
        testar = integracoes.funcoes(dados["demonstracao"])[0]
        produtos = await run_in_threadpool(integracoes.testar_chaves, dados["app_key"], dados["app_secret"], testar)
        return JSONResponse(integracoes.gravar_cadastro(con_banco(), chave, dados, produtos))
    except integracoes.IntegracaoErro as e:
        return erro(str(e))


async def testar_integracao(request: Request) -> JSONResponse:
    iid = _id_integracao(request)
    try:
        integ, app_key, app_secret = integracoes.chaves_guardadas(con_banco(), chave_cifra(), iid)
        produtos = await run_in_threadpool(integracoes.testar_chaves, app_key, app_secret,
                                           integracoes.funcoes(integ["demonstracao"])[0], integracoes.DE_NOVO)
        return JSONResponse(integracoes.gravar_teste(con_banco(), iid, produtos))
    except integracoes.IntegracaoErro as e:
        return erro(str(e))


async def trocar_chaves_integracao(request: Request) -> JSONResponse:
    c, iid = await _corpo(request), _id_integracao(request)
    try:
        app_key, app_secret = integracoes.preparar_troca(con_banco(), iid, str(c.get("app_key") or ""),
                                                         str(c.get("app_secret") or ""))
        chave = chave_cifra()
        produtos = await run_in_threadpool(integracoes.testar_chaves, app_key, app_secret)
        return JSONResponse(integracoes.gravar_troca(con_banco(), chave, iid, app_key, app_secret, produtos))
    except integracoes.IntegracaoErro as e:
        return erro(str(e))


async def remover_integracao(request: Request) -> JSONResponse:
    if not banco.remover_integracao(con_banco(), _id_integracao(request)):
        return erro("Esta integração não existe mais.", 404)
    return JSONResponse({"ok": True})


async def associar_integracao(request: Request) -> JSONResponse:
    """Liga um cliente a uma integração, troca ou desfaz (integracao_id null) (REQ-72)."""
    c = await _corpo(request)
    try:
        empresa_id = int(c.get("empresa_id"))
        iid = None if c.get("integracao_id") in (None, "") else int(c.get("integracao_id"))
    except (TypeError, ValueError):
        return erro("Escolha o cliente e a integração.")
    con = con_banco()
    if con.execute("SELECT 1 FROM empresa WHERE id = ?", (empresa_id,)).fetchone() is None:
        return erro("Este cliente não foi encontrado.", 404)
    try:
        banco.associar_integracao(con, empresa_id, iid)
    except KeyError:
        return erro("Esta integração não existe mais.", 404)
    return JSONResponse({"integracoes": banco.listar_integracoes(con)})


def _dec(v) -> str:
    return str(v)


async def calcular_credito(request: Request) -> JSONResponse:
    """Recuperação de PIS/Cofins monofásico pago a mais no DAS (REQ-49 a REQ-54). Não grava nada."""
    form = await request.form()
    anexo = str(form.get("anexo") or "I")
    if form.get("exemplo"):
        arquivos = credito.arquivos_exemplo()
        rbt12 = credito.rbt12_das_notas(arquivos)
        nome = "Mercadinho e drogaria fictícios (exemplo)"
    else:
        arquivos = []
        for a in form.getlist("arquivos"):
            if hasattr(a, "read"):
                dados = await a.read()
                if len(dados) > MAX_BYTES:
                    return erro(f"O arquivo {a.filename} passa de 5 MB.")
                arquivos.append((a.filename or "nota.xml", dados))
        if not arquivos:
            return erro("Envie os XMLs das notas de venda do período.")
        if len(arquivos) > 2000:
            return erro("Envie até 2.000 notas por vez.")
        nome = arquivos[0][0] if len(arquivos) == 1 else f"{len(arquivos)} notas"
        try:
            rbt12 = credito.ler_valor(str(form.get("rbt12") or ""))
        except credito.CreditoErro as e:
            return erro(str(e))
    try:
        r = await run_in_threadpool(credito.analisar, arquivos, anexo, rbt12)
    except credito.CreditoErro as e:
        return erro(str(e))
    f = r.aliquota.faixa
    return JSONResponse({
        "nome": nome, "anexo": anexo, "rbt12": _dec(rbt12),
        "faixa": {"faixa": f.faixa, "aliquota_nominal": _dec(f.aliquota_nominal), "valor_deduzir": _dec(f.valor_deduzir),
                  "pct_cofins": _dec(f.pct_cofins), "pct_pis": _dec(f.pct_pis), "fonte": f.fonte_url},
        "efetiva": _dec(r.aliquota.efetiva), "pis_cofins": _dec(r.aliquota.pis_cofins),
        "notas_venda": r.notas_venda, "receita_vendas": _dec(r.receita_vendas),
        "receita_monofasica": _dec(r.receita_monofasica), "receita_a_conferir": _dec(r.receita_a_conferir),
        "valor_estimado": _dec(r.valor_estimado), "valor_a_conferir": _dec(r.valor_a_conferir),
        "por_grupo": [{"grupo": credito.GRUPOS.get(g, g), "receita": _dec(v)} for g, v in r.por_grupo.items()],
        "produtos": [{"codigo": p.codigo, "descricao": p.descricao, "ncm": p.ncm, "status": p.status,
                      "grupo": credito.GRUPOS.get(p.grupo, ""), "norma": p.norma, "dispositivo": p.dispositivo,
                      "url": p.url, "motivo": p.motivo, "receita": _dec(p.receita), "valor": _dec(p.valor)}
                     for p in r.produtos],
        "competencias": [{"competencia": c.competencia, "receita_monofasica": _dec(c.receita_monofasica),
                          "receita_a_conferir": _dec(c.receita_a_conferir), "valor": _dec(c.valor),
                          "prazo_final": c.prazo_final.strftime("%d/%m/%Y"), "prescreve_em_breve": c.prescreve_em_breve}
                         for c in r.competencias],
        "avisos": r.avisos + [f"Arquivo ignorado: {x}" for x in r.falhas]})


async def historico(request: Request) -> JSONResponse:
    """Homepage: clientes e análises gravadas (REQ-41, REQ-42). ?empresa=<id> filtra por cliente."""
    try:
        empresa = int(request.query_params["empresa"]) if request.query_params.get("empresa") else None
    except ValueError:
        return erro("Cliente inválido.")
    clientes = no_banco(banco.listar_clientes)
    analises = no_banco(banco.listar_analises, empresa)
    if clientes is None or analises is None:
        return JSONResponse({"clientes": [], "analises": [], "erro_banco":
                             "O histórico está indisponível agora. Dá para fazer uma nova análise normalmente."})
    if empresa is not None and not any(c["id"] == empresa for c in clientes):
        sem = no_banco(banco.cliente_sem_analise, empresa)     # cliente criado na integração, ainda sem análise
        if sem:
            clientes = clientes + [sem]
    return JSONResponse({"clientes": clientes, "analises": analises})


async def clientes(request: Request) -> JSONResponse:
    """Página inicial: lista de clientes com busca, filtro e páginas, e o que está em aberto (REQ-61 a REQ-64)."""
    q = request.query_params
    try:
        pagina = int(q.get("pagina") or 1)
    except ValueError:
        pagina = 1
    filtro = q.get("filtro") if q.get("filtro") in banco.FILTROS else "todos"
    ordem = q.get("ordem") if q.get("ordem") in banco.ORDENS else "recentes"
    painel = no_banco(banco.painel_clientes, (q.get("busca") or "")[:80], filtro, ordem, pagina)
    continuar = no_banco(banco.para_continuar)
    if painel is None or continuar is None:
        return JSONResponse({"erro_banco": "A lista de clientes está indisponível agora. Dá para fazer uma nova "
                                           "análise normalmente.", "clientes": [], "total": 0, "pagina": 1,
                             "paginas": 1, "contagem": {"todos": 0, "pendentes": 0, "prontos": 0},
                             "continuar": {"total": 0, "analises": []}})
    return JSONResponse({**painel, "filtro": filtro, "ordem": ordem, "continuar": continuar})


async def criar_lote(request: Request) -> JSONResponse:
    form = await request.form()
    falhas: list[str] = []
    leitura: list[str] = []      # avisos da leitura (ex.: itens do SPED que a empresa não vende)
    exemplo = form.get("exemplo")
    empresa = str(form.get("empresa") or "").strip()[:80]
    origem = "EXEMPLO"
    if exemplo == "sped":
        nome = "SPED da distribuidora fictícia (exemplo)"
        linhas, leitura = lt.ler_sped(lt.SPED_EXEMPLO.read_bytes())
        modo = "SIMULADA"
        empresa = empresa or "Distribuidora fictícia (exemplo)"
    elif exemplo:
        nome = "Distribuidora fictícia (exemplo)"
        linhas = lt.ler_planilha(lt.CADASTRO_EXEMPLO.read_bytes(), lt.CADASTRO_EXEMPLO.name)
        modo = "SIMULADA"
        empresa = empresa or "Distribuidora fictícia (exemplo)"
    elif form.get("integracao"):
        # REQ-73: as chaves guardadas da integração do cliente são decifradas só aqui, vão só para o ERP
        if not empresa:
            return erro("Informe o cliente para buscar os produtos pela integração dele.")
        try:
            integ, app_key, app_secret = integracoes.credenciais_do_cliente(con_banco(), chave_cifra(), empresa)
            origem = "OMIE"
            nome = (f"Omie de demonstração, dados fictícios ({integ['nome']})" if integ["demonstracao"]
                    else f"Cadastro de produtos do Omie ({integ['nome']})")
            listar = integracoes.funcoes(integ["demonstracao"])[1]
            linhas, leitura = await run_in_threadpool(listar, app_key, app_secret, MAX_ITENS)
        except integracoes.IntegracaoErro as e:
            return erro(str(e))
        except omie.OmieErro as e:
            return erro(f"{e} Se as chaves mudaram no ERP, troque-as em Integrações.")
        finally:
            app_key = app_secret = ""
        if not linhas:
            return erro("O Omie não devolveu nenhum produto ativo para analisar." +
                        (" " + " ".join(leitura) if leitura else ""))
        modo = MODO_LOTE[modo_ia()]
    else:
        arquivos = [a for a in form.getlist("arquivos") if hasattr(a, "read")]
        if not arquivos:
            return erro("Escolha o arquivo do cadastro (planilha ou SPED) ou os XMLs das notas.")
        conteudos = []
        for a in arquivos:
            dados = await a.read()
            limite = MAX_BYTES_SPED if lt.eh_sped(dados) else MAX_BYTES
            if len(dados) > limite:
                return erro(f"O arquivo {a.filename} passa de {limite // (1024 * 1024)} MB. Envie o cadastro em partes.")
            conteudos.append((a.filename or "arquivo", dados))
        nome = conteudos[0][0] if len(conteudos) == 1 else f"{len(conteudos)} arquivos"
        xmls = [c for c in conteudos if c[0].lower().endswith(".xml")]
        outros = [c for c in conteudos if not c[0].lower().endswith(".xml")]
        if outros and xmls:
            return erro("Envie só o cadastro (planilha ou SPED) ou só os XMLs das notas, não os dois juntos.")
        try:
            if xmls:
                origem = "XML"
                linhas, falhas = lt.ler_xmls(xmls)
            else:
                if len(outros) > 1:
                    return erro("Envie um arquivo de cadastro por vez.")
                nome_arq, dados = outros[0]
                if lt.eh_sped(dados):
                    origem = "SPED"
                    linhas, leitura = lt.ler_sped(dados)
                else:
                    origem = "PLANILHA"
                    linhas = lt.ler_planilha(dados, nome_arq)
        except ValueError as e:
            return erro(str(e))
        if not linhas:
            return erro("Não encontrei produtos para enquadrar no arquivo. Confira se a planilha tem as colunas "
                        "código, descrição e NCM, ou baixe o modelo.")
        if len(linhas) > MAX_ITENS:
            return erro(f"O arquivo tem {len(linhas)} produtos. Nesta versão o limite é {MAX_ITENS} por envio: "
                        "divida o cadastro em partes.")
        modo = MODO_LOTE[modo_ia()]
    itens = lt.preparar(linhas)
    avisos = leitura + lt.classificar_lote(itens, modo, chamar=chamar_com_reserva)
    lid = guardar(itens, nome, IA_DA_ANALISE[modo], avisos, falhas, empresa, origem)
    return JSONResponse(lote_json(lid))


async def ver_lote(request: Request) -> JSONResponse:
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    return JSONResponse(lote_json(lid))


async def decidir_item(request: Request) -> JSONResponse:
    lid, n = request.path_params["lid"], request.path_params["n"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    por_id = {i.id: i for i in LOTES[lid]["itens"]}
    if n not in por_id:
        return erro("Produto não encontrado neste cadastro.", 404)
    corpo = await request.json()
    item = por_id[n]
    if corpo.get("desfazer"):
        item.decisao = item.cclasstrib = item.decidido_por = ""
        msg = None
    elif "duvida" in corpo:          # "Não sei, deixar para o contador" (REQ-58)
        if corpo["duvida"]:
            lt.marcar_duvida(item, corpo.get("observacao"))
        else:
            lt.desmarcar_duvida(item)
        msg = None
    else:
        msg = lt.aplicar_decisao(item, corpo.get("decisao", ""), corpo.get("cclasstrib", ""), corpo.get("observacao"))
    no_banco(banco.registrar_decisao, lid, item)
    dados = lote_json(lid)
    if msg:
        dados["erro_item"] = {"id": n, "mensagem": msg}
    return JSONResponse(dados)


async def opcoes_item(request: Request) -> JSONResponse:
    """Códigos oficiais de cada opção para este produto, na ordem de sugestão (REQ-77)."""
    lid, n = request.path_params["lid"], request.path_params["n"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    item = next((i for i in LOTES[lid]["itens"] if i.id == n), None)
    if item is None:
        return erro("Produto não encontrado neste cadastro.", 404)
    return JSONResponse({cat: opcoes_cclasstrib(cat, item.descricao, item.candidatos, item.ncm)
                         for cat in ("ALIQUOTA_ZERO", "REDUCAO_60", "REGIME_ESPECIFICO")})


async def conferir_automaticos(request: Request) -> JSONResponse:
    """O contador confirma (ou desfaz) que conferiu os aprovados pela regra (REQ-40)."""
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    conferido = bool((await request.json()).get("conferido"))
    LOTES[lid]["conferidos"] = conferido
    no_banco(banco.registrar_conferencia, lid, conferido)
    return JSONResponse(lote_json(lid))


async def baixar(request: Request) -> Response:
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    itens = LOTES[lid]["itens"]
    pronto, bloqueio = lt.pronto_para_exportar(itens, LOTES[lid].get("conferidos", False))
    if not pronto:
        return erro(bloqueio, 409)
    return Response(lt.exportar_csv(itens), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="cadastro-com-cclasstrib.csv"'})


async def baixar_duvidas(request: Request) -> Response:
    """Lista dos produtos deixados para o contador (REQ-59)."""
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    return Response(lt.exportar_duvidas_csv(LOTES[lid]["itens"]), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="duvidas-para-o-contador.csv"'})


def _jsonavel(v):
    """Decimal vira número para o JSON (os valores já vêm arredondados em centavos)."""
    from decimal import Decimal
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dict):
        return {k: _jsonavel(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonavel(x) for x in v]
    return v


def _receitas_grupo(request: Request) -> dict:
    """Receita anual por grupo informada na tela (REQ-67): ?r_ALIQUOTA_ZERO=100000&r_REDUCAO_60=..."""
    saida = {}
    for cat in relatorio.ORDEM:
        valor = lt.ler_valor(request.query_params.get("r_" + cat, ""))
        if valor is not None:
            saida[cat] = valor
    return saida


async def ver_relatorio(request: Request) -> Response:
    """Relatório para o empresário (REQ-66 a REQ-68): JSON para a tela e HTML para imprimir."""
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    lote = LOTES[lid]
    try:
        r = relatorio.montar(lote["itens"], lote.get("conferidos", False), _receitas_grupo(request))
    except relatorio.NaoPronto as e:
        return erro(f"O relatório sai quando a análise estiver pronta. {e}", 409)
    if request.url.path.endswith(".html"):
        cliente = request.query_params.get("cliente") or lote.get("empresa") or lote["nome"]
        return HTMLResponse(relatorio_html.pagina(r, cliente[:80]))
    return JSONResponse(_jsonavel(r))


async def enviar_erp(request: Request) -> JSONResponse:
    """Envio direto ao ERP do cliente, simulado (REQ-68, REQ-69)."""
    lid = request.path_params["lid"]
    if obter_lote(lid) is None:
        return erro("Este cadastro não foi encontrado. Envie de novo.", 404)
    try:
        destino = str((await request.json()).get("erp", ""))
    except ValueError:
        return erro("Escolha o sistema do cliente (omie, bling ou tiny).")
    lote = LOTES[lid]
    estado = no_banco(banco.estado_erp, lid, destino)
    if estado is None:
        estado = lote.setdefault("erp_estado", {}).setdefault(destino, {})
    try:
        envio = erp.enviar(lote["itens"], destino, estado, lote.get("conferidos", False))
    except erp.NaoPronto as e:
        return erro(f"O envio sai quando a análise estiver pronta. {e}", 409)
    except ValueError as e:
        return erro(str(e))
    no_banco(banco.registrar_envio_erp, lid, destino, envio, estado)
    envio["enviado_em"] = banco.para_brasilia(envio["enviado_em"])
    return JSONResponse({**envio, "envios": no_banco(banco.envios_erp, lid) or []})


async def consultar(request: Request) -> JSONResponse:
    corpo = await request.json()
    descricao, ncm = (corpo.get("descricao") or "").strip(), (corpo.get("ncm") or "").strip()
    itens = lt.preparar([{"codigo": "", "descricao": descricao, "ncm": ncm}])
    if itens[0].erros:
        return JSONResponse({"item": item_json(itens[0]), "ia": None})
    modo = MODO_LOTE[modo_ia()]
    avisos = lt.classificar_lote(itens, modo, chamar=chamar_com_reserva)
    return JSONResponse({"item": item_json(itens[0]), "ia": IA_DA_ANALISE[modo],
                         "avisos": avisos})


async def modelo(_: Request) -> Response:
    return Response(lt.CADASTRO_EXEMPLO.read_bytes(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="modelo-cadastro.csv"'})


async def pagina(_: Request) -> FileResponse:
    return FileResponse(PASTA / "static" / "index.html", headers={"Cache-Control": "no-cache"})


app = Starlette(routes=[
    Route("/", pagina),
    Route("/api/info", info),
    Route("/api/historico", historico),
    Route("/api/clientes", clientes),
    Route("/api/integracoes", listar_integracoes),
    Route("/api/integracoes", nova_integracao, methods=["POST"]),
    Route("/api/integracoes/{iid:int}/testar", testar_integracao, methods=["POST"]),
    Route("/api/integracoes/{iid:int}/chaves", trocar_chaves_integracao, methods=["POST"]),
    Route("/api/integracoes/{iid:int}", remover_integracao, methods=["DELETE"]),
    Route("/api/clientes/integracao", associar_integracao, methods=["POST"]),
    Route("/api/credito", calcular_credito, methods=["POST"]),
    Route("/api/modelo.csv", modelo),
    Route("/api/consulta", consultar, methods=["POST"]),
    Route("/api/lotes", criar_lote, methods=["POST"]),
    Route("/api/lotes/{lid}", ver_lote),
    Route("/api/lotes/{lid}/itens/{n:int}", decidir_item, methods=["POST"]),
    Route("/api/lotes/{lid}/itens/{n:int}/opcoes", opcoes_item),
    Route("/api/lotes/{lid}/conferencia", conferir_automaticos, methods=["POST"]),
    Route("/api/lotes/{lid}/planilha.csv", baixar),
    Route("/api/lotes/{lid}/duvidas.csv", baixar_duvidas),
    Route("/api/lotes/{lid}/relatorio", ver_relatorio),
    Route("/api/lotes/{lid}/relatorio.html", ver_relatorio),
    Route("/api/lotes/{lid}/erp", enviar_erp, methods=["POST"]),
    Mount("/static", StaticFiles(directory=PASTA / "static"), name="static"),
])
