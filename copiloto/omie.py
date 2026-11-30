"""Conector Omie (REQ-44 a REQ-47, issue #9): traz o cadastro de produtos do cliente direto do ERP.

O Omie não tem OAuth: cada empresa gera um par App Key + App Secret em "Meus Aplicativos" (só administrador).
As chaves chegam do formulário, são usadas nesta importação e descartadas: nada é gravado (nem no banco, nem
em log, nem em variável de módulo).

Documentação: https://app.omie.com.br/api/v1/geral/produtos/ (ListarProdutos, até 100 por página).
Limites (ajuda do Omie): 240 chamadas/min por chave e método, 4 simultâneas; na 10ª chamada com erro a chave
fica bloqueada 30 min (HTTP 425). Por isso as páginas vão uma por vez e um erro interrompe a importação.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from copiloto.lote import TIPOS_FORA
from copiloto.nfe import _gtin

URL_PRODUTOS = "https://app.omie.com.br/api/v1/geral/produtos/"
POR_PAGINA = 100


class OmieErro(Exception):
    """Erro com mensagem pronta para o contador."""


def mensagem_de_erro(corpo: bytes, status: int) -> str:
    if status == 425:
        return ("O Omie bloqueou as chamadas desta chave por um tempo (limite de consumo da API, depois de "
                "erros seguidos). Aguarde 30 minutos e confira a App Key e o App Secret.")
    if status == 429:
        return "O Omie pediu para diminuir o ritmo (limite de consumo da API). Tente de novo em um minuto."
    if status == 406:
        return "Este aplicativo do Omie não tem o addon de API contratado. Fale com o administrador da conta."
    try:
        dados = json.loads(corpo or b"{}")
    except ValueError:
        dados = {}
    texto = dados.get("faultstring") or dados.get("description") or dados.get("message")
    return texto or f"O Omie respondeu com erro {status}."


def _post(metodo: str, param: dict, app_key: str, app_secret: str) -> dict:
    corpo = json.dumps({"call": metodo, "app_key": app_key, "app_secret": app_secret, "param": [param]}).encode()
    pedido = urllib.request.Request(URL_PRODUTOS, data=corpo, method="POST",
                                    headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            if resposta.status == 204:
                raise OmieErro("O addon de API deste aplicativo do Omie não está ativo.")
            return json.load(resposta)
    except urllib.error.HTTPError as erro:
        raise OmieErro("O Omie recusou a chamada: " + mensagem_de_erro(erro.read(), erro.code)) from None
    except (urllib.error.URLError, TimeoutError) as erro:
        raise OmieErro("Não foi possível falar com o Omie agora. Tente de novo em instantes.") from erro
    except ValueError as erro:
        raise OmieErro("O Omie devolveu uma resposta que não deu para ler.") from erro


def testar_conexao(app_key: str, app_secret: str, chamar=_post) -> int:
    """Confere as chaves com uma chamada leve (método resumido, 1 registro). Devolve o total de produtos."""
    app_key, app_secret = (app_key or "").strip(), (app_secret or "").strip()
    if not app_key or not app_secret:
        raise OmieErro("Informe a App Key e o App Secret do Omie do cliente.")
    resposta = chamar("ListarProdutosResumido", {"pagina": 1, "registros_por_pagina": 1, "apenas_importado_api": "N",
                                                 "filtrar_apenas_omiepdv": "N"}, app_key, app_secret)
    if not isinstance(resposta, dict) or "total_de_registros" not in resposta:
        raise OmieErro("O Omie devolveu uma resposta sem o total de produtos.")
    return int(resposta["total_de_registros"] or 0)


def listar_produtos(app_key: str, app_secret: str, limite: int = 300, chamar=_post) -> tuple[list[dict], list[str]]:
    """Produtos do Omie no formato do cadastro (codigo, descricao, ncm) + gtin e unidade, e os avisos."""
    app_key, app_secret = (app_key or "").strip(), (app_secret or "").strip()
    if not app_key or not app_secret:
        raise OmieErro("Informe a App Key e o App Secret do Omie do cliente.")
    linhas, inativos, fora = [], 0, {}
    pagina, total_paginas, total = 1, 1, 0
    while pagina <= total_paginas and len(linhas) < limite:
        resposta = chamar("ListarProdutos", {"pagina": pagina, "registros_por_pagina": POR_PAGINA,
                                             "apenas_importado_api": "N", "filtrar_apenas_omiepdv": "N"},
                          app_key, app_secret)
        if not isinstance(resposta, dict) or "produto_servico_cadastro" not in resposta:
            raise OmieErro("O Omie devolveu uma resposta sem a lista de produtos.")
        total_paginas = int(resposta.get("total_de_paginas") or 1)
        total = int(resposta.get("total_de_registros") or 0)
        for p in resposta["produto_servico_cadastro"] or []:
            if (p.get("inativo") or "N").upper() == "S":
                inativos += 1
                continue
            tipo = (p.get("tipoItem") or "").strip()
            if tipo in TIPOS_FORA:
                fora[tipo] = fora.get(tipo, 0) + 1
                continue
            linhas.append({"codigo": str(p.get("codigo") or p.get("codigo_produto") or "").strip(),
                           "descricao": (p.get("descricao") or "").strip(), "ncm": (p.get("ncm") or "").strip(),
                           "gtin": _gtin((p.get("ean") or "").strip()), "unidade": (p.get("unidade") or "").strip()})
        pagina += 1

    avisos = []
    n_fora = inativos + sum(fora.values())
    if n_fora:
        partes = ([f"{inativos} {'inativo' if inativos == 1 else 'inativos'}"] if inativos else []) + \
                 [f"{n} de {TIPOS_FORA[t]}" for t, n in sorted(fora.items())]
        avisos.append(f"{n_fora} {'produto ficou' if n_fora == 1 else 'produtos ficaram'} de fora porque a empresa "
                      f"não os vende ou estão inativos ({', '.join(partes)}).")
    if len(linhas) > limite or (len(linhas) == limite and pagina <= total_paginas):
        linhas = linhas[:limite]
        avisos.append(f"O cliente tem {total} produtos no Omie. Esta análise usa os primeiros {limite} ativos; "
                      f"até {max(total - limite, 0)} ficaram de fora. Divida a análise por família ou aumente o limite.")
    return linhas, avisos
