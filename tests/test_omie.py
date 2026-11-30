"""Conector Omie (REQ-44 a REQ-47). O Omie é simulado: nenhum teste chama a API de verdade."""

import pytest

from copiloto import omie


def produto(n, ncm="1006.30.21", inativo="N", tipo="00", ean="7891234567895"):
    return {"codigo_produto": 1000 + n, "codigo": f"P{n:03d}", "descricao": f"PRODUTO {n}", "ncm": ncm,
            "ean": ean, "unidade": "UN", "inativo": inativo, "tipoItem": tipo}


def omie_falso(paginas, chamadas):
    """paginas: lista de listas de produtos. Registra cada chamada (método, parâmetros)."""
    def chamar(metodo, param, app_key, app_secret):
        chamadas.append((metodo, param, app_key, app_secret))
        p = param["pagina"]
        return {"pagina": p, "total_de_paginas": len(paginas), "registros": len(paginas[p - 1]),
                "total_de_registros": sum(len(x) for x in paginas), "produto_servico_cadastro": paginas[p - 1]}
    return chamar


def test_REQ44_busca_todas_as_paginas_uma_por_vez_com_100_por_pagina():
    chamadas = []
    paginas = [[produto(i) for i in range(1, 101)], [produto(i) for i in range(101, 131)]]
    linhas, avisos = omie.listar_produtos("123", "segredo", chamar=omie_falso(paginas, chamadas))
    assert len(linhas) == 130 and avisos == []
    assert linhas[0] == {"codigo": "P001", "descricao": "PRODUTO 1", "ncm": "1006.30.21", "gtin": "7891234567895",
                         "unidade": "UN"}
    assert [c[1]["pagina"] for c in chamadas] == [1, 2]
    assert all(c[0] == "ListarProdutos" and c[1]["registros_por_pagina"] == 100 for c in chamadas)
    assert all(c[1]["filtrar_apenas_omiepdv"] == "N" for c in chamadas)   # sem isso o Omie traz só o PDV


def test_REQ44_chaves_obrigatorias_e_nao_guardadas():
    with pytest.raises(omie.OmieErro, match="App Key"):
        omie.listar_produtos(" ", "segredo", chamar=omie_falso([[]], []))
    assert not [n for n in vars(omie) if "secret" in n.lower() or "key" in n.lower()]   # nada em variável de módulo


def test_REQ45_inativos_e_tipos_que_nao_vende_ficam_fora_com_aviso():
    paginas = [[produto(1), produto(2, inativo="S"), produto(3, tipo="07"), produto(4, tipo="09"),
                produto(5, tipo="04"), produto(6, ean="SEM GTIN")]]
    linhas, avisos = omie.listar_produtos("123", "segredo", chamar=omie_falso(paginas, []))
    assert [l["codigo"] for l in linhas] == ["P001", "P005", "P006"]
    assert linhas[2]["gtin"] == ""
    assert len(avisos) == 1 and "3 produtos" in avisos[0]
    assert "1 inativo" in avisos[0] and "uso e consumo" in avisos[0] and "serviço" in avisos[0]


def test_REQ46_erro_do_omie_vira_mensagem():
    def recusa(metodo, param, app_key, app_secret):
        raise omie.OmieErro("O Omie recusou a chamada: ERROR: A chave de acesso não é válida.")
    with pytest.raises(omie.OmieErro, match="não é válida"):
        omie.listar_produtos("123", "errado", chamar=recusa)


def test_REQ46_resposta_sem_lista_de_produtos():
    with pytest.raises(omie.OmieErro, match="resposta"):
        omie.listar_produtos("123", "s", chamar=lambda *a: {"faultstring": "algo"})


def test_REQ46_mensagem_de_erro_extraida_da_resposta_do_omie():
    assert omie.mensagem_de_erro(b'{"faultstring": "ERROR: Chave invalida", "faultcode": "SOAP-ENV:Client-5113"}',
                                 500) == "ERROR: Chave invalida"
    assert "limite" in omie.mensagem_de_erro(b"", 425)
    assert "addon de API" in omie.mensagem_de_erro(b"", 406)


def test_REQ47_limite_por_analise_com_aviso_e_sem_paginas_a_mais():
    chamadas = []
    paginas = [[produto(i) for i in range(1, 101)], [produto(i) for i in range(101, 201)],
               [produto(i) for i in range(201, 251)]]
    linhas, avisos = omie.listar_produtos("123", "segredo", limite=150, chamar=omie_falso(paginas, chamadas))
    assert len(linhas) == 150 and len(chamadas) == 2
    assert any("150" in a and "100" in a for a in avisos)      # 250 no Omie, 150 analisados, 100 de fora


def test_REQ44_testar_conexao_usa_metodo_resumido_com_um_registro():
    chamadas = []
    def chamar(metodo, param, app_key, app_secret):
        chamadas.append((metodo, param))
        return {"pagina": 1, "total_de_paginas": 87, "registros": 1, "total_de_registros": 87,
                "produto_servico_resumido": [{"codigo": "P1"}]}
    assert omie.testar_conexao("123", "segredo", chamar=chamar) == 87
    assert chamadas == [("ListarProdutosResumido", {"pagina": 1, "registros_por_pagina": 1,
                                                    "apenas_importado_api": "N", "filtrar_apenas_omiepdv": "N"})]
