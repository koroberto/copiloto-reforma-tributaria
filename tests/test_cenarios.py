"""Cenários de alíquota aprovados e alíquota por enquadramento (REQ-31 a REQ-33)."""

from decimal import Decimal

import pytest

from copiloto import cenarios


def test_REQ31_so_os_cenarios_aprovados_com_fonte():
    todos = cenarios.carregar()
    assert [c.id for c in todos] == ["2027-base", "2027-baixo", "2027-alto", "2033-cgibs", "2033-conservador"]
    assert all(c.fonte for c in todos)
    assert [c.id for c in todos if c.indicativo] == ["2033-cgibs", "2033-conservador"]


def test_REQ31_numeros_aprovados_de_2027():
    base, baixo, alto = cenarios.carregar()[:3]
    assert (base.cbs, baixo.cbs, alto.cbs) == (Decimal("11.2"), Decimal("10.68"), Decimal("11.32"))
    assert base.ibs == baixo.ibs == alto.ibs == Decimal("0.1")


def test_REQ31_cenario_pelo_id():
    assert cenarios.obter("2027-base").ano == 2027
    with pytest.raises(KeyError):
        cenarios.obter("2027-inventado")


@pytest.mark.parametrize("enquadramento, cbs, ibs", [
    ("ALIQUOTA_ZERO", "0", "0"),
    ("REDUCAO_60", "4.48", "0.04"),       # 40% de 11,2 e de 0,1
    ("PADRAO", "11.2", "0.1"),
])
def test_REQ32_aliquota_pelo_enquadramento(enquadramento, cbs, ibs):
    a = cenarios.aliquotas(cenarios.obter("2027-base"), enquadramento)
    assert (a.cbs, a.ibs, a.motivo) == (Decimal(cbs), Decimal(ibs), "")


@pytest.mark.parametrize("enquadramento, trecho", [
    ("REGIME_ESPECIFICO", "regime específico"),
    ("REVISAO_HUMANA", "decidido"),
    ("", "decidido"),
])
def test_REQ33_sem_aliquota_e_com_motivo(enquadramento, trecho):
    a = cenarios.aliquotas(cenarios.obter("2027-base"), enquadramento)
    assert a.cbs is None and a.ibs is None and trecho in a.motivo
