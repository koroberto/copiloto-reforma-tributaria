"""Testes do lote. O número no nome do teste é o requisito de docs/requisitos-ears.md."""

import csv
import io
from pathlib import Path

import pytest

from copiloto import lote
from copiloto.enquadramento import IAIndisponivel, conferir_resposta
from copiloto.lote import (AUTOMATICO, REVISAR, ItemLote, aplicar_decisao, aplicar_linhas, classificar_lote,
                           decidir, escolher_cclasstrib, exportar_csv, ler_planilha, ler_resposta_lote, ler_xmls,
                           montar_prompt_lote, preparar, resumo)
from copiloto.nfe import ler_nfe
from copiloto.tabela_oficial import Tratamento, conferir
from tests.test_tabela_oficial import sugestao

FIXTURES = Path(__file__).parent / "fixtures"


def exemplo_classificado():
    itens = preparar(ler_planilha(lote.CADASTRO_EXEMPLO.read_bytes(), lote.CADASTRO_EXEMPLO.name))
    assert classificar_lote(itens, "SIMULADA") == []
    return itens, {i.id: i for i in itens}


def item_com_resposta(descricao, ncm, resposta):
    """Um item verificado, com a resposta da IA já conferida, e a decisão automática ou fila."""
    item = preparar([{"descricao": descricao, "ncm": ncm}])[0]
    item.sugestao = conferir_resposta(resposta, "MANUAL")
    decidir(item)
    return item


def exportado(itens):
    return list(csv.reader(io.StringIO(exportar_csv(itens).decode("utf-8-sig")), delimiter=";"))


# ---- entrada

def test_REQ01_planilha_com_cabecalho_do_erp_em_qualquer_ordem():
    texto = "Linha de título do relatório\nNCM;Descrição do produto;Cód. Produto\n1006.30.21;Arroz 5 kg;A1\n;;\n"
    assert ler_planilha(texto.encode("cp1252"), "cadastro.csv") == [
        {"codigo": "A1", "descricao": "Arroz 5 kg", "ncm": "1006.30.21"}]


def test_REQ01_planilha_com_virgula_utf8_e_linha_curta():
    texto = "codigo,produto,ncm\n7,Café torrado 500 g,0901.21.00\n8,Açúcar 1 kg\n"
    assert ler_planilha(texto.encode("utf-8-sig"), "x.csv") == [
        {"codigo": "7", "descricao": "Café torrado 500 g", "ncm": "0901.21.00"},
        {"codigo": "8", "descricao": "Açúcar 1 kg", "ncm": ""}]


def test_REQ02_planilha_sem_descricao_avisa():
    with pytest.raises(ValueError, match="descrição"):
        ler_planilha(b"codigo;ncm\n1;10063021\n", "x.csv")


def test_REQ01_REQ06_xlsx_com_ncm_numerico_recupera_o_zero(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["Código", "Descrição", "NCM"])
    wb.active.append([10, "Leite UHT 1 L", 4012010])        # o Excel guardou o NCM como número
    wb.active.append([11, "Arroz 5 kg", 10063021.0])        # e às vezes como número decimal
    wb.active.append([12, None, None])
    arquivo = tmp_path / "cadastro.xlsx"
    wb.save(arquivo)
    linhas = ler_planilha(arquivo.read_bytes(), "cadastro.xlsx")
    assert [l["ncm"] for l in linhas] == ["4012010", "10063021", ""]
    leite = preparar(linhas)[0]
    assert leite.ncm == "04012010" and "zero à esquerda" in leite.observacao
    assert (leite.descricao, leite.ncm_informado) == ("Leite UHT 1 L", "4012010")


def test_REQ03_REQ04_xmls_sem_repetir_produto_e_xml_ruim_nao_para_o_lote():
    nota = (FIXTURES / "nfe-sintetica.xml").read_bytes()
    itens_da_nota = ler_nfe(FIXTURES / "nfe-sintetica.xml").itens
    linhas, falhas = ler_xmls([("ruim.xml", b"<nao-e-nfe/>"), ("a.xml", nota), ("b.xml", nota)])
    assert len(falhas) == 1 and falhas[0].startswith("ruim.xml")
    assert len(linhas) == len(itens_da_nota)
    assert linhas[0] == {"codigo": itens_da_nota[0].codigo, "descricao": itens_da_nota[0].descricao,
                         "ncm": itens_da_nota[0].ncm}


def test_REQ05_verificacao_de_cada_item():
    itens = preparar([{"descricao": "", "ncm": "10063021"}, {"descricao": "Escova", "ncm": "9603.21"},
                      {"descricao": "Arroz", "ncm": "1006.30.21"}])
    assert [bool(i.entrada) for i in itens] == [False, False, True]
    assert "8 dígitos" in itens[1].erros[0]
    decidir(itens[1])
    assert itens[1].status == REVISAR and itens[1].motivo.startswith("Entrada com problema:")


# ---- IA

def test_REQ07_prompt_do_lote_so_leva_itens_validos():
    itens = preparar([{"descricao": "Arroz", "ncm": "10063021"}, {"descricao": "", "ncm": ""}])
    prompt = montar_prompt_lote(itens)
    assert '1. "Arroz" | NCM: 1006.30.21' in prompt and "2." not in prompt.split("Produtos:")[1]
    assert "uma linha por produto" in prompt


def test_REQ08_REQ09_resposta_em_tabela_markdown_com_falta_e_categoria_estranha():
    texto = ("| nº | enquadramento | confiança | justificativa |\n|---|---|---|---|\n"
             "| 1 | ALIQUOTA_ZERO | alta | Arroz. |\n| 2 | ISENTO | alta | x |\n| 2 | PADRAO | alta | repetido |")
    sugs, avisos = ler_resposta_lote(texto, {1, 2, 3}, "MANUAL")
    assert sugs[1].enquadramento == "ALIQUOTA_ZERO"
    assert sugs[2].enquadramento == "REVISAO_HUMANA" and sugs[2].confianca == "baixa"
    assert any("repetido" in a for a in avisos) and any("não respondeu 1" in a for a in avisos)


def test_REQ10_integrada_por_blocos_e_bloco_com_falha(monkeypatch):
    monkeypatch.setattr(lote, "TAMANHO_BLOCO", 1)
    itens = preparar([{"descricao": "Arroz", "ncm": "10063021"}, {"descricao": "Shampoo", "ncm": "33051000"}])
    chamadas = []

    def falsa(prompt):
        chamadas.append(prompt)
        if "Shampoo" in prompt:
            raise IAIndisponivel("sem rede")
        return "1 | ALIQUOTA_ZERO | alta | Arroz da cesta básica."

    avisos = classificar_lote(itens, "INTEGRADA", chamar=falsa)
    assert len(chamadas) == 2 and any("sem rede" in a for a in avisos)
    assert itens[0].status == AUTOMATICO and itens[1].status == REVISAR


@pytest.mark.parametrize("ncm, motivo", [("10063021", "Sem sugestão da IA. A tabela oficial prevê para o NCM: "
                                                     "Anexo I, Anexo IX."),
                                         ("33051000", "Sem sugestão da IA.")])
def test_REQ10_sem_sugestao_vai_para_a_fila_com_os_anexos_possiveis(ncm, motivo):
    item = preparar([{"descricao": "Produto", "ncm": ncm}])[0]
    decidir(item)
    assert item.status == REVISAR and item.motivo == motivo


# ---- conferência e aprovação automática

def test_REQ11_reducao_que_so_vale_para_produtor_rural_nao_confirma():
    # Arroz aparece no Anexo IX (insumo agropecuário, 60%), mas isso depende de quem compra.
    nova, c = conferir(sugestao("REDUCAO_60"), "10063021")
    assert c.situacao == "DIVERGE" and nova.enquadramento == "REVISAO_HUMANA"
    assert "produtor rural" in c.mensagem


def test_REQ12_exemplo_aprova_27_e_manda_7_para_a_fila():
    itens, _ = exemplo_classificado()
    assert resumo(itens) == {"itens": 34, "automáticos": 27, "revisados": 0, "pendentes": 7, "dúvidas": 0}


@pytest.mark.parametrize("n, cclasstrib", [(1, "200003"), (6, "200034"), (9, "200035"), (15, "200014"),
                                           (24, "000001")])
def test_REQ12_automaticos_saem_com_o_cclasstrib(n, cclasstrib):
    _, por_id = exemplo_classificado()
    item = por_id[n]
    assert (item.status, item.cclasstrib, item.decidido_por) == (AUTOMATICO, cclasstrib, "automático")
    assert item.motivo == "Tabela oficial e IA de acordo."


@pytest.mark.parametrize("descricao, ncm, resposta, motivo", [
    ("Arroz 5 kg", "10063021", "enquadramento: ALIQUOTA_ZERO\nconfianca: media\njustificativa: Arroz.",
     "A IA ficou com confiança media."),
    ("Arroz 5 kg", "10063021", "enquadramento: ALIQUOTA_ZERO\nconfianca: alta",
     "A resposta veio com 2 linhas em vez de 3; só os campos foram aproveitados. A IA não justificou: "
     "confira antes de aceitar."),
    ("Gasolina comum", "27101259", "enquadramento: REGIME_ESPECIFICO\nconfianca: alta\njustificativa: Combustível.",
     "Regime específico: a tabela usada não cobre; confira e informe o cClassTrib."),
])
def test_REQ12_sem_os_quatro_sinais_nao_aprova_sozinho(descricao, ncm, resposta, motivo):
    item = item_com_resposta(descricao, ncm, resposta)
    assert item.status == REVISAR and item.motivo == motivo and item.decisao == ""


def test_REQ13_ncm_com_tratamento_fora_da_tabela_vai_para_a_fila():
    _, por_id = exemplo_classificado()
    assert por_id[13].motivo.startswith("Confira o produto: absorventes")   # fralda: a IA e a tabela concordam
    absorvente = por_id[14]                                                  # a IA disse zero; a tabela só tem o Anexo VIII
    assert absorvente.motivo.startswith("A IA sugeriu alíquota zero") and " Atenção: absorventes" in absorvente.motivo
    # REVISAO_HUMANA pedida pela própria IA não ganha o aviso, que é só para divergência com a tabela
    vago = item_com_resposta("Kit higiene", "96190000", "enquadramento: REVISAO_HUMANA\nconfianca: baixa\n"
                                                         "justificativa: Kit misto.")
    assert vago.motivo == "A IA pediu revisão: Kit misto."


def test_REQ14_ia_disse_padrao_mas_o_ncm_esta_num_anexo():
    _, por_id = exemplo_classificado()
    assert por_id[7].status == REVISAR and "Anexo I" in por_id[7].motivo     # margarina
    assert "não corresponde" in por_id[31].motivo                            # shampoo com NCM de arroz


# ---- decisão do contador e saída

def _t(codigo, reducao, anexo="VII"):
    return Tratamento(codigo, f"tratamento {codigo}", anexo, reducao, "0000")


@pytest.mark.parametrize("categoria, cands, esperado", [
    ("PADRAO", [], ("000001", "")),
    ("REGIME_ESPECIFICO", [_t("200034", 60.0)], ("", "")),
    ("REDUCAO_60", [_t("200034", 60.0), _t("200038", 60.0, "IX")], ("200034", "")),
    ("REDUCAO_60", [_t("200034", 60.0), _t("200035", 60.0, "VIII")],
     ("", "Mais de um cClassTrib possível (200034, 200035): escolha o que se aplica.")),
    ("REDUCAO_60", [_t("200038", 60.0, "IX")],
     ("", "O tratamento só vale numa operação específica: insumo agropecuário vendido a produtor rural.")),
    ("ALIQUOTA_ZERO", [_t("200034", 60.0)], ("", "A tabela oficial não tem cClassTrib para esta categoria neste NCM.")),
])
def test_REQ15_cclasstrib_so_e_preenchido_quando_ha_um_so(categoria, cands, esperado):
    assert escolher_cclasstrib(categoria, cands) == esperado


def test_REQ15_REQ16_REQ19_contador_resolve_a_fila_e_a_planilha_sai():
    itens, por_id = exemplo_classificado()
    erros = aplicar_linhas([
        {"nº": 34, "aceitar sugestão": True},                       # sem sugestão: erro, e a fila segue
        {"nº": 7, "decisão": "ALIQUOTA_ZERO"},                       # margarina: cClassTrib pela tabela
        {"nº": 13, "aceitar sugestão": True, "decisão": "REDUCAO_60",
         "observação": "fralda infantil, Anexo VIII"},             # a decisão escrita vale sobre o "aceitar"
        {"nº": 14, "decisão": "ALIQUOTA_ZERO"},                     # absorvente sem código: erro
        {"nº": 31, "aceitar sugestão": True},                       # REVISAO_HUMANA não se aceita
        {"nº": 32, "decisão": "PADRAO", "cClassTrib": "200003"},     # código incoerente
        {"nº": 33, "observação": "perguntar ao cliente o que é"},   # sem decisão: segue pendente
    ], por_id)
    assert erros == [
        "Item 34: não há sugestão da IA para aceitar; escolha a decisão.",
        "Item 14: Informe o cClassTrib (6 dígitos) para a redução.",
        "Item 31: a sugestão da IA foi REVISAO_HUMANA; escolha a decisão.",
        "Item 32: Para alíquota cheia o cClassTrib é 000001.",
    ]
    assert por_id[7].cclasstrib == "200003" and por_id[7].decidido_por == "contador"
    assert (por_id[13].decisao, por_id[13].cclasstrib, por_id[13].observacao) == (
        "REDUCAO_60", "200035", "fralda infantil, Anexo VIII")
    for n in (14, 31, 32, 33, 34):
        assert (por_id[n].decisao, por_id[n].cclasstrib, por_id[n].decidido_por) == ("", "", "")
    assert por_id[33].observacao == "perguntar ao cliente o que é"
    assert exportado(itens)[33][7] == "pendente"

    aplicar_linhas([{"nº": 14, "decisão": "ALIQUOTA_ZERO", "cClassTrib": "200013",
                     "observação": "absorvente, art. 147"},            # fora da tabela por NCM: motivo (REQ-77)
                    {"nº": 31, "decisão": "PADRAO", "observação": "NCM corrigido para 3305.10.00 no ERP"},
                    {"nº": 32, "decisão": "PADRAO"}, {"nº": 33, "decisão": "PADRAO"},
                    {"nº": 34, "decisão": "REDUCAO_60", "cClassTrib": "200035",
                     "observação": "escova dental, Anexo VIII; NCM a corrigir"}], por_id)
    assert resumo(itens)["pendentes"] == 0

    linhas = exportado(itens)
    assert linhas[0] == ["codigo", "descricao", "ncm", "enquadramento", "cclasstrib", "descricao_cclasstrib", "anexo",
                         "decidido_por", "sugestao_ia", "confianca_ia", "tabela_oficial", "motivo_revisao",
                         "observacao"]
    absorvente = next(l for l in linhas if l[0] == "1014")
    assert absorvente[3:5] == ["ALIQUOTA_ZERO", "200013"] and absorvente[7] == "contador"
    shampoo = next(l for l in linhas if l[0] == "1031")
    assert shampoo[4] == "000001" and shampoo[12] == "NCM corrigido para 3305.10.00 no ERP"
    arroz = next(l for l in linhas if l[0] == "1001")
    assert arroz == ["1001", "ARROZ BRANCO TIPO 1 5KG", "1006.30.21", "ALIQUOTA_ZERO", "200003",
                     "Vendas de produtos destinados à alimentação humana (Anexo I)", "I", "automático",
                     "ALIQUOTA_ZERO", "alta", "CONFERE", "", ""]


def test_REQ16_decisao_recusada_nao_apaga_a_observacao():
    item = ItemLote(1, "", "Fralda", "96190000", observacao="anotação anterior")
    assert aplicar_decisao(item, "PADRAO", "200035") == "Para alíquota cheia o cClassTrib é 000001."
    assert item.observacao == "anotação anterior" and item.decisao == ""
    assert aplicar_decisao(item, "PADRAO") is None and item.observacao == "anotação anterior"


def test_REQ17_automatico_alterado_passa_a_ser_do_contador():
    _, por_id = exemplo_classificado()
    aplicar_linhas([{"nº": 1, "decisão": "ALIQUOTA_ZERO", "cClassTrib": "200003"},
                    {"nº": 24, "decisão": "REDUCAO_60", "cClassTrib": "200035",
                     "observação": "conferido pelo contador"}], por_id)
    assert por_id[1].decidido_por == "automático" and por_id[24].decidido_por == "contador"


def test_REQ18_pendentes_contam_ate_a_fila_zerar():
    itens, por_id = exemplo_classificado()
    aplicar_linhas([{"nº": 13, "aceitar sugestão": True}], por_id)
    assert resumo(itens) == {"itens": 34, "automáticos": 27, "revisados": 1, "pendentes": 6, "dúvidas": 0}


# ------------------------------------------------- modo Simulada na consulta de um produto (REQ-20, REQ-21)

def test_REQ20_produto_do_cadastro_de_exemplo_tem_resposta_gravada_mesmo_digitado_diferente():
    from copiloto.enquadramento import verificar_entrada
    entrada = verificar_entrada("Margarina com sal 500 g", "1517.10.00").entrada
    s = lote.sugestao_simulada(entrada)
    assert s.origem == "SIMULADA"
    assert s.enquadramento == "PADRAO"  # o erro real do Gemini, que a tabela oficial pega depois


def test_REQ20_caso_de_teste_com_acento_e_caixa_diferentes():
    from copiloto.enquadramento import verificar_entrada
    entrada = verificar_entrada("SABONETE EM BARRA 90G", "34011190").entrada
    assert lote.sugestao_simulada(entrada).enquadramento == "REDUCAO_60"


def test_REQ21_produto_sem_gravacao_explica_que_e_demonstracao():
    from copiloto.enquadramento import verificar_entrada
    entrada = verificar_entrada("Parafuso sextavado 10 mm", "7318.15.00").entrada
    with pytest.raises(IAIndisponivel) as erro:
        lote.sugestao_simulada(entrada)
    assert "demonstração" in str(erro.value)
    assert "Manual" in str(erro.value)


def test_REQ20_lista_de_produtos_de_demonstracao_tem_exemplo_e_casos_de_teste():
    produtos = lote.produtos_simulados()
    assert len(produtos) == 6 + 34
    assert ("MARGARINA COM SAL 500G", "1517.10.00") in produtos


# ---------------------------------------------------------------- SPED (registro 0200)

SPED_EXEMPLO = Path(__file__).resolve().parent.parent / "exemplos" / "efd-distribuidora-ficticia.txt"


def test_REQ22_sped_traz_codigo_descricao_e_ncm_do_0200():
    linhas, avisos = lote.ler_sped(SPED_EXEMPLO.read_bytes())
    assert linhas[0] == {"codigo": "1001", "descricao": "ARROZ BRANCO TIPO 1 5KG", "ncm": "10063021"}
    assert len(linhas) == 34


def test_REQ22_sped_reconhecido_pelo_conteudo_e_em_cp1252():
    texto = "|0000|017|0|01102026|31102026|EMPRESA|\r\n|0200|7|AÇÚCAR CRISTAL 1KG|||UN|00|17019900||||||\r\n"
    conteudo = texto.encode("cp1252")
    assert lote.eh_sped(conteudo) and not lote.eh_sped("codigo;descricao;ncm\n".encode())
    linhas, _ = lote.ler_sped(conteudo)
    assert linhas == [{"codigo": "7", "descricao": "AÇÚCAR CRISTAL 1KG", "ncm": "17019900"}]


def test_REQ23_sped_deixa_fora_o_que_a_empresa_nao_vende_e_avisa():
    linhas, avisos = lote.ler_sped(SPED_EXEMPLO.read_bytes())
    codigos = {l["codigo"] for l in linhas}
    assert not codigos & {"9001", "9002", "9003"}
    assert len(avisos) == 1 and "3 itens" in avisos[0]
    assert "uso e consumo" in avisos[0] and "ativo imobilizado" in avisos[0] and "serviço" in avisos[0]


@pytest.mark.parametrize("tipo, entra", [("00", True), ("04", True), ("05", True), ("99", True), ("", True),
                                         ("01", False), ("02", False), ("03", False), ("06", False),
                                         ("07", False), ("08", False), ("09", False), ("10", False)])
def test_REQ23_tipos_de_item(tipo, entra):
    texto = f"|0000|017|0|\n|0200|1|PRODUTO|||UN|{tipo}|10063021|\n"
    linhas, avisos = lote.ler_sped(texto.encode())
    assert (len(linhas) == 1) is entra and (len(avisos) == 0) is entra


def test_REQ24_sped_com_item_repetido_conta_uma_vez():
    linhas, _ = lote.ler_sped(SPED_EXEMPLO.read_bytes())
    assert [l["codigo"] for l in linhas].count("1001") == 1


def test_REQ25_sped_sem_0200_recusa():
    with pytest.raises(ValueError, match="cadastro de itens"):
        lote.ler_sped(b"|0000|017|0|01102026|31102026|EMPRESA|\n|9999|2|\n")


# ---------------------------------------------------------------- conferência dos aprovados pela regra

def _exemplo_classificado():
    itens = lote.preparar(lote.ler_planilha(lote.CADASTRO_EXEMPLO.read_bytes(), lote.CADASTRO_EXEMPLO.name))
    lote.classificar_lote(itens, "SIMULADA")
    return itens


def test_REQ39_planilha_bloqueada_com_fila_ou_sem_conferencia():
    itens = _exemplo_classificado()
    ok, motivo = lote.pronto_para_exportar(itens, automaticos_conferidos=True)
    assert not ok and "7" in motivo
    for i in itens:
        if not i.decisao:
            assert aplicar_decisao(i, "PADRAO", "") is None
    ok, motivo = lote.pronto_para_exportar(itens, automaticos_conferidos=False)
    assert not ok and "27" in motivo and "regra" in motivo
    assert lote.pronto_para_exportar(itens, automaticos_conferidos=True) == (True, "")


def test_REQ39_sem_aprovados_pela_regra_nao_pede_conferencia():
    itens = _exemplo_classificado()
    for i in itens:                                          # tudo decidido pelo contador, diferente da regra
        outra = "ALIQUOTA_ZERO" if i.sugestao and i.sugestao.enquadramento == "PADRAO" else "PADRAO"
        assert aplicar_decisao(i, outra, "200003" if outra == "ALIQUOTA_ZERO" else "", "decisão do contador") is None
    assert not any(i.decidido_por == "automático" for i in itens)
    assert lote.pronto_para_exportar(itens, automaticos_conferidos=False) == (True, "")


@pytest.mark.parametrize("resposta, recebida", [
    ("1 | RECLAMACAO | alta | O cliente está insatisfeito.", "RECLAMACAO"),
    ("1 | ISENTO | alta | Arroz é isento.", "ISENTO"),
])
def test_REQ55_categoria_fora_da_lista_nao_aparece_como_pedido_da_ia(resposta, recebida):
    """Aula 6, teste 5: a validação barrou a resposta; o motivo não pode dizer que a IA pediu revisão."""
    itens = lote.preparar([{"codigo": "", "descricao": "Arroz branco tipo 1 5 kg", "ncm": "1006.30.21"}])
    classificar_lote(itens, "MANUAL", resposta)
    item = itens[0]
    assert item.status == REVISAR and item.decisao == ""
    assert "A IA pediu revisão" not in item.motivo
    assert "recusada pela aplicação" in item.motivo and recebida in item.motivo


def test_REQ55_revisao_pedida_pela_ia_continua_com_o_motivo_dela():
    itens = lote.preparar([{"codigo": "", "descricao": "Produto diverso", "ncm": ""}])
    classificar_lote(itens, "MANUAL", "1 | REVISAO_HUMANA | baixa | Descrição genérica e sem NCM.")
    assert itens[0].motivo == "A IA pediu revisão: Descrição genérica e sem NCM."


# ---- uso por quem não é contador (REQ-56 a REQ-59)

CODIGOS_INTERNOS = r"\b(ALIQUOTA_ZERO|REDUCAO_60|PADRAO|REGIME_ESPECIFICO|REVISAO_HUMANA)\b"


def test_REQ56_sugestao_original_da_ia_fica_guardada_quando_a_tabela_nao_confirma():
    _, por_id = exemplo_classificado()
    absorvente = por_id[14]                      # a IA disse zero; a tabela por NCM só tem o Anexo VIII
    assert absorvente.sugestao_ia == "ALIQUOTA_ZERO"
    assert absorvente.sugestao.enquadramento == "REVISAO_HUMANA" and absorvente.conferencia.situacao == "DIVERGE"
    assert por_id[1].sugestao_ia == por_id[1].sugestao.enquadramento == "ALIQUOTA_ZERO"   # arroz: nada mudou


def test_REQ56_item_sem_sugestao_nao_tem_sugestao_original():
    item = preparar([{"descricao": "", "ncm": "10063021"}])[0]
    decidir(item)
    assert item.sugestao_ia == ""


@pytest.mark.parametrize("descricao, ncm, resposta", [
    ("Absorvente com abas", "96190000", "enquadramento: ALIQUOTA_ZERO\nconfianca: alta\njustificativa: Art. 147."),
    ("Adubo", "31010000", "enquadramento: REDUCAO_60\nconfianca: alta\njustificativa: Insumo agropecuário."),
    ("Margarina", "15171000", "enquadramento: PADRAO\nconfianca: alta\njustificativa: Não está nos anexos."),
    ("Arroz", "10063021", "enquadramento: ALIQUOTA_ZERO\nconfianca: media\njustificativa: Cesta básica."),
    ("Kit", "96190000", "enquadramento: REVISAO_HUMANA\nconfianca: alta\njustificativa: Kit misto."),
])
def test_REQ57_mensagens_sem_codigo_interno(descricao, ncm, resposta):
    import re
    item = item_com_resposta(descricao, ncm, resposta)
    assert not re.search(CODIGOS_INTERNOS, item.motivo), item.motivo
    assert not re.search(CODIGOS_INTERNOS, item.conferencia.mensagem), item.conferencia.mensagem
    assert not any(re.search(CODIGOS_INTERNOS, a) for a in item.sugestao.alertas), item.sugestao.alertas


def test_REQ57_nenhum_motivo_do_exemplo_tem_codigo_interno():
    import re
    itens, _ = exemplo_classificado()
    assert [i.motivo for i in itens if re.search(CODIGOS_INTERNOS, i.motivo)] == []


def test_REQ58_deixar_para_o_contador_mantem_pendente_e_bloqueia_a_planilha():
    itens, por_id = exemplo_classificado()
    margarina = por_id[7]
    lote.marcar_duvida(margarina, "É margarina comum ou creme vegetal?")
    assert margarina.duvida and margarina.decisao == "" and margarina.observacao == "É margarina comum ou creme vegetal?"
    r = resumo(itens)
    assert r["dúvidas"] == 1 and r["pendentes"] == 7
    for i in itens:                               # decide todo o resto
        if not i.decisao and i is not margarina:
            aplicar_decisao(i, "PADRAO")
    pronto, motivo = lote.pronto_para_exportar(itens, True)
    assert not pronto and motivo == "Falta 1 produto, deixado para o contador."


def test_REQ58_decidir_ou_desfazer_tira_a_duvida():
    _, por_id = exemplo_classificado()
    margarina, fralda = por_id[7], por_id[13]
    lote.marcar_duvida(margarina)
    assert aplicar_decisao(margarina, "ALIQUOTA_ZERO") is None and not margarina.duvida
    lote.marcar_duvida(fralda, "Conferir com o fornecedor")
    lote.desmarcar_duvida(fralda)
    assert not fralda.duvida and fralda.decisao == "" and fralda.observacao == "Conferir com o fornecedor"


def test_REQ58_item_ja_decidido_volta_para_a_fila_ao_virar_duvida():
    _, por_id = exemplo_classificado()
    arroz = por_id[1]
    assert arroz.decisao == "ALIQUOTA_ZERO"
    lote.marcar_duvida(arroz)
    assert arroz.duvida and arroz.decisao == arroz.cclasstrib == arroz.decidido_por == ""


def test_REQ59_lista_de_duvidas_so_com_os_itens_marcados():
    itens, por_id = exemplo_classificado()
    lote.marcar_duvida(por_id[14], "Absorvente ou fralda?")
    lote.marcar_duvida(por_id[7])
    linhas = list(csv.reader(io.StringIO(lote.exportar_duvidas_csv(itens).decode("utf-8-sig")), delimiter=";"))
    assert linhas[0] == ["codigo", "produto", "ncm", "sugestao_da_ia", "por_que_ficou_em_duvida", "pergunta"]
    assert [l[0] for l in linhas[1:]] == ["1007", "1014"]
    absorvente = linhas[2]
    assert absorvente[3] == "alíquota zero (a tabela oficial não confirma)" and absorvente[5] == "Absorvente ou fralda?"
    assert absorvente[2] == "9619.00.00" and absorvente[4] == por_id[14].motivo


def test_REQ59_sem_duvidas_a_lista_so_tem_o_cabecalho():
    itens, _ = exemplo_classificado()
    assert lote.exportar_duvidas_csv(itens).decode("utf-8-sig").strip().count("\n") == 0


# ---- receita por produto (REQ-65)

def test_REQ65_coluna_de_receita_opcional_em_formato_brasileiro():
    texto = ("codigo;descricao;ncm;Receita anual\n1;Arroz;10063021;R$ 1.234,56\n2;Feijão;07133399;\n"
             "3;Café;09012100;abc\n4;Leite;04012010;2000\n")
    itens = preparar(ler_planilha(texto.encode("utf-8"), "c.csv"))
    from decimal import Decimal
    assert [i.receita for i in itens] == [Decimal("1234.56"), None, None, Decimal("2000")]


def test_REQ65_sem_coluna_de_receita_nada_muda():
    linhas = ler_planilha(b"codigo;descricao;ncm\n1;Arroz;10063021\n", "c.csv")
    assert linhas == [{"codigo": "1", "descricao": "Arroz", "ncm": "10063021"}]
    assert preparar(linhas)[0].receita is None


@pytest.mark.parametrize("texto, valor", [
    ("420.000", "420000"), ("1.234.567", "1234567"), ("R$ 1.234,56", "1234.56"), ("1,234.56", "1234.56"),
    ("420000.5", "420000.5"), ("2000", "2000"), ("12,5", "12.5"), ("-100", None), ("abc", None), ("", None),
])
def test_REQ65_valores_em_formatos_comuns(texto, valor):
    from decimal import Decimal
    assert lote.ler_valor(texto) == (None if valor is None else Decimal(valor))


def test_REQ65_coluna_vendas_sozinha_nao_e_receita():
    linhas = ler_planilha(b"codigo;descricao;ncm;vendas\n1;Arroz;10063021;1200\n", "c.csv")
    assert "receita" not in linhas[0]


# ---------------------------------------------------------------- Jev como IA principal (REQ-79, REQ-82)

def _jev_fixo(categoria, confianca):
    from copiloto.enquadramento import Sugestao
    return lambda entrada: Sugestao(categoria, confianca, f"Jev escolheu {categoria}.", "JEV")


def test_REQ79_jev_com_confianca_alta_e_tabela_de_acordo_aprova_pela_regra():
    itens = preparar([{"descricao": "Arroz branco tipo 1 5 kg", "ncm": "10063021"}])
    assert classificar_lote(itens, "JEV", classificar_jev=_jev_fixo("ALIQUOTA_ZERO", "alta")) == []
    assert itens[0].status == AUTOMATICO and itens[0].sugestao.origem == "JEV"


def test_REQ79_jev_com_confianca_media_vai_para_a_fila():
    itens = preparar([{"descricao": "Arroz branco tipo 1 5 kg", "ncm": "10063021"}])
    classificar_lote(itens, "JEV", classificar_jev=_jev_fixo("ALIQUOTA_ZERO", "media"))
    assert itens[0].status == REVISAR and "confiança media" in itens[0].motivo


def test_REQ79_jev_com_alta_mas_contra_a_tabela_vai_para_a_fila():
    itens = preparar([{"descricao": "Margarina 500 g", "ncm": "15171000"}])
    classificar_lote(itens, "JEV", classificar_jev=_jev_fixo("PADRAO", "alta"))
    assert itens[0].status == REVISAR


def test_REQ82_falha_do_jev_vai_para_o_gemini_de_reserva():
    itens = preparar([{"descricao": "Arroz branco tipo 1 5 kg", "ncm": "10063021"},
                      {"descricao": "Shampoo anticaspa 400 ml", "ncm": "33051000"},
                      {"descricao": "", "ncm": "123"}])
    enviados = []

    def jev_falso(entrada):
        if "Shampoo" in entrada.descricao:
            raise IAIndisponivel("O Jev respondeu 529 três vezes.")
        return _jev_fixo("ALIQUOTA_ZERO", "alta")(entrada)

    def gemini_falso(prompt):
        enviados.append(prompt)
        return "2 | PADRAO | alta | Shampoo não está no Anexo VIII."

    avisos = classificar_lote(itens, "JEV", chamar=gemini_falso, classificar_jev=jev_falso)
    assert len(enviados) == 1 and "Shampoo" in enviados[0] and "Arroz" not in enviados[0]
    assert itens[0].sugestao.origem == "JEV" and itens[1].sugestao.origem == "INTEGRADA"
    assert any("1 item" in a and "reserva" in a and "529" in a for a in avisos)
    assert itens[2].status == REVISAR and itens[2].sugestao is None    # item inválido nem vai para a IA


def test_REQ82_jev_e_gemini_fora_o_item_vai_para_a_fila():
    itens = preparar([{"descricao": "Arroz branco tipo 1 5 kg", "ncm": "10063021"}])

    def falha(_x):
        raise IAIndisponivel("fora do ar")

    avisos = classificar_lote(itens, "JEV", chamar=falha, classificar_jev=falha)
    assert itens[0].sugestao is None and itens[0].status == REVISAR
    assert any("reserva" in a for a in avisos) and any("IA indisponível" in a for a in avisos)


def test_REQ82_lote_grande_no_jev_mantem_a_ordem_dos_itens():
    linhas = [{"descricao": f"Arroz tipo {n}", "ncm": "10063021"} for n in range(1, 31)]
    itens = preparar(linhas)

    def jev_lento(entrada):
        import time
        time.sleep(0.001 * (31 - int(entrada.descricao.split()[-1])))
        return _jev_fixo("ALIQUOTA_ZERO", "alta")(entrada)

    classificar_lote(itens, "JEV", classificar_jev=jev_lento)
    assert all(i.sugestao.justificativa.startswith("Jev") for i in itens)
    assert [i.descricao for i in itens] == [l["descricao"] for l in linhas]


def test_REQ82_erro_inesperado_do_jev_tambem_vai_para_a_reserva():
    itens = preparar([{"descricao": "Shampoo anticaspa 400 ml", "ncm": "33051000"}])

    def jev_quebrado(_entrada):
        raise ConnectionResetError("conexão resetada")

    avisos = classificar_lote(itens, "JEV", chamar=lambda _p: "1 | PADRAO | alta | Shampoo.",
                              classificar_jev=jev_quebrado)
    assert itens[0].sugestao.origem == "INTEGRADA" and any("reserva" in a for a in avisos)
