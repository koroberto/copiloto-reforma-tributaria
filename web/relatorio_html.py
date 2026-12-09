"""Página do relatório para o empresário (o cliente do escritório): imprimível e em linguagem simples."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape

EXPLICA = {
    "ALIQUOTA_ZERO": "Não pagam IBS nem CBS.",
    "REDUCAO_60": "Pagam só 40% do IBS e da CBS.",
    "PADRAO": "Pagam o IBS e a CBS inteiros.",
    "REGIME_ESPECIFICO": "Seguem regra própria da lei.",
}
COR = {"ALIQUOTA_ZERO": "#1d7448", "REDUCAO_60": "#0b5d73", "PADRAO": "#6b7785", "REGIME_ESPECIFICO": "#9a5b00"}


def brl(v: Decimal | None) -> str:
    if v is None:
        return "—"
    inteiro, centavos = f"{v:,.2f}".split(".")
    return "R$ " + inteiro.replace(",", ".") + "," + centavos


def pct(v: Decimal) -> str:
    return f"{v.normalize():f}".replace(".", ",") + "%"


def pagina(r: dict, cliente: str) -> str:
    hoje = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%d/%m/%Y")
    t = r["total"]
    tem_receita = t["receita"] > 0
    grupos = [g for g in r["grupos"] if g["quantidade"]]
    total = r["total_produtos"] or 1

    barra = "".join(f'<span style="width:{g["quantidade"] / total * 100:.2f}%;background:{COR[g["categoria"]]}"></span>'
                    for g in grupos)
    cartoes = "".join(f"""
      <div class="g"><i style="background:{COR[g['categoria']]}"></i>
        <b>{g['quantidade']}</b><span>{'produto' if g['quantidade'] == 1 else 'produtos'} com <b>{escape(g['nome'])}</b></span>
        <small>{EXPLICA[g['categoria']]}</small></div>""" for g in grupos)

    linhas = "".join(f"""<tr><td><b>{escape(g['nome'].capitalize())}</b><br><small>{g['quantidade']} {'produto' if g['quantidade'] == 1 else 'produtos'}</small></td>
        <td class="n">{brl(g['receita']) if g['receita'] else '—'}{'<br><small>informada</small>' if g['receita_informada'] else ''}</td>
        <td class="n">{brl(g['imposto_cheio'])}</td><td class="n">{brl(g['imposto_enquadrado'])}</td>
        <td class="n"><b>{brl(g['economia'])}</b></td></tr>""" for g in grupos if g["economia"] is not None)

    produtos = "".join(f"""<div class="lista"><h3><i style="background:{COR[g['categoria']]}"></i>{escape(g['nome'].capitalize())}
        ({g['quantidade']})</h3><p>{escape(', '.join(p.capitalize() for p in g['produtos']))}</p></div>""" for g in grupos)

    destaque = (f"""<section class="destaque">
        <p>Com os produtos enquadrados corretamente, a estimativa é que a empresa deixe de pagar</p>
        <strong>{brl(t['economia'])}</strong>
        <p>de imposto sobre as vendas em 2027, em comparação com pagar a alíquota cheia em tudo.</p>
        <p class="futuro">Quando a reforma estiver completa (2033), com as mesmas vendas, a diferença chega a cerca de
        <b>{brl(t['economia_2033'])}</b> por ano (estimativa indicativa).</p></section>"""
                if tem_receita and t["economia"] > 0 else
                """<section class="destaque"><p>Os produtos da empresa já estão enquadrados no IBS e na CBS.
        Para estimar a economia em reais, informe a receita de cada grupo na análise.</p></section>""")

    tabela = f"""<h2>Quanto isso representa</h2>
      <table><thead><tr><th>Grupo</th><th class="n">Vendas no ano</th><th class="n">Se pagasse cheio</th>
      <th class="n">Com o enquadramento</th><th class="n">Economia em 2027</th></tr></thead>
      <tbody>{linhas}</tbody>
      <tfoot><tr><td><b>Total</b></td><td class="n">{brl(t['receita'])}</td><td class="n">{brl(t['imposto_cheio'])}</td>
      <td class="n">{brl(t['imposto_enquadrado'])}</td><td class="n"><b>{brl(t['economia'])}</b></td></tr></tfoot></table>
      {f'<p class="nota">{r["sem_receita"]} produto(s) sem receita informada entram na contagem, mas não no valor.</p>' if r['sem_receita'] else ''}
      """ if tem_receita else ""

    c, c2 = r["cenario"], r["cenario_2033"]
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Seus produtos na Reforma Tributária · {escape(cliente)}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font: 15px/1.55 system-ui, -apple-system, "Segoe UI", Arial, sans-serif; color: #15212c; margin: 0; background: #fff; }}
  .pg {{ max-width: 760px; margin: 0 auto; padding: 28px 20px 40px; }}
  header {{ display: flex; justify-content: space-between; gap: 16px; align-items: flex-end; border-bottom: 2px solid #15212c; padding-bottom: 12px; }}
  h1 {{ font-size: 1.7rem; margin: 0; line-height: 1.15; }}
  h2 {{ font-size: 1.15rem; margin: 26px 0 10px; }}
  h3 {{ font-size: 0.98rem; margin: 0 0 4px; display: flex; align-items: center; gap: 8px; }}
  small, .nota {{ color: #5a6977; font-size: 0.85rem; }}
  .destaque {{ margin: 22px 0; padding: 20px 22px; border-radius: 12px; background: #e4f3ea; color: #12422a; }}
  .destaque p {{ margin: 0; }}
  .destaque strong {{ display: block; font-size: 2.6rem; line-height: 1.1; margin: 6px 0; color: #1d7448; }}
  .destaque .futuro {{ margin-top: 10px; font-size: 0.92rem; }}
  .barra {{ display: flex; height: 14px; border-radius: 99px; overflow: hidden; margin: 8px 0 14px; }}
  .barra span {{ display: block; height: 100%; }}
  .grupos {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; }}
  .g {{ border: 1px solid #d8dfe5; border-radius: 10px; padding: 12px; display: grid; gap: 2px; position: relative; }}
  .g > b {{ font-size: 1.8rem; line-height: 1; }}
  i {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; flex: none; }}
  .g > i {{ position: absolute; top: 14px; right: 12px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; table-layout: auto; }}
  td:first-child {{ min-width: 120px; }}
  th, td {{ padding: 8px 6px; border-bottom: 1px solid #d8dfe5; text-align: left; vertical-align: top; }}
  th {{ font-size: 0.78rem; color: #5a6977; text-transform: uppercase; letter-spacing: .04em; }}
  tfoot td {{ border-top: 2px solid #15212c; border-bottom: 0; }}
  .n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .lista {{ margin-bottom: 10px; }} .lista p {{ margin: 0; font-size: 0.88rem; color: #3a4754; }}
  .como {{ margin-top: 26px; padding: 14px 16px; background: #f3f5f7; border-radius: 10px; font-size: 0.84rem; color: #3a4754; }}
  .como p {{ margin: 0 0 6px; }}
  .acoes {{ margin: 18px 0 0; display: flex; gap: 10px; }}
  .acoes button {{ font: inherit; padding: 10px 16px; border-radius: 8px; border: 1px solid #0b5d73; background: #0b5d73; color: #fff; cursor: pointer; }}
  @media print {{ .acoes {{ display: none; }} .pg {{ padding: 0; }} .destaque, .g, table {{ break-inside: avoid; }} }}
</style></head><body><div class="pg">
  <header><div><small>Relatório para o cliente · {hoje}</small><h1>Seus produtos na Reforma Tributária</h1></div>
    <div style="text-align:right"><b>{escape(cliente)}</b><br><small>{r['total_produtos']} produtos analisados</small></div></header>

  {destaque}

  <h2>Como os seus produtos ficaram</h2>
  <div class="barra">{barra}</div>
  <div class="grupos">{cartoes}</div>

  {tabela}

  <h2>Os produtos de cada grupo</h2>
  {produtos}

  <section class="como">
    <p><b>Como calculamos.</b> Para cada grupo, multiplicamos as vendas do ano pela alíquota cheia do IBS e da CBS e
    comparamos com o que o grupo paga de fato: nada na alíquota zero e 40% na redução de 60%. Em 2027 usamos
    {pct(c['cbs'])} de CBS e {pct(c['ibs'])} de IBS ({escape(c['nome'])}). Para 2033 usamos {pct(c2['cbs'])} de CBS e
    {pct(c2['ibs'])} de IBS, número indicativo ({escape(c2['nome'])}).</p>
    <p><b>O que este valor não inclui.</b> É o imposto sobre as vendas, antes dos créditos das compras; o efeito
    final no caixa depende também do que a empresa compra. O enquadramento de cada produto foi conferido pelo
    escritório de contabilidade com a tabela oficial publicada pela Receita Federal. Estimativa, não é parecer.</p>
    <p>Fonte das alíquotas de 2027: {escape(c['fonte'])}</p>
  </section>
  <div class="acoes"><button onclick="window.print()">Imprimir ou salvar em PDF</button></div>
</div></body></html>"""
