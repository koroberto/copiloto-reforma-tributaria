"""Envio da análise direto para o ERP do cliente: SIMULADO nesta versão (REQ-69).

Nenhuma chamada sai do servidor. O "ERP" é um registro dos produtos por cliente (guardado no banco), que recebe
o cClassTrib de cada produto como um ERP real receberia pela API. Serve para mostrar o fluxo sem planilha:
validação de cada item, protocolo do envio, resultado por produto e reenvio sem duplicar.

Para virar real, cada ERP precisa do seu endpoint e do campo onde guarda a classificação tributária do IBS e da CBS
(a conferir na documentação de cada um quando os campos da reforma estiverem publicados).
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from copiloto.enquadramento import NOMES
from copiloto.lote import ItemLote, descricao_cclasstrib, pronto_para_exportar
from copiloto.relatorio import NaoPronto

ERPS = {"omie": "Omie", "bling": "Bling", "tiny": "Tiny (Olist)"}


def payload(item: ItemLote) -> dict:
    """O que o conector mandaria ao ERP para um produto."""
    desc, anexo = descricao_cclasstrib(item)
    return {"codigo_produto": item.codigo, "descricao": item.descricao, "ncm": item.ncm,
            "cClassTrib": item.cclasstrib, "descricao_cClassTrib": desc, "anexo_lc214": anexo,
            "enquadramento": NOMES.get(item.decisao, item.decisao), "decidido_por": item.decidido_por}


def enviar(itens: list[ItemLote], erp: str, estado: dict[str, str], conferidos: bool) -> dict:
    """Valida e "envia" cada produto. `estado` é o cadastro do ERP simulado (código → cClassTrib), atualizado aqui."""
    if erp not in ERPS:
        raise ValueError(f"ERP não suportado: {erp}. Opções: {', '.join(ERPS)}.")
    pronto, motivo = pronto_para_exportar(itens, conferidos)
    if not pronto:
        raise NaoPronto(motivo)
    # Código repetido com cClassTrib diferente: o ERP ficaria só com o último; melhor barrar e avisar.
    codigos_por_produto: dict[str, set[str]] = {}
    for i in itens:
        if i.codigo:
            codigos_por_produto.setdefault(i.codigo, set()).add(i.cclasstrib)
    resultados = []
    for i in itens:
        if not i.codigo:
            situacao, motivo = "ERRO", "Produto sem código no cadastro: o ERP não sabe qual produto atualizar."
        elif len(codigos_por_produto[i.codigo]) > 1:
            situacao, motivo = "ERRO", ("Código repetido no cadastro com cClassTrib diferentes: corrija o cadastro para "
                                        "o ERP saber qual vale.")
        elif not re.fullmatch(r"\d{6}", i.cclasstrib or ""):
            situacao, motivo = "ERRO", "O cClassTrib precisa ter 6 dígitos."
        elif estado.get(i.codigo) == i.cclasstrib:
            situacao, motivo = "SEM_MUDANCA", "O ERP já tinha este código."
        else:
            situacao, motivo = "ATUALIZADO", ""
            estado[i.codigo] = i.cclasstrib
        resultados.append({"codigo": i.codigo, "descricao": i.descricao, "cclasstrib": i.cclasstrib,
                           "situacao": situacao, "motivo": motivo})
    validos = [i for i, r in zip(itens, resultados) if r["situacao"] != "ERRO"]
    return {"erp": f"{ERPS[erp]} (simulado)", "erp_id": erp,
            "protocolo": uuid.uuid4().hex[:10].upper(),
            "enviado_em": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "atualizados": sum(r["situacao"] == "ATUALIZADO" for r in resultados),
            "sem_mudanca": sum(r["situacao"] == "SEM_MUDANCA" for r in resultados),
            "erros": sum(r["situacao"] == "ERRO" for r in resultados),
            "resultados": resultados,
            "exemplo_payload": payload(validos[0]) if validos else None}
