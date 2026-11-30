"""Preço médio, custo médio e carga atual por produto, a partir dos XMLs das notas (REQ-26 a REQ-30).

É a base do relatório de margem: hoje a empresa vende o produto por X, paga Y de ICMS, PIS e Cofins e compra
por Z. O cálculo da carga com CBS e IBS entra no passo seguinte, sobre estes números.

Regras:
- A empresa é o CNPJ que mais aparece nas notas. Nota emitida por ela = saída; recebida = entrada.
- Só contam CFOP de compra e venda (grupos 100 e 400, sem as transferências 408 e 409). Na nota de compra o
  CFOP é o do fornecedor (5102, 6102...), porque é ele quem emite o XML.
- A compra é ligada à venda pelo código de barras (GTIN), já que o código do produto do fornecedor é outro.
  Unidade diferente (compra em caixa, venda em unidade) fica sem custo, com o motivo.
"""

from __future__ import annotations

import io
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from copiloto.nfe import NFe, ler_nfe

ZERO = Decimal("0")


@dataclass
class ResumoProduto:
    codigo: str
    descricao: str
    ncm: str
    unidade: str
    ean: str = ""
    quantidade: Decimal = ZERO
    receita: Decimal = ZERO
    icms: Decimal = ZERO
    pis: Decimal = ZERO
    cofins: Decimal = ZERO
    ipi: Decimal = ZERO
    custo_medio: Decimal | None = None
    motivo_sem_custo: str = ""

    @property
    def preco_medio(self) -> Decimal | None:
        return _q4(self.receita / self.quantidade) if self.quantidade else None

    @property
    def carga_atual_pct(self) -> Decimal | None:
        """ICMS + PIS + Cofins sobre a receita (o IPI é cobrado por fora do preço)."""
        return _pct((self.icms + self.pis + self.cofins) / self.receita) if self.receita else None

    @property
    def margem_bruta_pct(self) -> Decimal | None:
        if self.custo_medio is None or not self.quantidade or not self.receita:
            return None
        preco = self.receita / self.quantidade
        return _pct((preco - self.custo_medio) / preco)


@dataclass
class AnaliseNotas:
    cnpj_empresa: str = ""
    notas_saida: int = 0
    notas_entrada: int = 0
    notas_ignoradas: int = 0
    itens_fora: int = 0
    produtos: dict[str, ResumoProduto] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    falhas: list[str] = field(default_factory=list)


def _q4(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.0001"), ROUND_HALF_UP)


def _pct(v: Decimal) -> Decimal:
    return (v * 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def eh_compra_ou_venda(cfop: str) -> bool:
    """CFOP dos grupos 100 (compras e vendas) e 400 (com substituição tributária), menos as transferências."""
    return len(cfop) == 4 and cfop.isdigit() and cfop[1] in "14" and cfop[1:] not in ("408", "409")


def _empresa(notas: list[NFe]) -> str:
    contagem = Counter(c for n in notas for c in (n.emitente_cnpj, n.dest_cnpj) if c)
    return contagem.most_common(1)[0][0] if contagem else ""


def analisar(arquivos: list[tuple[str, bytes]], cnpj_empresa: str = "") -> AnaliseNotas:
    r = AnaliseNotas()
    notas = []
    for nome, conteudo in arquivos:
        try:
            notas.append(ler_nfe(io.BytesIO(conteudo)))
        except Exception as erro:  # noqa: BLE001 - XML ruim não para a análise
            r.falhas.append(f"{nome}: {erro}")
    r.cnpj_empresa = cnpj_empresa or _empresa(notas)

    compras: dict[tuple[str, str], list[Decimal]] = {}   # (GTIN, unidade) -> [quantidade, valor + IPI]
    unidades_compradas: dict[str, set[str]] = {}
    for n in notas:
        saida = n.emitente_cnpj == r.cnpj_empresa and n.tipo != "0"
        entrada = n.dest_cnpj == r.cnpj_empresa or (n.emitente_cnpj == r.cnpj_empresa and n.tipo == "0")
        if not (saida or entrada):
            r.notas_ignoradas += 1
            continue
        r.notas_saida += saida
        r.notas_entrada += entrada and not saida
        for it in n.itens:
            if not eh_compra_ou_venda(it.cfop):
                r.itens_fora += 1
                continue
            if saida:
                p = r.produtos.setdefault(it.codigo or it.descricao, ResumoProduto(
                    it.codigo or it.descricao, it.descricao, it.ncm, it.unidade))
                p.quantidade += it.quantidade
                p.receita += it.valor_produto
                p.icms += it.icms
                p.pis += it.pis
                p.cofins += it.cofins
                p.ipi += it.ipi
                p.ean = p.ean or it.ean
            elif it.ean:
                soma = compras.setdefault((it.ean, it.unidade), [ZERO, ZERO])
                soma[0] += it.quantidade
                soma[1] += it.valor_produto + it.ipi
                unidades_compradas.setdefault(it.ean, set()).add(it.unidade)

    for p in r.produtos.values():
        if not p.ean:
            p.motivo_sem_custo = "Sem código de barras (GTIN) na nota de venda: não dá para achar a compra."
        elif p.ean not in unidades_compradas:
            p.motivo_sem_custo = "Nenhuma compra com o mesmo código de barras nas notas enviadas."
        elif (p.ean, p.unidade) not in compras:
            outras = ", ".join(sorted(unidades_compradas[p.ean]))
            p.motivo_sem_custo = (f"Unidade diferente: compra em {outras}, venda em {p.unidade}. "
                                  f"Falta saber quantas unidades vêm em cada {outras}.")
        else:
            qtd, valor = compras[(p.ean, p.unidade)]
            if qtd:
                p.custo_medio = _q4(valor / qtd)
            else:
                p.motivo_sem_custo = "A compra veio com quantidade zero."

    if r.notas_ignoradas:
        r.avisos.append(f"{r.notas_ignoradas} {'nota ficou' if r.notas_ignoradas == 1 else 'notas ficaram'} de fora: "
                        f"o CNPJ da empresa ({r.cnpj_empresa}) não aparece como emitente nem como destinatário.")
    if r.itens_fora:
        r.avisos.append(f"{r.itens_fora} {'item ficou' if r.itens_fora == 1 else 'itens ficaram'} fora das médias "
                        "por não serem compra nem venda (devolução, remessa, bonificação, transferência…).")
    return r
