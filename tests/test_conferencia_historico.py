"""Histórico da conferência mensal no banco (REQ-109 a REQ-113, REQ-119; INV-2).

A análise liberada dos testes é montada com as decisões de exemplos/gabarito-cadastro-exemplo.csv, todas do
contador: assim ela já sai com a planilha liberada (REQ-39). Os XMLs com defeito, sem chave, de outro mês e
grandes demais são gerados aqui, nunca gravados em exemplos/.
"""

import csv
import sqlite3
from pathlib import Path

import pytest

from copiloto import banco
from copiloto import conferencia_historico as ch
from copiloto import lote as lt
from copiloto.conferencia_mensal import O_QUE_FAZER, SITUACOES

NOTAS = Path(__file__).resolve().parent.parent / "exemplos" / "notas-mes-exemplo"
GABARITO = lt.EXEMPLOS / "gabarito-cadastro-exemplo.csv"


def xmls_do_exemplo() -> list[tuple[str, bytes]]:
    return [(p.name, p.read_bytes()) for p in sorted(NOTAS.glob("*.xml"))]


def nota_de_outubro() -> tuple[str, bytes]:
    """A NF-e 101 emitida em outubro, com outra chave de acesso."""
    xml = (NOTAS / "nfe-101.xml").read_bytes()
    return "nfe-101-outubro.xml", xml.replace(b'Id="NFe352611', b'Id="NFe352610').replace(b"2026-11-", b"2026-10-")


def linhas_gabarito() -> list[dict]:
    with GABARITO.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=";"))


def analise(con, empresa_id, chave="gabarito", linhas=None, pendente=False):
    """Grava uma análise com as decisões das linhas (do gabarito, se não vierem). pendente=True deixa o último
    item sem decisão, e a planilha fica presa (análise não liberada)."""
    linhas = linhas or linhas_gabarito()
    itens = lt.preparar([{"codigo": l["codigo"], "descricao": l["descricao"], "ncm": l["ncm"]} for l in linhas])
    for item, linha in zip(itens, linhas):
        item.decisao, item.cclasstrib, item.decidido_por = linha["enquadramento"], linha["cclasstrib"], "contador"
    if pendente:
        itens[-1].decisao = itens[-1].cclasstrib = itens[-1].decidido_por = ""
    banco.salvar_cadastro(con, empresa_id, chave, "PLANILHA", f"{chave}.csv", "gravada", [], itens)


def leite_200034() -> dict:
    """O produto 1003 decidido de novo com o código que saiu na nota 102."""
    leite = next(l for l in linhas_gabarito() if l["codigo"] == "1003")
    return {**leite, "enquadramento": "REDUCAO_60", "cclasstrib": "200034"}


@pytest.fixture
def con(tmp_path):
    return banco.conectar(tmp_path / "c.db")


@pytest.fixture
def empresa(con):
    eid = banco.obter_empresa(con, "Distribuidora fictícia (exemplo)")
    analise(con, eid)
    return eid


def bloco(con, empresa_id, competencia="2026-11"):
    return next(b for b in ch.listar_competencias(con, empresa_id) if b["competencia"] == competencia)


def situacao_do_item(con, empresa_id, nota, item=1, competencia="2026-11"):
    d = ch.detalhe_competencia(con, empresa_id, competencia)
    achado = [i for i in d["itens"] if i["nota"] == nota and i["item"] == item]
    return achado[0]["situacao"] if achado else "OK"     # o detalhe só traz os itens fora do OK


def contar(con, tabela):
    return con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]


# ---------------------------------------------------------------- REQ-109

def test_REQ109_exemplo_do_mes_gravado_com_os_erros_plantados(con, empresa):
    r = ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert r["nao_lidos"] == []
    assert [b["competencia"] for b in r["resumo"]] == ["2026-11"]
    b = bloco(con, empresa)
    assert (b["notas"], b["itens"]) == (6, 14)
    assert b["contagens"] == {"OK": 9, "CCLASSTRIB_DIVERGENTE": 1, "CCLASSTRIB_AUSENTE": 1, "CODIGO_INEXISTENTE": 1,
                              "PRODUTO_SEM_ENQUADRAMENTO": 2}
    assert b["tudo_certo"] is False and r["resumo"][0]["contagens"] == b["contagens"]
    d = ch.detalhe_competencia(con, empresa, "2026-11")
    fora = {(i["nota"], i["item"]): i["situacao"] for i in d["itens"]}
    assert fora == {("102", 1): "CCLASSTRIB_DIVERGENTE", ("103", 1): "CCLASSTRIB_AUSENTE",
                    ("104", 1): "CODIGO_INEXISTENTE", ("105", 1): "PRODUTO_SEM_ENQUADRAMENTO",
                    ("106", 1): "PRODUTO_SEM_ENQUADRAMENTO"}
    leite = next(i for i in d["itens"] if i["nota"] == "102")
    assert (leite["cclasstrib_emitido"], leite["cclasstrib_aprovado"]) == ("200034", "200003")
    assert [(p["codigo"], p["notas"]) for p in d["produtos_novos"]] == [("1035", ["105", "106"])]
    assert d["nao_lidos"] == []
    gravadas = con.execute("SELECT modelo, numero, competencia FROM nota_fiscal ORDER BY numero").fetchall()
    assert gravadas[-2:] == [("65", "105", "2026-11"), ("55", "106", "2026-11")]


def test_REQ109_xml_com_defeito_e_nota_sem_chave_viram_nao_lidos(con, empresa):
    sem_chave = (NOTAS / "nfe-101.xml").read_bytes().replace(
        b' Id="NFe35261100000000000100550010000001011000001010"', b"")
    r = ch.gravar_envio(con, empresa, xmls_do_exemplo() + [("quebrado.xml", b"<nfeProc><NFe><infNFe"),
                                                           ("sem-chave.xml", sem_chave)])
    assert [n["arquivo"] for n in r["nao_lidos"]] == ["quebrado.xml", "sem-chave.xml"]
    assert all(n["motivo"] for n in r["nao_lidos"]) and "chave" in r["nao_lidos"][1]["motivo"]
    assert (bloco(con, empresa)["notas"], bloco(con, empresa)["itens"]) == (6, 14)
    assert [n["arquivo"] for n in ch.detalhe_competencia(con, empresa, "2026-11")["nao_lidos"]] == [
        "quebrado.xml", "sem-chave.xml"]


# ---------------------------------------------------------------- REQ-110

def test_REQ110_reenvio_substitui_a_nota_e_os_itens(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert (contar(con, "nota_fiscal"), contar(con, "item_nota")) == (6, 14)
    b = bloco(con, empresa)
    assert (b["notas"], b["itens"], b["contagens"]["OK"]) == (6, 14, 9)


def test_REQ110_mesma_chave_em_duas_empresas(con, empresa):
    outra = banco.obter_empresa(con, "Outra empresa")
    analise(con, outra, "gabarito-b")
    nota_102 = [("nfe-102.xml", (NOTAS / "nfe-102.xml").read_bytes())]
    ch.gravar_envio(con, empresa, nota_102)
    ch.gravar_envio(con, outra, nota_102)
    corrigida = [("nfe-102.xml", nota_102[0][1].replace(b"<cClassTrib>200034", b"<cClassTrib>200003"))]
    ch.gravar_envio(con, empresa, corrigida)
    assert situacao_do_item(con, empresa, "102") == "OK"
    assert situacao_do_item(con, outra, "102") == "CCLASSTRIB_DIVERGENTE"
    assert contar(con, "nota_fiscal") == 2


# ---------------------------------------------------------------- REQ-111

def test_REQ111_decisao_mais_nova_de_analise_liberada_vale(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert situacao_do_item(con, empresa, "102") == "CCLASSTRIB_DIVERGENTE"
    analise(con, empresa, "nova", [leite_200034()])
    aprovado = ch.enquadramento_aprovado(con, empresa)
    assert len(aprovado) == 34                                   # uma linha por produto
    assert next(l for l in aprovado if l["codigo"] == "1003")["cclasstrib"] == "200034"
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert situacao_do_item(con, empresa, "102") == "OK"


def test_REQ111_decisao_de_analise_nao_liberada_nao_conta(con, empresa):
    arroz = next(l for l in linhas_gabarito() if l["codigo"] == "1001")
    analise(con, empresa, "em-revisao", [leite_200034(), arroz], pendente=True)
    assert next(l for l in ch.enquadramento_aprovado(con, empresa) if l["codigo"] == "1003")["cclasstrib"] == "200003"
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert situacao_do_item(con, empresa, "102") == "CCLASSTRIB_DIVERGENTE"


def test_REQ111_aprovados_pela_regra_sem_conferir_nao_liberam(con):
    eid = banco.obter_empresa(con, "Só com regra")
    itens = lt.preparar([{"codigo": "1001", "descricao": "ARROZ BRANCO TIPO 1 5KG", "ncm": "1006.30.21"}])
    itens[0].decisao, itens[0].cclasstrib, itens[0].decidido_por = "ALIQUOTA_ZERO", "200003", "automático"
    banco.salvar_cadastro(con, eid, "regra", "PLANILHA", "x.csv", "gravada", [], itens)
    with pytest.raises(ch.SemAnaliseLiberada):
        ch.enquadramento_aprovado(con, eid)
    banco.registrar_conferencia(con, "regra", True)
    assert [l["codigo"] for l in ch.enquadramento_aprovado(con, eid)] == ["1001"]


# ---------------------------------------------------------------- REQ-112

def test_REQ112_sem_analise_liberada_recusa_e_nao_grava(con):
    eid = banco.obter_empresa(con, "Em revisão")
    analise(con, eid, "em-revisao", pendente=True)
    with pytest.raises(ch.SemAnaliseLiberada, match="terminar e liberar a análise"):
        ch.gravar_envio(con, eid, xmls_do_exemplo())
    assert (contar(con, "envio_nota"), contar(con, "nota_fiscal"), contar(con, "item_nota")) == (0, 0, 0)
    assert ch.listar_competencias(con, eid) == []


# ---------------------------------------------------------------- REQ-113

def test_REQ113_competencias_da_mais_recente_para_a_mais_antiga(con, empresa):
    ch.gravar_envio(con, empresa, [nota_de_outubro()])
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    lista = ch.listar_competencias(con, empresa)
    assert [b["competencia"] for b in lista] == ["2026-11", "2026-10"]
    assert (lista[1]["notas"], lista[1]["itens"], lista[1]["tudo_certo"]) == (1, 3, True)
    assert lista[0]["produtos_novos"] == 1 and lista[0]["enviado_em"]
    for b in lista:
        assert all(p["o_que_fazer"] == O_QUE_FAZER[p["situacao"]] and p["situacao_em_palavras"]
                   for p in b["pendencias"])
    assert ch.detalhe_competencia(con, empresa, "2026-09") is None


def test_REQ113_resultado_fica_como_no_envio(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    antes = ch.detalhe_competencia(con, empresa, "2026-11")
    analise(con, empresa, "nova", [leite_200034()])        # decisão muda depois do envio
    assert ch.detalhe_competencia(con, empresa, "2026-11") == antes
    assert situacao_do_item(con, empresa, "102") == "CCLASSTRIB_DIVERGENTE"


def test_REQ113_situacao_em_palavras_e_o_que_fazer(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    for i in ch.detalhe_competencia(con, empresa, "2026-11")["itens"]:
        assert i["situacao"] in SITUACOES and i["situacao"] != "OK"
        assert i["situacao_em_palavras"] and i["situacao"] not in i["situacao_em_palavras"]
        assert i["o_que_fazer"] == O_QUE_FAZER[i["situacao"]]


# ---------------------------------------------------------------- REQ-119

def test_REQ119_planilha_dos_produtos_novos_no_formato_da_nova_analise(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    planilha = ch.produtos_novos_csv(con, empresa, "2026-11")
    assert planilha.startswith("﻿".encode()) and planilha.decode("utf-8-sig").splitlines()[0] == "codigo;descricao;ncm"
    linhas = lt.ler_planilha(planilha, "produtos-novos.csv")
    assert [(l["codigo"], l["descricao"]) for l in linhas] == [("1035", "GRANOLA COM CASTANHAS 800G")]
    assert lt.preparar(linhas)[0].erros == []
    assert ch.produtos_novos_csv(con, empresa, "2026-01") is None


# ---------------------------------------------------------------- INV-2 e banco antigo

def test_INV2_envio_nao_mexe_em_produto_cadastro_nem_enquadramento(con, empresa):
    def foto():
        return [con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("produto", "cadastro", "enquadramento")]
    antes = foto()
    ch.gravar_envio(con, empresa, xmls_do_exemplo() + [nota_de_outubro()])
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    assert foto() == antes


def test_REQ109_banco_antigo_ganha_as_tabelas_da_conferencia_sem_perder_analises(tmp_path):
    arquivo = tmp_path / "antigo.db"
    con = banco.conectar(arquivo)
    eid = banco.obter_empresa(con, "Distribuidora fictícia (exemplo)")
    analise(con, eid)
    con.close()
    # volta nota_fiscal e item_nota ao formato previsto de antes (chave única no banco todo, sem envio)
    velho = sqlite3.connect(arquivo)
    velho.executescript("""PRAGMA foreign_keys = OFF;
        DROP TABLE item_nota; DROP TABLE nota_fiscal; DROP TABLE envio_nota;
        CREATE TABLE nota_fiscal (id INTEGER PRIMARY KEY, empresa_id INTEGER NOT NULL REFERENCES empresa(id),
            chave TEXT NOT NULL UNIQUE, direcao TEXT NOT NULL CHECK (direcao IN ('ENTRADA', 'SAIDA')),
            data_emissao TEXT, uf_origem TEXT, uf_destino TEXT);
        CREATE TABLE item_nota (id INTEGER PRIMARY KEY, nota_id INTEGER NOT NULL REFERENCES nota_fiscal(id),
            produto_id INTEGER REFERENCES produto(id), numero INTEGER NOT NULL, codigo TEXT, descricao TEXT, ncm TEXT,
            cfop TEXT, gtin TEXT, unidade TEXT, quantidade TEXT, valor TEXT, icms TEXT, ipi TEXT, pis TEXT,
            cofins TEXT, cclasstrib_emitido TEXT, UNIQUE (nota_id, numero));""")
    velho.commit()
    velho.close()

    con = banco.conectar(arquivo)
    assert {"envio_id", "competencia", "modelo", "numero"} <= {c[1] for c in con.execute("PRAGMA table_info(nota_fiscal)")}
    assert {"situacao", "cclasstrib_aprovado"} <= {c[1] for c in con.execute("PRAGMA table_info(item_nota)")}
    assert len(banco.carregar_cadastro(con, "gabarito")["itens"]) == 34
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    ch.gravar_envio(con, eid, xmls_do_exemplo())
    assert bloco(con, eid)["itens"] == 14
    banco.conectar(arquivo)                                   # abrir de novo não refaz nem apaga
    assert contar(con, "nota_fiscal") == 6


# ---------------------------------------------------------------- casos achados pelo teste de mutação

def test_REQ113_detalhe_so_da_competencia_e_pendencias_na_ordem_de_prioridade(con, empresa):
    ch.gravar_envio(con, empresa, [nota_de_outubro()])
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    outubro = ch.detalhe_competencia(con, empresa, "2026-10")
    assert (outubro["competencia"], outubro["itens"], outubro["produtos_novos"]) == ("2026-10", [], [])
    novembro = ch.detalhe_competencia(con, empresa, "2026-11")
    assert [i["situacao"] for i in novembro["itens"]] == [
        "CCLASSTRIB_DIVERGENTE", "CCLASSTRIB_AUSENTE", "CODIGO_INEXISTENTE", "PRODUTO_SEM_ENQUADRAMENTO",
        "PRODUTO_SEM_ENQUADRAMENTO"]
    assert novembro["produtos_novos"][0]["cclasstrib_emitido"] == "000001"


def test_REQ113_nao_lidos_de_todos_os_envios_da_competencia(con, empresa):
    xmls = xmls_do_exemplo()
    ch.gravar_envio(con, empresa, xmls[:3] + [("um.xml", b"<a")])
    ch.gravar_envio(con, empresa, xmls[3:] + [("dois.xml", b"<b")])
    assert [n["arquivo"] for n in ch.detalhe_competencia(con, empresa, "2026-11")["nao_lidos"]] == ["um.xml", "dois.xml"]


def test_REQ113_nota_sem_data_fica_no_fim_e_nota_sem_item_conta(con, empresa):
    sem_data = (NOTAS / "nfe-102.xml").read_bytes().replace(b"<dhEmi>2026-11-07T10:00:00-03:00</dhEmi>", b"")
    sem_item = (NOTAS / "nfe-103.xml").read_bytes()
    sem_item = sem_item[:sem_item.index(b"<det ")] + sem_item[sem_item.rindex(b"</det>") + 6:]
    ch.gravar_envio(con, empresa, [("sem-data.xml", sem_data), ("sem-item.xml", sem_item), nota_de_outubro()])
    lista = ch.listar_competencias(con, empresa)
    assert [b["competencia"] for b in lista] == ["2026-11", "2026-10", "sem data"]
    assert (lista[0]["notas"], lista[0]["itens"]) == (1, 0)


def test_REQ105_REQ113_produtos_novos_sem_codigo_pelo_ncm_e_descricao(con, empresa):
    xml = (NOTAS / "nfe-106.xml").read_bytes()
    sem_codigo = xml.replace(b"<cProd>1035</cProd>", b"<cProd></cProd>")
    outra = sem_codigo.replace(b'Id="NFe352611', b'Id="NFe352699').replace(b"<nNF>106<", b"<nNF>107<").replace(
        b"GRANOLA COM CASTANHAS 800G", b"Granola  com castanhas 800g")
    nova = sem_codigo.replace(b'Id="NFe352611', b'Id="NFe352698').replace(b"<nNF>106<", b"<nNF>108<").replace(
        b"GRANOLA COM CASTANHAS 800G", b"AVEIA EM FLOCOS 500G")
    ch.gravar_envio(con, empresa, [("a.xml", sem_codigo), ("b.xml", outra), ("c.xml", nova)])
    novos = ch.detalhe_competencia(con, empresa, "2026-11")["produtos_novos"]
    assert [(p["descricao"], p["ncm"], p["notas"]) for p in novos] == [
        ("GRANOLA COM CASTANHAS 800G", "19042000", ["106", "107"]), ("AVEIA EM FLOCOS 500G", "19042000", ["108"])]
    assert ch.produtos_novos_csv(con, empresa, "2026-11").endswith(b"\r\n")


def test_REQ109_campos_gravados_da_nota_e_do_item(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    nota = con.execute("SELECT direcao, data_emissao, uf_origem, uf_destino FROM nota_fiscal WHERE numero = '102'").fetchone()
    assert nota == ("SAIDA", "2026-11-07T10:00:00-03:00", "SP", "SP")
    leite_id = con.execute("SELECT id FROM produto WHERE codigo = '1003'").fetchone()[0]
    assert con.execute("SELECT i.produto_id, i.quantidade, i.valor, i.icms, i.ipi, i.pis, i.cofins, i.gtin, i.unidade, "
                       "i.cfop FROM item_nota i JOIN nota_fiscal n ON n.id = i.nota_id "
                       "WHERE n.numero = '102' AND i.numero = 1").fetchone() == (
        leite_id, "48.0000", "229.92", "41.39", "0", "0", "0", None, "UN", "5102")
    itens = {(i["nota"], i["item"]): i for i in ch.detalhe_competencia(con, empresa, "2026-11")["itens"]}
    leite, ovos, granola = itens[("102", 1)], itens[("103", 1)], itens[("105", 1)]
    assert (leite["modelo"], leite["cst_emitido"], leite["enquadramento_aprovado"], leite["codigo_aprovado"],
            leite["casou_por"]) == ("55", "200", "ALIQUOTA_ZERO", "1003", "codigo")
    assert (ovos["cst_emitido"], ovos["cclasstrib_emitido"]) == ("", "")
    assert (granola["modelo"], granola["codigo_aprovado"], granola["casou_por"]) == ("65", "", "")
    devolucao = (NOTAS / "nfe-101.xml").read_bytes().replace(b"<tpNF>1</tpNF>", b"<tpNF>0</tpNF>")
    ch.gravar_envio(con, empresa, [("devolucao.xml", devolucao)])
    assert con.execute("SELECT direcao FROM nota_fiscal WHERE numero = '101'").fetchone() == ("ENTRADA",)


def test_REQ109_nota_sem_chave_tambem_e_barrada_na_gravacao(con, empresa):
    from copiloto.conferencia_mensal import ler_notas
    notas, _ = ler_notas([("x.xml", (NOTAS / "nfe-101.xml").read_bytes().replace(
        b' Id="NFe35261100000000000100550010000001011000001010"', b""))])
    r = ch.gravar_notas(con, empresa, 1, notas, [])
    assert r["nao_lidos"] == [{"arquivo": "nota 101", "motivo": ch.SEM_CHAVE}]
    assert contar(con, "nota_fiscal") == 0


def test_REQ109_nota_com_numero_de_item_repetido_ou_ausente_vai_para_nao_lidos(con, empresa):
    repetido = (NOTAS / "nfe-102.xml").read_bytes().replace(b'<det nItem="2">', b'<det nItem="1">')
    sem_numero = (NOTAS / "nfe-103.xml").read_bytes().replace(b'<det nItem="1">', b"<det>")
    xmls = [x for x in xmls_do_exemplo() if x[0] not in ("nfe-102.xml", "nfe-103.xml")]
    r = ch.gravar_envio(con, empresa, xmls + [("repetido.xml", repetido), ("sem-numero.xml", sem_numero)])
    assert r["nao_lidos"] == [{"arquivo": "repetido.xml", "motivo": ch.ITEM_REPETIDO},
                              {"arquivo": "sem-numero.xml", "motivo": ch.ITEM_REPETIDO}]
    assert (bloco(con, empresa)["notas"], bloco(con, empresa)["itens"]) == (4, 10)


def test_REQ109_item_casado_por_ncm_e_descricao_fica_ligado_ao_produto(con, empresa):
    ch.gravar_envio(con, empresa, xmls_do_exemplo())
    acucar = con.execute("SELECT id FROM produto WHERE codigo = '1005'").fetchone()[0]
    assert con.execute("SELECT produto_id, casou_por FROM item_nota WHERE codigo = 'AC-5'").fetchone() == (
        acucar, "ncm_descricao")


def test_REQ113_itens_ordenados_pelo_numero_da_nota(con, empresa):
    xml = (NOTAS / "nfe-102.xml").read_bytes()
    n999 = xml.replace(b"<nNF>102<", b"<nNF>999<")
    n1000 = xml.replace(b"<nNF>102<", b"<nNF>1000<").replace(b'Id="NFe352611', b'Id="NFe352697')
    ch.gravar_envio(con, empresa, [("a.xml", n1000), ("b.xml", n999)])
    assert [i["nota"] for i in ch.detalhe_competencia(con, empresa, "2026-11")["itens"]] == ["999", "1000"]
