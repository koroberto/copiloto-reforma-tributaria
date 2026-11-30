"""Gera o diagrama do modelo de dados a partir de copiloto/schema.sql (o diagrama nunca fica diferente do banco).

Saídas: docs/modelo-de-dados.svg (para ver e para o PNG) e docs/modelo-de-dados.drawio (para editar no draw.io).
Uso:  python scripts/diagrama_banco.py
"""

from __future__ import annotations

import html
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCHEMA = RAIZ / "copiloto" / "schema.sql"
LARG, CAB, LINHA = 250, 28, 17

# posição de cada tabela (x, y) e o caminho de cada ligação (pai → filha), com pontos de dobra
POS = {
    "cadastro": (40, 80), "empresa": (360, 80), "nota_fiscal": (680, 80), "simulacao": (1000, 80),
    "enquadramento": (40, 320), "produto": (360, 320), "item_nota": (680, 320), "cenario_aliquota": (1000, 240),
    "resultado_produto": (1000, 460),
}


def ler_schema(texto: str):
    tabelas, previstas, ligacoes = {}, set(), []
    prevista = False
    for bloco in re.split(r"\n(?=CREATE TABLE|-- Previstas -)", texto):
        if bloco.startswith("-- Previstas -"):
            prevista = True
            continue
        m = re.match(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*)\);", bloco, re.S)
        if not m:
            continue
        nome, corpo = m.groups()
        colunas = []
        for linha in corpo.splitlines():
            linha = linha.split("--")[0].strip().rstrip(",")
            if not linha or linha.startswith(("UNIQUE", "PRIMARY", "CHECK", "FOREIGN")):
                continue
            col = linha.split()[0]
            marca = " (PK)" if "PRIMARY KEY" in linha else ""
            ref = re.search(r"REFERENCES (\w+)\(", linha)
            if ref:
                marca = " (FK)"
                ligacoes.append((ref.group(1), nome))
            colunas.append(col + marca)
        tabelas[nome] = colunas
        if prevista:
            previstas.add(nome)
    return tabelas, previstas, ligacoes


def caixa(nome, colunas):
    x, y = POS[nome]
    return x, y, LARG, CAB + LINHA * len(colunas) + 10


def caminho(pai, filha, caixas):
    """Pontos da ligação, saindo do lado do pai voltado para a filha e chegando no lado oposto da filha."""
    px, py, pw, ph = caixas[pai]
    fx, fy, fw, fh = caixas[filha]
    especiais = {  # rotas que contornam outras tabelas
        ("empresa", "simulacao"): [(px + pw * 0.75, py), (px + pw * 0.75, 50), (fx + fw / 2, 50), (fx + fw / 2, fy)],
        ("simulacao", "resultado_produto"): [(px + pw, py + 40), (px + pw + 30, py + 40),
                                             (px + pw + 30, fy + 40), (fx + fw, fy + 40)],
        ("produto", "resultado_produto"): [(px + pw / 2, py + ph), (px + pw / 2, 760), (fx + fw / 2, 760),
                                           (fx + fw / 2, fy + fh)],
    }
    if (pai, filha) in especiais:
        return especiais[(pai, filha)]
    if abs(py - fy) < 5 or (fx >= px + pw or px >= fx + fw):        # lado a lado: linha horizontal
        y = max(py, fy) + 40
        return [(px + pw, y), (fx, y)] if fx > px else [(px, y), (fx + fw, y)]
    x = min(px, fx) + LARG / 2                                        # um em cima do outro: linha vertical
    return [(x, py + ph), (x, fy)] if fy > py else [(x, py), (x, fy + fh)]


def svg(tabelas, previstas, ligacoes):
    caixas = {n: caixa(n, c) for n, c in tabelas.items()}
    alt = 840
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1300" height="{alt}" viewBox="0 0 1300 {alt}" '
         'font-family="IBM Plex Sans, Arial, sans-serif">',
         '<defs><marker id="seta" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" '
         'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#555"/></marker></defs>',
         f'<rect width="1300" height="{alt}" fill="#ffffff"/>',
         '<text x="40" y="34" font-size="22" font-weight="700" fill="#15212c">Modelo de dados v2 (Grupo 4) · '
         'banco SQLite do Copiloto</text>']
    for pai, filha in ligacoes:
        pts = caminho(pai, filha, caixas)
        d = " ".join(f"{x:.0f},{y:.0f}" for x, y in pts)
        tracejado = ' stroke-dasharray="6 4"' if filha in previstas else ""
        s.append(f'<polyline points="{d}" fill="none" stroke="#555" stroke-width="1.4"{tracejado} '
                 'marker-end="url(#seta)"/>')
        (x1, y1), (x2, y2) = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        s.append(f'<rect x="{mx - 15:.0f}" y="{my - 9:.0f}" width="30" height="16" fill="#ffffff"/>'
                 f'<text x="{mx:.0f}" y="{my + 4:.0f}" font-size="11" text-anchor="middle" fill="#333">1:N</text>')
    for nome, cols in tabelas.items():
        x, y, w, h = caixas[nome]
        prev = nome in previstas
        fundo, borda = ("#f1f3f5", "#8a96a3") if prev else ("#dceaf7", "#3d6fa8")
        tracejado = ' stroke-dasharray="6 4"' if prev else ""
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fundo}" stroke="{borda}" '
                 f'stroke-width="1.4"{tracejado}/>')
        titulo = nome.upper() + (" (prevista)" if prev else "")
        s.append(f'<text x="{x + 10}" y="{y + 19}" font-size="13" font-weight="700" fill="#15212c">'
                 f'{html.escape(titulo)}</text><line x1="{x}" y1="{y + CAB}" x2="{x + w}" y2="{y + CAB}" '
                 f'stroke="{borda}"/>')
        for i, c in enumerate(cols):
            peso = ' font-weight="600"' if c.endswith(("(PK)", "(FK)")) else ""
            s.append(f'<text x="{x + 10}" y="{y + CAB + 15 + i * LINHA}" font-size="12" fill="#15212c"{peso}>'
                     f'{html.escape(c)}</text>')
    nota = ["Azul: tabelas em uso desde 30/11/2026. Cinza tracejado: previstas no roadmap.",
            "Sem CNPJ, CPF, nome ou endereço: a empresa é um apelido; da nota fica só o que o cálculo usa.",
            "Fonte: copiloto/schema.sql (o diagrama é gerado dele por scripts/diagrama_banco.py)."]
    for i, t in enumerate(nota):
        s.append(f'<text x="40" y="{alt - 22 - (len(nota) - 1 - i) * 16:.0f}" font-size="12" fill="#444">'
                 f'{html.escape(t)}</text>')
    s.append("</svg>")
    return "\n".join(s)


def drawio(tabelas, previstas, ligacoes):
    caixas = {n: caixa(n, c) for n, c in tabelas.items()}
    cel = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>',
           '<mxCell id="t" value="Modelo de dados v2 (Grupo 4) · banco SQLite do Copiloto" '
           'style="text;html=1;fontSize=20;fontStyle=1;align=left;" vertex="1" parent="1">'
           '<mxGeometry x="40" y="10" width="900" height="40" as="geometry"/></mxCell>']
    for nome, cols in tabelas.items():
        x, y, w, h = caixas[nome]
        prev = nome in previstas
        valor = html.escape(f"<b>{nome.upper()}{' (prevista)' if prev else ''}</b><hr>" + "<br>".join(cols))
        estilo = ("rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacingLeft=8;"
                  + ("fillColor=#f1f3f5;strokeColor=#8a96a3;dashed=1;" if prev else "fillColor=#dae8fc;strokeColor=#6c8ebf;"))
        cel.append(f'<mxCell id="{nome}" value="{valor}" style="{estilo}" vertex="1" parent="1">'
                   f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (pai, filha) in enumerate(ligacoes):
        estilo = "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=block;" + ("dashed=1;" if filha in previstas else "")
        cel.append(f'<mxCell id="e{i}" value="1:N" style="{estilo}" edge="1" parent="1" source="{pai}" target="{filha}">'
                   '<mxGeometry relative="1" as="geometry"/></mxCell>')
    return ('<mxfile host="app.diagrams.net"><diagram name="Modelo de dados v2" id="v2"><mxGraphModel dx="1300" '
            'dy="840" grid="1" gridSize="10" page="1" pageWidth="1300" pageHeight="840"><root>'
            + "".join(cel) + "</root></mxGraphModel></diagram></mxfile>")


def main():
    tabelas, previstas, ligacoes = ler_schema(SCHEMA.read_text(encoding="utf-8"))
    faltando = set(tabelas) - set(POS)
    if faltando:
        raise SystemExit(f"Tabela sem posição no diagrama: {', '.join(sorted(faltando))}. Inclua em POS.")
    (RAIZ / "docs" / "modelo-de-dados.svg").write_text(svg(tabelas, previstas, ligacoes), encoding="utf-8")
    (RAIZ / "docs" / "modelo-de-dados.drawio").write_text(drawio(tabelas, previstas, ligacoes), encoding="utf-8")
    print(f"{len(tabelas)} tabelas ({len(previstas)} previstas), {len(ligacoes)} ligações")


if __name__ == "__main__":
    main()
