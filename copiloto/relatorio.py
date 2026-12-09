"""Relatório para o empresário: quantos produtos ficaram em cada enquadramento e quanto imposto isso evita.

Conta (REQ-66): para cada produto com receita, imposto sobre as vendas com a alíquota cheia do cenário
(CBS + IBS) menos o imposto com o enquadramento decidido (alíquota zero paga 0%, redução de 60% paga 40%).
A diferença é a economia por ter o produto enquadrado corretamente, em vez de pagar a alíquota cheia.

É uma estimativa sobre as vendas, antes dos créditos das compras: o efeito final no caixa depende também do que
a empresa compra. As alíquotas vêm dos cenários aprovados (dados/cenarios-aliquotas.json), com a fonte de cada um.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from copiloto import cenarios
from copiloto.enquadramento import NOMES
from copiloto.lote import ItemLote, pronto_para_exportar

CENARIO_BASE = "2027-base"
CENARIO_2033 = "2033-cgibs"
ORDEM = ("ALIQUOTA_ZERO", "REDUCAO_60", "PADRAO", "REGIME_ESPECIFICO")
CENTAVO = Decimal("0.01")


class NaoPronto(Exception):
    """A análise ainda tem produto pendente ou aprovados sem conferência (REQ-68)."""


def _r(valor: Decimal) -> Decimal:
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _total(c: cenarios.Cenario) -> Decimal:
    return c.cbs + c.ibs


def montar(itens: list[ItemLote], conferidos: bool, receitas_grupo: dict[str, Decimal] | None = None,
           cenario_id: str = CENARIO_BASE) -> dict:
    pronto, motivo = pronto_para_exportar(itens, conferidos)
    if not pronto:
        raise NaoPronto(motivo)
    base, futuro = cenarios.obter(cenario_id), cenarios.obter(CENARIO_2033)
    cheia, cheia_2033 = _total(base), _total(futuro)
    receitas_grupo = receitas_grupo or {}

    grupos = []
    for cat in ORDEM:
        do_grupo = [i for i in itens if i.decisao == cat]
        com_receita = [i for i in do_grupo if i.receita is not None]
        informada = not com_receita and cat in receitas_grupo and receitas_grupo[cat] is not None
        receita = sum((i.receita for i in com_receita), Decimal("0")) if com_receita else (
            Decimal(receitas_grupo[cat]) if informada else Decimal("0"))
        g = {"categoria": cat, "nome": NOMES[cat], "quantidade": len(do_grupo),
             "produtos": [i.descricao for i in do_grupo], "receita": _r(receita), "receita_informada": informada,
             "sem_receita": 0 if informada else len(do_grupo) - len(com_receita)}
        if cat == "REGIME_ESPECIFICO":
            g.update(imposto_cheio=None, imposto_enquadrado=None, economia=None, economia_2033=None,
                     paga_pct=None, motivo="Produto em regime específico: a alíquota não segue a regra geral e "
                                           "fica fora da soma.", receita=_r(Decimal("0")))
        else:
            fator = cenarios.FATOR[cat]
            imposto_cheio = receita * cheia / 100
            imposto_enquadrado = imposto_cheio * fator
            g.update(imposto_cheio=_r(imposto_cheio), imposto_enquadrado=_r(imposto_enquadrado),
                     economia=_r(imposto_cheio - imposto_enquadrado),
                     economia_2033=_r(receita * cheia_2033 / 100 * (1 - fator)),
                     paga_pct=_r(fator * 100), motivo="")
        grupos.append(g)

    somaveis = [g for g in grupos if g["economia"] is not None]
    return {
        "cenario": {"id": base.id, "nome": base.nome, "cbs": base.cbs, "ibs": base.ibs, "fonte": base.fonte},
        "cenario_2033": {"id": futuro.id, "nome": futuro.nome, "cbs": futuro.cbs, "ibs": futuro.ibs,
                         "fonte": futuro.fonte, "indicativo": futuro.indicativo},
        "aliquota_cheia": cheia, "aliquota_cheia_2033": cheia_2033,
        "total_produtos": len(itens),
        "grupos": grupos,
        "total": {"receita": _r(sum((g["receita"] for g in somaveis), Decimal("0"))),
                  "imposto_cheio": _r(sum((g["imposto_cheio"] for g in somaveis), Decimal("0"))),
                  "imposto_enquadrado": _r(sum((g["imposto_enquadrado"] for g in somaveis), Decimal("0"))),
                  "economia": _r(sum((g["economia"] for g in somaveis), Decimal("0"))),
                  "economia_2033": _r(sum((g["economia_2033"] for g in somaveis), Decimal("0")))},
        "sem_receita": sum(g["sem_receita"] for g in grupos),
        "a_cada_100": {cat: _r(Decimal("100") * cheia / 100 * (1 - cenarios.FATOR[cat]))
                       for cat in ("ALIQUOTA_ZERO", "REDUCAO_60", "PADRAO")},
    }
