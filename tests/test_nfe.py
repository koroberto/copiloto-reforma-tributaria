from decimal import Decimal
from pathlib import Path

import pytest

from copiloto.nfe import ler_nfe

FIXTURE = Path(__file__).parent / "fixtures" / "nfe-sintetica.xml"


def test_le_cabecalho():
    nota = ler_nfe(FIXTURE)
    assert nota.chave.startswith("3526")
    assert nota.uf_origem == "SP" and nota.uf_destino == "MG"
    assert len(nota.itens) == 2


def test_le_itens_e_tributos():
    arroz, furadeira = ler_nfe(FIXTURE).itens
    assert arroz.ncm == "10063021" and arroz.cfop == "6102"
    assert arroz.valor_produto == Decimal("250.00")
    assert arroz.icms == Decimal("30.00") and arroz.ipi == Decimal("0")
    assert furadeira.icms == Decimal("43.20")  # subgrupo ICMS20
    assert furadeira.ipi == Decimal("30.00")
    assert furadeira.pis + furadeira.cofins == Decimal("55.50")


def test_xml_que_nao_e_nfe(tmp_path):
    arquivo = tmp_path / "outro.xml"
    arquivo.write_text("<raiz/>")
    with pytest.raises(ValueError):
        ler_nfe(arquivo)


# ---------------------------------------------------------------- grupo IBSCBS da Reforma (REQ-100, REQ-101)

EXEMPLO_MES = Path(__file__).resolve().parent.parent / "exemplos" / "notas-mes-exemplo"


def test_REQ100_le_grupo_ibscbs_do_item():
    nota = ler_nfe(EXEMPLO_MES / "nfe-102.xml")
    assert (nota.modelo, nota.numero, nota.competencia) == ("55", "102", "2026-11")
    leite = nota.itens[0]
    assert leite.cst_ibscbs == "200" and leite.cclasstrib == "200034"
    t = leite.ibscbs
    assert t.base == Decimal("229.92")
    assert (t.p_ibs_uf, t.v_ibs_uf) == (Decimal("0.10"), Decimal("0.09"))
    assert (t.p_ibs_mun, t.v_ibs_mun) == (Decimal("0.00"), Decimal("0.00"))
    assert t.v_ibs == Decimal("0.09")
    assert (t.p_cbs, t.v_cbs) == (Decimal("0.90"), Decimal("0.83"))


def test_REQ100_nfce_modelo_65_e_grupo_sem_valores(tmp_path):
    nota = ler_nfe(EXEMPLO_MES / "nfce-105.xml")
    assert nota.modelo == "65" and nota.dest_cnpj == ""
    assert nota.itens[0].cclasstrib == "000001"
    # grupo IBSCBS só com CST e cClassTrib (gIBSCBS é opcional no leiaute): valores ficam None
    arquivo = tmp_path / "so-codigo.xml"
    arquivo.write_text(
        '<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe1"><ide><mod>65</mod></ide>'
        '<det nItem="1"><prod><cProd>X</cProd></prod><imposto><IBSCBS><CST>000</CST>'
        '<cClassTrib>000001</cClassTrib></IBSCBS></imposto></det></infNFe></NFe>')
    item = ler_nfe(arquivo).itens[0]
    assert item.cclasstrib == "000001" and item.ibscbs.base is None and item.ibscbs.v_cbs is None


def test_REQ101_item_sem_grupo_ibscbs_nao_e_erro():
    nota = ler_nfe(EXEMPLO_MES / "nfe-103.xml")
    ovos, refri = nota.itens
    assert ovos.ibscbs is None and ovos.cclasstrib == "" and ovos.cst_ibscbs == ""
    assert ovos.valor_produto == Decimal("357.00")
    assert refri.cclasstrib == "000001"
    # a nota sintética antiga (sem Reforma) continua sendo lida, só sem cClassTrib
    assert [i.cclasstrib for i in ler_nfe(FIXTURE).itens] == ["", ""]
    assert ler_nfe(FIXTURE).competencia == "2026-11"
