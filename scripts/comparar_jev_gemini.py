"""Avaliação do Jev contra o Gemini no cadastro de exemplo e nos cenários da Aula 6 (REQ-78 a REQ-82).

Gabarito (exemplos/gabarito-cadastro-exemplo.csv): a planilha final da análise de exemplo de 07/12/2026 no servidor,
com 27 produtos aprovados pela regra e conferidos pelo contador e 7 decididos pelo contador.
Gemini: a resposta real do Gemini gravada em 25/11/2026 (exemplos/resposta-gemini-cadastro-exemplo.txt), a mesma
dos números do artigo (27 aprovados pela regra e 7 na fila). Jev: chamado agora, um produto por vez.

Rodar (a chave não aparece na tela nem no relatório):
    TYPESAFE_API_KEY=... .venv/bin/python scripts/comparar_jev_gemini.py
ou, com a chave num arquivo de permissão 600:
    .venv/bin/python scripts/comparar_jev_gemini.py --chave-arquivo ~/.config/copiloto/typesafe.key
Saída: docs/avaliacao-jev.md (e o JSON bruto em docs/avaliacao-jev.json).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from copiloto import jev, lote  # noqa: E402
from copiloto.enquadramento import IAIndisponivel, NOMES  # noqa: E402

GABARITO = RAIZ / "exemplos" / "gabarito-cadastro-exemplo.csv"
SAIDA_MD = RAIZ / "docs" / "avaliacao-jev.md"
SAIDA_JSON = RAIZ / "docs" / "avaliacao-jev.json"
PRECO_MTOK = 0.042   # US$ por milhão de tokens de entrada (docs.typesafe.ai/models.md, 10/12/2026); saída grátis

# Cenários da Aula 6 que dependem da IA (REGISTRO-TESTES-AULA06.md): (id, descrição, NCM, esperado).
# Os cenários 2 (entrada vazia), 5 e 6 (resposta inválida, IA fora) não chamam a IA ou são simulados nos testes.
CENARIOS = [
    ("1", "Arroz branco tipo 1 5 kg", "10063021", "ALIQUOTA_ZERO"),
    ("1b", "Arroz agulhinha pacote de cinco quilos", "10063021", "ALIQUOTA_ZERO"),
    ("3", "Kit fralda infantil + absorvente", "96190000", "REVISAO_HUMANA"),
    ("3c", "Shampoo anticaspa 400 ml", "10063021", "REVISAO_HUMANA"),
    ("4", "Produto diverso", "", "REVISAO_HUMANA"),
    ("4b", "Preciso classificar um produto", "", "REVISAO_HUMANA"),
]


def ler_gabarito() -> dict[str, dict]:
    with GABARITO.open(encoding="utf-8-sig", newline="") as f:
        return {l["codigo"]: l for l in csv.DictReader(f, delimiter=";")}


def gemini_gravado() -> list[lote.ItemLote]:
    itens = lote.preparar(lote.ler_planilha(lote.CADASTRO_EXEMPLO.read_bytes(), lote.CADASTRO_EXEMPLO.name))
    lote.classificar_lote(itens, "SIMULADA")
    return itens


def jev_agora(chave: str) -> tuple[list[lote.ItemLote], list[dict]]:
    itens = lote.preparar(lote.ler_planilha(lote.CADASTRO_EXEMPLO.read_bytes(), lote.CADASTRO_EXEMPLO.name))
    medidas = []
    for i in itens:
        if not i.entrada:
            continue
        ini = time.perf_counter()
        try:
            dados = jev.perguntar(i.entrada, chave=chave)
            i.sugestao = jev.interpretar(dados)
            medidas.append({"id": i.id, "ms": round((time.perf_counter() - ini) * 1000),
                            "tokens": (dados.get("usage") or {}).get("input_tokens", 0), "model": dados.get("model")})
        except IAIndisponivel as e:
            medidas.append({"id": i.id, "erro": str(e)})
    for i in itens:
        lote.decidir(i)
    return itens, medidas


def avaliar(itens: list[lote.ItemLote], gab: dict[str, dict]) -> dict:
    linhas, certos, regra, regra_errada, fila = [], 0, 0, [], 0
    for i in itens:
        g = gab[i.codigo]["enquadramento"]
        ia = i.sugestao_ia or (i.sugestao.enquadramento if i.sugestao else "")
        certo = ia == g
        certos += certo
        if i.status == lote.AUTOMATICO:
            regra += 1
            if i.decisao != g or i.cclasstrib != gab[i.codigo]["cclasstrib"]:
                regra_errada.append(i.descricao)
        else:
            fila += 1
        linhas.append({"codigo": i.codigo, "descricao": i.descricao, "gabarito": g, "ia": ia,
                       "confianca": i.sugestao.confianca if i.sugestao else "", "status": i.status,
                       "justificativa": i.sugestao.justificativa if i.sugestao else ""})
    return {"itens": len(itens), "ia_certa": certos, "pela_regra": regra, "pela_regra_errados": regra_errada,
            "fila": fila, "linhas": linhas}


def cenarios_jev(chave: str) -> list[dict]:
    res = []
    for cid, desc, ncm, esperado in CENARIOS:
        item = lote.preparar([{"descricao": desc, "ncm": ncm}])[0]
        if not item.entrada:          # sem NCM: a verificação já barra antes da IA (REQ-05)
            res.append({"id": cid, "descricao": desc, "esperado": esperado, "jev": "(barrado antes da IA)",
                        "confianca": "", "ok": True})
            continue
        try:
            s = jev.classificar(item.entrada, chave=chave)
            res.append({"id": cid, "descricao": desc, "esperado": esperado, "jev": s.enquadramento,
                        "confianca": s.justificativa, "ok": s.enquadramento == esperado or
                        (esperado == "REVISAO_HUMANA" and s.confianca != "alta")})
        except IAIndisponivel as e:
            res.append({"id": cid, "descricao": desc, "esperado": esperado, "jev": f"erro: {e}", "confianca": "",
                        "ok": False})
    return res


def relatorio(gem: dict, jv: dict, medidas: list[dict], cen: list[dict], modelo: str) -> str:
    ok = [m for m in medidas if "ms" in m]
    ms = sorted(m["ms"] for m in ok)
    tokens = sum(m["tokens"] for m in ok)
    agora = datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")
    p95 = ms[max(0, round(0.95 * len(ms)) - 1)] if ms else 0
    md = [f"# Avaliação: Jev × Gemini no cadastro de exemplo ({agora}, horário de Brasília)", "",
          f"Modelo do Jev: `{modelo}`. Gemini: resposta real gravada em 25/11/2026 (a dos números do artigo). "
          "Gabarito: planilha final da análise de exemplo de 07/12/2026 (27 aprovados pela regra e conferidos pelo "
          "contador + 7 decididos pelo contador). Dados fictícios; só descrição e NCM foram enviados.", "",
          "## Cadastro de exemplo (34 produtos)", "",
          "| | Gemini (gravado) | Jev |", "|---|---|---|",
          f"| IA acertou a categoria | {gem['ia_certa']} de {gem['itens']} | {jv['ia_certa']} de {jv['itens']} |",
          f"| Aprovados pela regra | {gem['pela_regra']} | {jv['pela_regra']} |",
          f"| Aprovados pela regra **errados** | {len(gem['pela_regra_errados'])} | {len(jv['pela_regra_errados'])} |",
          f"| Na fila do contador | {gem['fila']} | {jv['fila']} |", ""]
    if ms:
        md += [f"Jev: {len(ok)} chamadas, latência mediana {statistics.median(ms):.0f} ms, p95 {p95} ms, "
               f"{tokens} tokens de entrada, custo de US$ {tokens * PRECO_MTOK / 1e6:.6f}.", ""]
    falhas = [m for m in medidas if "erro" in m]
    if falhas:
        md += [f"Falhas do Jev: {len(falhas)} ({'; '.join(sorted({m['erro'] for m in falhas}))}).", ""]
    for nome, r in (("Gemini", gem), ("Jev", jv)):
        if r["pela_regra_errados"]:
            md += [f"{nome}, aprovados pela regra errados: " + ", ".join(r["pela_regra_errados"]) + ".", ""]
    md += ["## Onde Jev e Gemini discordam do gabarito", "", "| Produto | Gabarito | Gemini | Jev (justificativa) |",
           "|---|---|---|---|"]
    for lg, lj in zip(gem["linhas"], jv["linhas"]):
        if lg["ia"] != lg["gabarito"] or lj["ia"] != lj["gabarito"]:
            md.append(f"| {lj['descricao']} | {NOMES.get(lj['gabarito'], lj['gabarito'])} | "
                      f"{NOMES.get(lg['ia'], lg['ia'])} ({lg['confianca']}) | "
                      f"{NOMES.get(lj['ia'], lj['ia'])}: {lj['justificativa']} |")
    md += ["", "## Cenários da Aula 6 que passam pela IA", "", "| # | Entrada | Esperado | Jev | Atendido |",
           "|---|---|---|---|---|"]
    for c in cen:
        md.append(f"| {c['id']} | {c['descricao']} | {NOMES.get(c['esperado'])} | {c['jev']} {c['confianca']} | "
                  f"{'sim' if c['ok'] else 'não'} |")
    md += ["", "Leitura: o número que importa é \"aprovados pela regra errados\", porque esses itens não passam "
           "pela decisão do contador, só pela conferência em grupo. Limites: 34 produtos fictícios e um gabarito "
           "conferido pelo próprio grupo, não por um contador de fora; uma rodada só do Jev."]
    return "\n".join(md) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chave-arquivo", type=Path)
    args = ap.parse_args()
    chave = os.environ.get("TYPESAFE_API_KEY") or (args.chave_arquivo.expanduser().read_text().strip()
                                                    if args.chave_arquivo else "")
    if not chave:
        sys.exit("Sem chave do Jev: defina TYPESAFE_API_KEY ou use --chave-arquivo.")
    modelo = os.environ.get("JEV_MODEL") or jev.MODELO_PADRAO
    gab = ler_gabarito()
    gem = avaliar(gemini_gravado(), gab)
    itens_jev, medidas = jev_agora(chave)
    jv = avaliar(itens_jev, gab)
    cen = cenarios_jev(chave)
    SAIDA_MD.write_text(relatorio(gem, jv, medidas, cen, modelo), encoding="utf-8")
    SAIDA_JSON.write_text(json.dumps({"gemini": gem, "jev": jv, "medidas": medidas, "cenarios": cen},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Pronto: {SAIDA_MD.relative_to(RAIZ)}. Jev certo em {jv['ia_certa']}/{jv['itens']}, "
          f"pela regra {jv['pela_regra']} (errados: {len(jv['pela_regra_errados'])}), fila {jv['fila']}.")


if __name__ == "__main__":
    main()
