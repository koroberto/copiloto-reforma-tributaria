"""Testes do Jev (TypeSafe) como IA principal. O número no nome do teste é o requisito de docs/requisitos-ears.md.

Nenhum teste chama a internet: o urlopen é trocado por uma resposta montada no formato da documentação
(docs.typesafe.ai/api/system-one.md e /primitives/choice.md, lidas em 10/12/2026).
"""

import io
import json
import urllib.error

import pytest

from copiloto import jev
from copiloto.enquadramento import CATEGORIAS, Entrada, IAIndisponivel


def resposta(choice="ALIQUOTA_ZERO", confidence=0.98, probabilities=None, model="jev-1.14.0"):
    probs = probabilities or {c: (confidence if c == choice else round((1 - confidence) / 4, 4)) for c in CATEGORIAS}
    corpo = {"model": model,
             "answers": {jev.PERGUNTA: {"type": "choice", "choice": choice, "confidence": confidence,
                                        "probabilities": probs}},
             "usage": {"input_tokens": 300, "output_tokens": 20}}
    return io.BytesIO(json.dumps(corpo).encode())


def erro_http(status):
    return urllib.error.HTTPError(jev.JEV_URL, status, "erro", {}, io.BytesIO(b'{"detail": "x"}'))


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(jev.time, "sleep", lambda _s: None)
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-de-teste")
    monkeypatch.delenv("JEV_MODEL", raising=False)


def test_REQ78_envia_so_descricao_e_ncm_com_versao_fixa(monkeypatch):
    enviado = {}

    def falso_urlopen(pedido, timeout):
        enviado["url"] = pedido.full_url
        enviado["auth"] = pedido.get_header("Authorization")
        enviado["corpo"] = json.loads(pedido.data)
        return resposta()

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    jev.classificar(Entrada("Arroz branco tipo 1 5 kg", "10063021"))
    corpo = enviado["corpo"]
    assert enviado["url"] == "https://api.typesafe.ai/v1/systemone"
    assert enviado["auth"] == "Bearer chave-de-teste"
    assert corpo["model"] == "jev-1.14.0"
    assert corpo["state"] == {"descricao": "Arroz branco tipo 1 5 kg", "ncm": "1006.30.21"}
    assert list(corpo["questions"]) == [jev.PERGUNTA]
    pergunta = corpo["questions"][jev.PERGUNTA]
    assert pergunta["type"] == "choice" and set(pergunta["criteria"]) == set(CATEGORIAS)


def test_REQ78_versao_trocavel_por_variavel(monkeypatch):
    monkeypatch.setenv("JEV_MODEL", "jev-1.13.0")
    enviado = {}

    def falso_urlopen(pedido, timeout):
        enviado["corpo"] = json.loads(pedido.data)
        return resposta(model="jev-1.13.0")

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    jev.classificar(Entrada("Arroz", "10063021"))
    assert enviado["corpo"]["model"] == "jev-1.13.0"


def test_REQ78_sem_chave_e_ia_indisponivel(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY")
    with pytest.raises(IAIndisponivel, match="sem chave"):
        jev.classificar(Entrada("Arroz", "10063021"))


@pytest.mark.parametrize("confianca, esperado", [(0.95, "alta"), (0.999, "alta"), (0.949, "media"),
                                                 (0.70, "media"), (0.699, "baixa"), (0.2, "baixa")])
def test_REQ79_confianca_calibrada_vira_alta_media_baixa(monkeypatch, confianca, esperado):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta("REDUCAO_60", confianca))
    s = jev.classificar(Entrada("Sabonete em barra 90 g", "34011190"))
    assert (s.enquadramento, s.confianca, s.origem) == ("REDUCAO_60", esperado, "JEV")
    assert s.alertas == []


def test_REQ79_justificativa_com_confianca_e_segunda_opcao(monkeypatch):
    probs = {"ALIQUOTA_ZERO": 0.81, "REDUCAO_60": 0.12, "PADRAO": 0.04, "REGIME_ESPECIFICO": 0.0,
             "REVISAO_HUMANA": 0.03}
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta("ALIQUOTA_ZERO", 0.81, probs))
    s = jev.classificar(Entrada("Margarina 500 g", "15171000"))
    assert "alíquota zero" in s.justificativa and "0,81" in s.justificativa
    assert "redução de 60%" in s.justificativa and "0,12" in s.justificativa
    assert "alíquota cheia" not in s.justificativa          # 4% fica abaixo dos 5%


def test_REQ79_sem_segunda_opcao_relevante(monkeypatch):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta("PADRAO", 0.99))
    s = jev.classificar(Entrada("Smartphone 128 GB", "85171300"))
    assert "Segunda opção" not in s.justificativa


def test_REQ79_revisao_humana_sempre_baixa(monkeypatch):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta("REVISAO_HUMANA", 0.99))
    s = jev.classificar(Entrada("Produto diverso", ""))
    assert (s.enquadramento, s.confianca) == ("REVISAO_HUMANA", "baixa")


@pytest.mark.parametrize("choice", ["RECLAMACAO", "", None])
def test_REQ80_opcao_fora_da_lista_vira_revisao(monkeypatch, choice):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta(choice, 0.99))
    s = jev.classificar(Entrada("Arroz", "10063021"))
    assert (s.enquadramento, s.confianca) == ("REVISAO_HUMANA", "baixa")
    assert s.alertas and s.alertas[0].startswith("Categoria inesperada")


def test_REQ80_resposta_sem_a_pergunta_vira_revisao(monkeypatch):
    corpo = io.BytesIO(json.dumps({"model": "jev-1.14.0", "answers": {}}).encode())
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: corpo)
    s = jev.classificar(Entrada("Arroz", "10063021"))
    assert s.enquadramento == "REVISAO_HUMANA" and s.alertas[0].startswith("Resposta vazia")


def test_REQ81_modelo_que_nao_e_jev_gera_alerta(monkeypatch):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: resposta(model="laya-multilingual"))
    s = jev.classificar(Entrada("Arroz", "10063021"))
    assert s.confianca == "alta" and any("laya-multilingual" in a for a in s.alertas)


@pytest.mark.parametrize("falha", [429, 529, "rede"])
def test_REQ82_tenta_de_novo_e_acerta(monkeypatch, falha):
    chamadas, esperas = [], []
    monkeypatch.setattr(jev.time, "sleep", esperas.append)

    def falso_urlopen(pedido, timeout):
        chamadas.append(timeout)
        if len(chamadas) < 3:
            raise urllib.error.URLError("sem rede") if falha == "rede" else erro_http(falha)
        return resposta()

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    assert jev.classificar(Entrada("Arroz", "10063021")).enquadramento == "ALIQUOTA_ZERO"
    assert len(chamadas) == 3 and esperas == sorted(esperas) and esperas[0] < esperas[1]


def test_REQ82_desiste_depois_de_3_tentativas(monkeypatch):
    chamadas = []

    def falso_urlopen(pedido, timeout):
        chamadas.append(1)
        raise erro_http(529)

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    with pytest.raises(IAIndisponivel, match="529"):
        jev.classificar(Entrada("Arroz", "10063021"))
    assert len(chamadas) == 3


@pytest.mark.parametrize("status, texto", [(401, "chave"), (422, "recusou")])
def test_REQ82_erro_definitivo_nao_repete(monkeypatch, status, texto):
    chamadas = []

    def falso_urlopen(pedido, timeout):
        chamadas.append(1)
        raise erro_http(status)

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    with pytest.raises(IAIndisponivel, match=texto):
        jev.classificar(Entrada("Arroz", "10063021"))
    assert len(chamadas) == 1


def test_REQ82_a_chave_nunca_aparece_no_erro(monkeypatch):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(erro_http(401)))
    with pytest.raises(IAIndisponivel) as e:
        jev.classificar(Entrada("Arroz", "10063021"))
    assert "chave-de-teste" not in str(e.value)


@pytest.mark.parametrize("jev_key, gemini_key, esperado", [("x", "", "jev"), ("x", "y", "jev"), ("", "y", "gemini"),
                                                            ("", "", "simulada")])
def test_REQ83_ia_principal_depende_das_chaves(monkeypatch, jev_key, gemini_key, esperado):
    from web import api
    for nome, valor in (("TYPESAFE_API_KEY", jev_key), ("GEMINI_API_KEY", gemini_key)):
        if valor:
            monkeypatch.setenv(nome, valor)
        else:
            monkeypatch.delenv(nome, raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert api.modo_ia() == esperado


@pytest.mark.parametrize("falha", ["desconectou", "resetou"])
def test_REQ82_conexao_derrubada_tambem_repete_e_vira_ia_indisponivel(monkeypatch, falha):
    import http.client
    chamadas = []

    def falso_urlopen(pedido, timeout):
        chamadas.append(1)
        if falha == "desconectou":
            raise http.client.RemoteDisconnected("o servidor fechou a conexão")
        raise ConnectionResetError("conexão resetada")

    monkeypatch.setattr(jev.urllib.request, "urlopen", falso_urlopen)
    with pytest.raises(IAIndisponivel):
        jev.classificar(Entrada("Arroz", "10063021"))
    assert len(chamadas) == 3


@pytest.mark.parametrize("corpo", [[], "texto", {"model": "jev-1.14.0", "answers": {"enquadramento": {
    "choice": "PADRAO", "confidence": 0.99, "probabilities": ["PADRAO", 0.99]}}}])
def test_REQ80_resposta_com_forma_estranha_nao_derruba(monkeypatch, corpo):
    monkeypatch.setattr(jev.urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(json.dumps(corpo).encode()))
    s = jev.classificar(Entrada("Smartphone", "85171300"))
    assert s.enquadramento in CATEGORIAS
