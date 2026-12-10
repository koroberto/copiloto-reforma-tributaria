"""Jev (TypeSafe AI) como IA principal do enquadramento (REQ-78 a REQ-82).

O Jev não escreve texto: recebe o estado (descrição e NCM) e uma pergunta de escolha, e devolve a opção com
uma confiança calibrada. Isso troca a confiança "alta/média/baixa" que o Gemini declara sobre si mesmo por um
número medido, que é o que a aprovação pela regra precisa. A conferência com a tabela oficial continua igual.

API (docs.typesafe.ai/api/system-one.md e /primitives/choice.md, lidas em 10/12/2026):
    POST https://api.typesafe.ai/v1/systemone   Authorization: Bearer $TYPESAFE_API_KEY
    corpo:    {"model", "state", "questions": {id: {"type": "choice", "instructions", "criteria": {opção: descrição}}}}
    resposta: {"model", "answers": {id: {"type", "choice", "confidence", "probabilities"}}, "usage"}
Usar sempre a API oficial (api.typesafe.ai), nunca revendedor. Só a biblioteca padrão.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request

from copiloto.enquadramento import (CATEGORIAS, NOMES, REGRAS_V3, Entrada, IAIndisponivel, Sugestao,
                                    formatar_ncm)

JEV_URL = "https://api.typesafe.ai/v1/systemone"
MODELO_PADRAO = "jev-1.14.0"      # versão fixa (a avaliação vale para ela); jev-latest pode mudar no meio do caminho
PERGUNTA = "enquadramento"
LIMIAR_ALTA = 0.95                # REQ-79
LIMIAR_MEDIA = 0.70
SEGUNDA_OPCAO_MINIMA = 0.05
TENTATIVAS = 3                    # REQ-82
ESPERA_INICIAL = 0.5              # segundos; dobra a cada tentativa
REPETIR = {429, 529}              # limite de taxa e sobrecarga

INSTRUCOES = ("Qual é o enquadramento deste produto fictício na Reforma Tributária (IBS e CBS, LC 214/2025)? "
              "Use apenas a descrição e o NCM do produto; não presuma características que não estão na descrição.")

# As descrições das opções são as mesmas do prompt V3, para o Jev e o Gemini decidirem pela mesma regra.
CRITERIOS = {linha.split(":", 1)[0]: linha.split(":", 1)[1].strip()
             for linha in REGRAS_V3.splitlines() if linha.split(":", 1)[0] in CATEGORIAS}
assert set(CRITERIOS) == set(CATEGORIAS), "o prompt V3 precisa descrever as 5 categorias"


def _numero(valor: float) -> str:
    return f"{valor:.2f}".replace(".", ",")


def montar_pedido(entrada: Entrada, modelo: str) -> dict:
    """REQ-78: só a descrição e o NCM vão para o Jev."""
    return {"model": modelo,
            "state": {"descricao": entrada.descricao, "ncm": formatar_ncm(entrada.ncm) if entrada.ncm else ""},
            "questions": {PERGUNTA: {"type": "choice", "instructions": INSTRUCOES, "criteria": CRITERIOS}}}


def perguntar(entrada: Entrada, chave: str | None = None, modelo: str | None = None, timeout: float = 10) -> dict:
    """Chama o Jev e devolve o JSON da resposta. Repete em 429/529 e falha de rede (REQ-82)."""
    chave = chave or os.environ.get("TYPESAFE_API_KEY")
    if not chave:
        raise IAIndisponivel("Jev sem chave: defina TYPESAFE_API_KEY.")
    modelo = modelo or os.environ.get("JEV_MODEL") or MODELO_PADRAO
    corpo = json.dumps(montar_pedido(entrada, modelo)).encode()
    motivo = ""
    for tentativa in range(TENTATIVAS):
        if tentativa:
            time.sleep(ESPERA_INICIAL * 2 ** (tentativa - 1))
        pedido = urllib.request.Request(JEV_URL, data=corpo, method="POST",
                                        headers={"Content-Type": "application/json",
                                                 "Authorization": f"Bearer {chave}"})
        try:
            with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
                return json.load(resposta)
        except urllib.error.HTTPError as erro:
            if erro.code == 401:
                raise IAIndisponivel("O Jev recusou a chave (401): confira a TYPESAFE_API_KEY.") from None
            if erro.code not in REPETIR:
                raise IAIndisponivel(f"O Jev recusou o pedido ({erro.code}).") from None
            motivo = f"o Jev respondeu {erro.code}"
        except (urllib.error.URLError, OSError, http.client.HTTPException) as erro:   # inclui conexão derrubada
            motivo = f"falha de rede ({type(erro).__name__})"
        except ValueError:
            raise IAIndisponivel("O Jev devolveu uma resposta que não é JSON.") from None
    raise IAIndisponivel(f"Jev indisponível depois de {TENTATIVAS} tentativas: {motivo}.")


def interpretar(dados: dict) -> Sugestao:
    """Converte a resposta do Jev numa Sugestao que segue as mesmas regras de conferência do Gemini."""
    bruta = json.dumps(dados, ensure_ascii=False)
    respostas = dados.get("answers") if isinstance(dados, dict) else None
    resposta = respostas.get(PERGUNTA) if isinstance(respostas, dict) else None
    if not isinstance(resposta, dict):
        return Sugestao("REVISAO_HUMANA", "baixa", "O Jev não devolveu a escolha.", "JEV",
                        ["Resposta vazia: o caso foi encaminhado para revisão."], bruta)
    escolha = resposta.get("choice")
    if escolha not in CATEGORIAS:                                  # REQ-80
        return Sugestao("REVISAO_HUMANA", "baixa", "Resposta fora das opções combinadas.", "JEV",
                        [f"Categoria inesperada ({escolha or 'nenhuma'}): encaminhado para revisão."], bruta)
    try:
        confianca = float(resposta.get("confidence"))
    except (TypeError, ValueError):
        confianca = 0.0
    nivel = "alta" if confianca >= LIMIAR_ALTA else "media" if confianca >= LIMIAR_MEDIA else "baixa"
    if escolha == "REVISAO_HUMANA":
        nivel = "baixa"
    texto = f"O Jev escolheu {NOMES[escolha]} com confiança {_numero(confianca)}."
    brutas = resposta.get("probabilities")
    probs = {k: v for k, v in (brutas if isinstance(brutas, dict) else {}).items()
             if k in CATEGORIAS and k != escolha and isinstance(v, (int, float))}
    if probs:
        segunda, p = max(probs.items(), key=lambda kv: kv[1])
        if p >= SEGUNDA_OPCAO_MINIMA:
            texto += f" Segunda opção: {NOMES[segunda]} ({_numero(p)})."
    alertas = []
    modelo = str(dados.get("model") or "")      # dados é dict aqui (senão a resposta já saiu acima)
    if not modelo.startswith("jev"):                               # REQ-81
        alertas.append(f"A resposta veio do modelo {modelo or 'desconhecido'}, não do Jev: confira antes de aceitar.")
    return Sugestao(escolha, nivel, texto, "JEV", alertas, bruta)


def classificar(entrada: Entrada, chave: str | None = None, modelo: str | None = None) -> Sugestao:
    """Um produto: pergunta ao Jev e devolve a sugestão. Falha definitiva levanta IAIndisponivel."""
    return interpretar(perguntar(entrada, chave, modelo))
