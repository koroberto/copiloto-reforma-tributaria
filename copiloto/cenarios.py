"""Cenários de alíquota da CBS e do IBS aprovados (docs/cenarios-aliquotas.md) e a alíquota por enquadramento.

Os números ficam em dados/cenarios-aliquotas.json, cada um com a fonte. Este módulo não inventa alíquota: o que
não tem regra clara (regime específico, item em revisão) volta sem número e com o motivo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent.parent / "dados" / "cenarios-aliquotas.json"
FATOR = {"ALIQUOTA_ZERO": Decimal("0"), "REDUCAO_60": Decimal("0.4"), "PADRAO": Decimal("1")}


@dataclass(frozen=True)
class Cenario:
    id: str
    ano: int
    nome: str
    cbs: Decimal          # % cobrado no ano
    ibs: Decimal
    indicativo: bool
    fonte: str


@dataclass(frozen=True)
class Aliquotas:
    cbs: Decimal | None
    ibs: Decimal | None
    motivo: str = ""


@lru_cache(maxsize=1)
def carregar(arquivo: Path = ARQUIVO) -> tuple[Cenario, ...]:
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    return tuple(Cenario(c["id"], int(c["ano"]), c["nome"], Decimal(c["cbs"]), Decimal(c["ibs"]),
                         bool(c["indicativo"]), c["fonte"]) for c in dados["cenarios"])


def obter(cenario_id: str) -> Cenario:
    for c in carregar():
        if c.id == cenario_id:
            return c
    raise KeyError(f"Cenário não aprovado: {cenario_id}")


def aliquotas(cenario: Cenario, enquadramento: str) -> Aliquotas:
    """Alíquota de CBS e de IBS do produto no cenário, conforme o enquadramento decidido."""
    if enquadramento == "REGIME_ESPECIFICO":
        return Aliquotas(None, None, "Produto em regime específico: a alíquota não segue a regra geral.")
    if enquadramento not in FATOR:
        return Aliquotas(None, None, "Enquadramento ainda não decidido: revise o produto antes do cálculo.")
    f = FATOR[enquadramento]
    return Aliquotas((cenario.cbs * f).normalize() if f else Decimal("0"),
                     (cenario.ibs * f).normalize() if f else Decimal("0"))
