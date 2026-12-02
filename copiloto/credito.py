"""Recuperação de crédito: PIS/Cofins monofásico pago a mais no DAS pela empresa do Simples (REQ-49 a REQ-54).

Quem revende produto com PIS/Cofins monofásico (o fabricante ou importador já recolheu tudo) deve separar essa
receita no PGDAS-D, e o DAS dela fica sem a parte de PIS e Cofins (LC 123, art. 18, §4º-A, I; Resolução CGSN
140/2018, art. 25, §6º). Quem não separou pagou de novo. O valor a mais é estimado assim:

    receita monofásica × alíquota efetiva × (percentual de Cofins + percentual de PIS na repartição do anexo)

com a alíquota efetiva da LC 123, art. 18, §1º-A: (RBT12 × alíquota nominal − parcela a deduzir) / RBT12.

Limites desta versão (ditos na tela):
- é uma estimativa: o sistema não sabe se o PGDAS-D já separou essa receita; quem confirma é o contador;
- a RBT12 é uma só para todo o período (no PGDAS-D ela muda mês a mês);
- prazo de 5 anos (CTN, art. 168, I; LC 118/2005, art. 3º) contado, por segurança, do fim do mês da venda
  (o pagamento do DAS é depois, então o prazo real é um pouco maior);
- a partir de 2027 não há PIS/Cofins (LC 214/2025, art. 542; efeitos pelo art. 544, III, red. LC 227/2026).

Tabelas com a fonte de cada linha em dados/legislacao/ (LEIA-ME.md).
"""

from __future__ import annotations

import calendar
import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from copiloto.nfe import ler_nfe
from copiloto.precos import eh_compra_ou_venda

PASTA = Path(__file__).resolve().parent.parent / "dados" / "legislacao"
PRAZO_ANOS = 5
ALERTA_DIAS = 90
FIM_DO_PIS_COFINS = "2027-01"

GRUPOS = {
    "1_medicamentos_perfumaria_higiene": "Medicamentos, perfumaria e higiene",
    "2_autopecas": "Autopeças",
    "3_pneus_camaras": "Pneus e câmaras de ar",
    "4_bebidas_frias": "Bebidas frias",
    "5_veiculos_maquinas": "Veículos e máquinas",
    "6_combustiveis": "Combustíveis",
}


class CreditoErro(Exception):
    """Erro com mensagem pronta para o contador."""


# ---------------------------------------------------------------- tabela de NCM monofásico (REQ-49, REQ-50)

@dataclass(frozen=True)
class Regra:
    ncm_prefixo: str
    excecoes: tuple[str, ...]
    descricao: str
    grupo: str
    norma: str
    dispositivo: str
    url: str

    @property
    def condicao(self) -> str:
        """Por que o NCM sozinho não basta (vazio quando basta)."""
        if "[SOMENTE Ex" in self.descricao:
            return "A lei lista só um \"Ex\" deste código na TIPI: confirme se o produto é esse Ex."
        if "CONDICIONADO" in self.descricao.upper():
            return "Autopeça do Anexo II: só conta se for própria para os veículos e máquinas da lei."
        if self.grupo == "4_bebidas_frias":
            return ("Bebida fria: a revenda só tem alíquota zero se a empresa for varejista (75% ou mais da "
                    "receita com consumidor final no ano anterior, Lei 13.097/2015, arts. 17 e 28).")
        return ""


@dataclass(frozen=True)
class Classificacao:
    status: str                 # MONOFASICO, CONFERIR ou NAO
    regra: Regra | None = None
    motivo: str = ""


@lru_cache(maxsize=1)
def regras() -> tuple[Regra, ...]:
    with open(PASTA / "ncm-monofasico.csv", encoding="utf-8") as f:
        return tuple(Regra(l["ncm_prefixo"].strip(), tuple(e for e in l["excecoes"].split("|") if e.strip()),
                           l["descricao_curta"], l["grupo"], l["norma"], l["dispositivo"], l["url"])
                     for l in csv.DictReader(f))


def classificar(ncm: str) -> Classificacao:
    digitos = re.sub(r"\D", "", ncm or "")
    if not digitos:
        return Classificacao("NAO", motivo="Produto sem NCM.")
    candidatas = [r for r in regras() if digitos.startswith(r.ncm_prefixo)]
    if not candidatas:
        return Classificacao("NAO")
    regra = max(candidatas, key=lambda r: (len(r.ncm_prefixo), not r.norma.startswith("IN")))
    for exc in regra.excecoes:
        codigo, ex = re.match(r"(\d+)(?:\((Ex\d+)\))?", exc).groups()
        if ex is None and digitos.startswith(codigo):
            return Classificacao("NAO", regra, f"Exceção expressa da lei ({regra.norma}, {regra.dispositivo}).")
        if ex is not None and digitos == codigo:
            return Classificacao("CONFERIR", regra,
                                 f"A lei exclui o {ex} deste código na TIPI: confirme que o produto não é esse Ex.")
    if regra.condicao:
        return Classificacao("CONFERIR", regra, regra.condicao)
    return Classificacao("MONOFASICO", regra)


# ---------------------------------------------------------------- Simples: alíquota efetiva (REQ-51, REQ-52)

@dataclass(frozen=True)
class Faixa:
    anexo: str
    faixa: int
    rbt12_ate: Decimal
    aliquota_nominal: Decimal
    valor_deduzir: Decimal
    pct_cofins: Decimal
    pct_pis: Decimal
    fonte_url: str


@dataclass(frozen=True)
class Aliquota:
    faixa: Faixa
    efetiva: Decimal        # % do faturamento pago no DAS
    pis_cofins: Decimal     # % do faturamento que é PIS + Cofins dentro do DAS


@lru_cache(maxsize=1)
def faixas() -> tuple[Faixa, ...]:
    with open(PASTA / "simples-partilha.csv", encoding="utf-8") as f:
        return tuple(Faixa(l["anexo"], int(l["faixa"]), Decimal(l["rbt12_ate"]), Decimal(l["aliquota_nominal"]),
                           Decimal(l["valor_deduzir"]), Decimal(l["pct_cofins"]), Decimal(l["pct_pis"]),
                           l["fonte_url"]) for l in csv.DictReader(f))


def _q(v: Decimal, casas: str) -> Decimal:
    return v.quantize(Decimal(casas), ROUND_HALF_UP)


def ler_valor(texto: str) -> Decimal:
    """'672.079,63', 'R$ 1.200.000' ou '672079.63' → Decimal."""
    limpo = re.sub(r"[^\d,.]", "", texto or "")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    elif limpo.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", limpo):
        limpo = limpo.replace(".", "")
    try:
        return Decimal(limpo)
    except Exception:  # noqa: BLE001
        raise CreditoErro("Não deu para ler a receita bruta (RBT12). Use só números, ex.: 672.079,63.") from None


def aliquota(anexo: str, rbt12: Decimal) -> Aliquota:
    if rbt12 is None or rbt12 <= 0:
        raise CreditoErro("Informe a receita bruta dos últimos 12 meses (RBT12) da empresa.")
    do_anexo = [f for f in faixas() if f.anexo == anexo]
    if not do_anexo:
        raise CreditoErro("Anexo do Simples não suportado nesta versão (use I, comércio, ou II, indústria).")
    faixa = next((f for f in do_anexo if rbt12 <= f.rbt12_ate), None)
    if faixa is None:
        raise CreditoErro("A RBT12 informada passa do limite do Simples Nacional (R$ 4,8 milhões em 12 meses).")
    efetiva = (rbt12 * faixa.aliquota_nominal / 100 - faixa.valor_deduzir) / rbt12 * 100
    return Aliquota(faixa, _q(efetiva, "0.0001"), _q(efetiva * (faixa.pct_cofins + faixa.pct_pis) / 100, "0.0001"))


# ---------------------------------------------------------------- análise das notas de venda (REQ-53, REQ-54)

@dataclass
class ProdutoCredito:
    codigo: str
    descricao: str
    ncm: str
    status: str
    grupo: str = ""
    norma: str = ""
    dispositivo: str = ""
    url: str = ""
    motivo: str = ""
    receita: Decimal = Decimal("0")
    valor: Decimal = Decimal("0")


@dataclass
class Competencia:
    competencia: str            # AAAA-MM
    receita_monofasica: Decimal = Decimal("0")
    receita_a_conferir: Decimal = Decimal("0")
    valor: Decimal = Decimal("0")
    prazo_final: date | None = None
    prescreve_em_breve: bool = False


@dataclass
class AnaliseCredito:
    aliquota: Aliquota
    cnpj_empresa: str = ""
    notas_venda: int = 0
    notas_ignoradas: int = 0
    receita_vendas: Decimal = Decimal("0")
    receita_monofasica: Decimal = Decimal("0")
    receita_a_conferir: Decimal = Decimal("0")
    valor_estimado: Decimal = Decimal("0")
    valor_a_conferir: Decimal = Decimal("0")
    fora_prescritas: int = 0
    fora_2027: int = 0
    itens_fora: int = 0
    produtos: list[ProdutoCredito] = field(default_factory=list)
    competencias: list[Competencia] = field(default_factory=list)
    por_grupo: dict[str, Decimal] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    falhas: list[str] = field(default_factory=list)


def _fim_do_mes(ano: int, mes: int) -> date:
    return date(ano, mes, calendar.monthrange(ano, mes)[1])


EXEMPLO = Path(__file__).resolve().parent.parent / "exemplos" / "credito-simples"


def arquivos_exemplo() -> list[tuple[str, bytes]]:
    return [(p.name, p.read_bytes()) for p in sorted(EXEMPLO.glob("*.xml"))]


def rbt12_das_notas(arquivos: list[tuple[str, bytes]]) -> Decimal:
    """Receita das vendas nos 12 meses mais recentes das notas (usada no exemplo, para não haver número solto)."""
    por_mes: dict[str, Decimal] = {}
    for _, conteudo in arquivos:
        n = ler_nfe(io.BytesIO(conteudo))
        mes = n.data_emissao[:7]
        por_mes[mes] = por_mes.get(mes, Decimal("0")) + sum((i.valor_produto for i in n.itens), Decimal("0"))
    return sum((por_mes[m] for m in sorted(por_mes)[-12:]), Decimal("0"))


def prazo_final(competencia: str) -> date:
    """Último dia para pedir de volta, contando 5 anos do fim do mês (conservador: o DAS é pago depois)."""
    ano, mes = map(int, competencia.split("-"))
    fim = _fim_do_mes(ano, mes)
    try:
        return fim.replace(year=fim.year + PRAZO_ANOS)
    except ValueError:                       # 29/02
        return fim.replace(year=fim.year + PRAZO_ANOS, day=28)


def analisar(arquivos: list[tuple[str, bytes]], anexo: str, rbt12: Decimal, hoje: date | None = None,
             cnpj_empresa: str = "") -> AnaliseCredito:
    hoje = hoje or date.today()
    r = AnaliseCredito(aliquota(anexo, rbt12))
    notas = []
    for nome, conteudo in arquivos:
        try:
            notas.append(ler_nfe(io.BytesIO(conteudo)))
        except Exception as erro:  # noqa: BLE001 - XML ruim não para a análise
            r.falhas.append(f"{nome}: {erro}")
    emitentes = Counter(n.emitente_cnpj for n in notas if n.emitente_cnpj)
    r.cnpj_empresa = cnpj_empresa or (emitentes.most_common(1)[0][0] if emitentes else "")

    produtos: dict[str, ProdutoCredito] = {}
    meses: dict[str, Competencia] = {}
    pct = r.aliquota.pis_cofins / 100
    for n in notas:
        if n.emitente_cnpj != r.cnpj_empresa or n.tipo == "0":
            r.notas_ignoradas += 1
            continue
        competencia = (n.data_emissao or "")[:7]
        if not re.fullmatch(r"\d{4}-\d{2}", competencia):
            r.falhas.append(f"Nota {n.chave[-9:]}: sem data de emissão.")
            continue
        if competencia >= FIM_DO_PIS_COFINS:
            r.fora_2027 += 1
            continue
        if prazo_final(competencia) < hoje:
            r.fora_prescritas += 1
            continue
        r.notas_venda += 1
        mes = meses.setdefault(competencia, Competencia(competencia, prazo_final=prazo_final(competencia)))
        for it in n.itens:
            if not eh_compra_ou_venda(it.cfop):
                r.itens_fora += 1
                continue
            r.receita_vendas += it.valor_produto
            c = classificar(it.ncm)
            chave = it.codigo or it.descricao
            p = produtos.get(chave)
            if p is None:
                regra = c.regra
                p = produtos[chave] = ProdutoCredito(
                    it.codigo, it.descricao, it.ncm, c.status, regra.grupo if regra else "", regra.norma if regra else "",
                    regra.dispositivo if regra else "", regra.url if regra else "", c.motivo)
            p.receita += it.valor_produto
            if c.status == "MONOFASICO":
                r.receita_monofasica += it.valor_produto
                mes.receita_monofasica += it.valor_produto
                r.por_grupo[p.grupo] = r.por_grupo.get(p.grupo, Decimal("0")) + it.valor_produto
            elif c.status == "CONFERIR":
                r.receita_a_conferir += it.valor_produto
                mes.receita_a_conferir += it.valor_produto

    for p in produtos.values():
        p.valor = _q(p.receita * pct, "0.01") if p.status != "NAO" else Decimal("0")
    for m in meses.values():
        m.valor = _q(m.receita_monofasica * pct, "0.01")
        m.prescreve_em_breve = (m.prazo_final - hoje).days <= ALERTA_DIAS
    r.valor_estimado = _q(r.receita_monofasica * pct, "0.01")
    r.valor_a_conferir = _q(r.receita_a_conferir * pct, "0.01")
    r.produtos = sorted(produtos.values(), key=lambda p: ({"MONOFASICO": 0, "CONFERIR": 1}.get(p.status, 2), -p.receita))
    r.competencias = [meses[k] for k in sorted(meses) if meses[k].receita_monofasica or meses[k].receita_a_conferir]

    em_breve = [m for m in r.competencias if m.prescreve_em_breve and m.receita_monofasica]
    if em_breve:
        r.avisos.append(f"{len(em_breve)} competência(s) prescrevem nos próximos {ALERTA_DIAS} dias "
                        f"(a primeira em {em_breve[0].prazo_final:%d/%m/%Y}): o pedido precisa sair antes.")
    if r.fora_prescritas:
        r.avisos.append(f"{r.fora_prescritas} nota(s) ficaram de fora porque já passaram de {PRAZO_ANOS} anos "
                        "(CTN, art. 168).")
    if r.fora_2027:
        r.avisos.append(f"{r.fora_2027} nota(s) de 2027 em diante ficaram de fora: o PIS e a Cofins deixam de existir "
                        "(LC 214/2025, art. 542).")
    if r.notas_ignoradas:
        r.avisos.append(f"{r.notas_ignoradas} nota(s) não são vendas da empresa analisada e ficaram de fora.")
    return r
