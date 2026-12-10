"""Conferência mensal das notas emitidas: cClassTrib emitido × enquadramento aprovado (REQ-102 a REQ-108)."""

from decimal import Decimal
from pathlib import Path

from copiloto.conferencia_mensal import (O_QUE_FAZER, SITUACOES, conferir_notas, conferir_xmls,
                                         ler_enquadramento_csv)
from copiloto.nfe import NFe, ItemNFe, TributacaoIBSCBS

EXEMPLO = Path(__file__).resolve().parent.parent / "exemplos" / "notas-mes-exemplo"

APROVADO = [
    {"codigo": "1001", "descricao": "ARROZ BRANCO TIPO 1 5KG", "ncm": "1006.30.21", "enquadramento": "ALIQUOTA_ZERO",
     "cclasstrib": "200003"},
    {"codigo": "1005", "descricao": "ACUCAR CRISTAL 5KG", "ncm": "1701.14.00", "enquadramento": "ALIQUOTA_ZERO",
     "cclasstrib": "200003"},
    {"codigo": "1024", "descricao": "SHAMPOO ANTICASPA 400ML", "ncm": "3305.10.00", "enquadramento": "PADRAO",
     "cclasstrib": "000001"},
    {"codigo": "1031", "descricao": "SHAMPOO INFANTIL 200ML", "ncm": "1006.30.21", "enquadramento": "",
     "cclasstrib": ""},  # linha ainda sem decisão
]


def item(codigo, descricao, ncm, cclasstrib, n=1):
    trib = TributacaoIBSCBS(cst="200" if cclasstrib.startswith("2") else "000", cclasstrib=cclasstrib) \
        if cclasstrib else None
    zero = Decimal("0")
    return ItemNFe(numero=n, codigo=codigo, descricao=descricao, ncm=ncm, cfop="5102", quantidade=Decimal("1"),
                   valor_produto=Decimal("10"), icms=zero, ipi=zero, pis=zero, cofins=zero, ibscbs=trib)


def nota(numero, itens, data="2026-11-05T10:00:00-03:00", modelo="55"):
    return NFe(chave=f"CHAVE{numero}", data_emissao=data, emitente_cnpj="00000000000100", uf_origem="SP",
               uf_destino="SP", itens=itens, modelo=modelo, numero=str(numero))


def so(resultado, campo="situacao"):
    return [i[campo] for i in resultado["itens"]]


def test_REQ102_casa_pelo_codigo_e_depois_por_ncm_e_descricao():
    r = conferir_notas([nota(1, [
        item("1001", "ARROZ TIPO 1 PACOTE 5 QUILOS", "10063021", "200003", 1),  # código acha, descrição diferente
        item("AC-5", "Açúcar   Cristal 5kg", "17011400", "200003", 2),           # código novo, NCM + descrição
        item("XYZ", "ACUCAR CRISTAL 5KG", "17019900", "200003", 3),              # descrição igual, NCM diferente
    ])], APROVADO)
    assert so(r, "casou_por") == ["codigo", "ncm_descricao", ""]
    assert so(r) == ["OK", "OK", "PRODUTO_SEM_ENQUADRAMENTO"]
    assert r["itens"][1]["codigo_aprovado"] == "1005"


def test_REQ103_ok_e_divergente_mostram_os_dois_codigos():
    r = conferir_notas([nota(7, [item("1001", "ARROZ", "10063021", "200003", 1),
                                 item("1024", "SHAMPOO", "33051000", "200035", 2)])], APROVADO)
    ok, diverge = r["itens"]
    assert ok["situacao"] == "OK"
    assert diverge["situacao"] == "CCLASSTRIB_DIVERGENTE"
    assert (diverge["cclasstrib_emitido"], diverge["cclasstrib_aprovado"]) == ("200035", "000001")
    assert diverge["enquadramento_aprovado"] == "PADRAO"
    assert (diverge["nota"], diverge["item"], diverge["competencia"]) == ("7", 2, "2026-11")


def test_REQ104_ausente_e_inexistente_valem_antes_das_outras():
    r = conferir_notas([nota(1, [
        item("1001", "ARROZ", "10063021", "", 1),          # aprovado, saiu sem código
        item("1001", "ARROZ", "10063021", "200099", 2),    # aprovado, código que não existe
        item("9999", "GRANOLA", "19042000", "", 3),        # produto novo e sem código
        item("9998", "AVEIA", "11041200", "999999", 4),    # produto novo e código inexistente
    ])], APROVADO)
    assert so(r) == ["CCLASSTRIB_AUSENTE", "CODIGO_INEXISTENTE", "CCLASSTRIB_AUSENTE", "CODIGO_INEXISTENTE"]
    # os produtos novos entram na lista mesmo quando a situação do item é outra
    assert [p["codigo"] for p in r["produtos_novos"]] == ["9999", "9998"]


def test_REQ105_produto_novo_uma_vez_so_e_linha_sem_decisao():
    r = conferir_notas([
        nota(10, [item("9999", "GRANOLA COM CASTANHAS 800G", "19042000", "000001", 1),
                  item("1031", "SHAMPOO INFANTIL 200ML", "10063021", "000001", 2)]),
        nota(11, [item("9999", "GRANOLA COM CASTANHAS 800G", "19042000", "000001", 1)]),
    ], APROVADO)
    assert so(r) == ["PRODUTO_SEM_ENQUADRAMENTO"] * 3
    novos = r["produtos_novos"]
    assert [(p["codigo"], p["descricao"], p["ncm"]) for p in novos] == [
        ("9999", "GRANOLA COM CASTANHAS 800G", "19042000"), ("1031", "SHAMPOO INFANTIL 200ML", "10063021")]
    assert novos[0]["notas"] == ["10", "11"]


def test_REQ106_resumo_por_competencia_com_o_que_fazer():
    r = conferir_notas([
        nota(1, [item("1001", "ARROZ", "10063021", "200003")], data="2026-10-30T09:00:00-03:00"),
        nota(2, [item("1001", "ARROZ", "10063021", "200034", 1), item("1001", "ARROZ", "10063021", "", 2)]),
        nota(3, [item("1024", "SHAMPOO", "33051000", "000001")]),
    ], APROVADO)
    outubro, novembro = r["resumo"]
    assert outubro["competencia"] == "2026-10" and novembro["competencia"] == "2026-11"
    assert (outubro["notas"], outubro["itens"], outubro["tudo_certo"], outubro["pendencias"]) == (1, 1, True, [])
    assert set(outubro["contagens"]) == set(SITUACOES) and outubro["contagens"]["OK"] == 1
    assert (novembro["notas"], novembro["itens"], novembro["tudo_certo"]) == (2, 3, False)
    assert novembro["contagens"] == {"OK": 1, "CCLASSTRIB_DIVERGENTE": 1, "CCLASSTRIB_AUSENTE": 1,
                                     "CODIGO_INEXISTENTE": 0, "PRODUTO_SEM_ENQUADRAMENTO": 0}
    assert [(p["situacao"], p["quantidade"]) for p in novembro["pendencias"]] == [
        ("CCLASSTRIB_DIVERGENTE", 1), ("CCLASSTRIB_AUSENTE", 1)]
    assert all(p["o_que_fazer"] == O_QUE_FAZER[p["situacao"]] for p in novembro["pendencias"])


def test_REQ106_texto_do_que_fazer_sem_jargao_para_cada_situacao():
    assert set(O_QUE_FAZER) == set(SITUACOES)
    for situacao, texto in O_QUE_FAZER.items():
        assert len(texto) > 30, situacao
        assert "_" not in texto, situacao  # nada de nome de situação ou de campo no texto para o cliente
    r = conferir_notas([nota(1, [item("1001", "ARROZ", "10063021", "")])], APROVADO)
    assert r["itens"][0]["o_que_fazer"] == O_QUE_FAZER["CCLASSTRIB_AUSENTE"]


def test_REQ106_nota_sem_data_fica_em_competencia_propria():
    r = conferir_notas([nota(1, [item("1001", "ARROZ", "10063021", "200003")], data="")], APROVADO)
    assert r["resumo"][0]["competencia"] == "sem data"


def test_REQ107_xml_com_defeito_vira_nao_lido_e_os_outros_sao_conferidos():
    arquivos = [("quebrado.xml", b"<nfeProc><NFe>"), ("outro.xml", b"<raiz/>"),
                ("nfe-101.xml", (EXEMPLO / "nfe-101.xml").read_bytes())]
    r = conferir_xmls(arquivos, APROVADO)
    assert [n["arquivo"] for n in r["nao_lidos"]] == ["quebrado.xml", "outro.xml"]
    assert all(n["motivo"] for n in r["nao_lidos"])
    assert len(r["itens"]) == 3 and r["resumo"][0]["notas"] == 1


def test_REQ108_le_a_planilha_que_o_copiloto_exporta():
    linhas = ler_enquadramento_csv((EXEMPLO / "enquadramento-aprovado.csv").read_bytes())
    assert len(linhas) == 30
    leite = next(l for l in linhas if l["codigo"] == "1003")
    assert (leite["descricao"], leite["ncm"], leite["enquadramento"], leite["cclasstrib"]) == (
        "LEITE UHT INTEGRAL 1L", "0401.20.10", "ALIQUOTA_ZERO", "200003")


# ---------------------------------------------------------------- exemplo do mês: todos os erros plantados

def _conferir_exemplo():
    enquadramento = ler_enquadramento_csv((EXEMPLO / "enquadramento-aprovado.csv").read_bytes())
    xmls = [(p.name, p.read_bytes()) for p in sorted(EXEMPLO.glob("*.xml"))]
    return conferir_xmls(xmls, enquadramento)


def test_REQ103_REQ104_REQ105_exemplo_acha_todos_os_erros_plantados():
    r = _conferir_exemplo()
    assert r["nao_lidos"] == []
    fora_do_ok = {(i["nota"], i["codigo"], i["situacao"]) for i in r["itens"] if i["situacao"] != "OK"}
    assert fora_do_ok == {
        ("102", "1003", "CCLASSTRIB_DIVERGENTE"),        # leite com 200034, aprovado 200003
        ("103", "1015", "CCLASSTRIB_AUSENTE"),           # ovos sem o grupo IBSCBS
        ("104", "1010", "CODIGO_INEXISTENTE"),           # creme dental com 200099
        ("105", "1035", "PRODUTO_SEM_ENQUADRAMENTO"),    # granola, produto novo
        ("106", "1035", "PRODUTO_SEM_ENQUADRAMENTO"),
    }
    acucar = next(i for i in r["itens"] if i["codigo"] == "AC-5")
    assert (acucar["situacao"], acucar["casou_por"], acucar["codigo_aprovado"]) == ("OK", "ncm_descricao", "1005")
    assert [(p["codigo"], p["notas"]) for p in r["produtos_novos"]] == [("1035", ["105", "106"])]


def test_REQ106_exemplo_resumo_do_mes():
    (mes,) = _conferir_exemplo()["resumo"]
    assert (mes["competencia"], mes["notas"], mes["itens"], mes["tudo_certo"]) == ("2026-11", 6, 14, False)
    assert mes["contagens"] == {"OK": 9, "CCLASSTRIB_DIVERGENTE": 1, "CCLASSTRIB_AUSENTE": 1,
                                "CODIGO_INEXISTENTE": 1, "PRODUTO_SEM_ENQUADRAMENTO": 2}
