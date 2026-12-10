"""Gera o DER (diagrama entidade-relacionamento, nível lógico, notação pé de galinha) a partir de copiloto/schema.sql.

Cada tabela com colunas, tipo, PK, FK, NOT NULL e UNIQUE. Nas ligações: dois traços (||) = exatamente um;
traço e círculo (|o) = zero ou um; pé de galinha com círculo (o<) = zero ou muitos.

Saídas: docs/der.svg e docs/der.drawio.   Uso: python scripts/der_banco.py
"""

from __future__ import annotations

import html
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCHEMA = RAIZ / "copiloto" / "schema.sql"
LARG, CAB, LINHA = 300, 30, 17
W, H = 2380, 1130
TOPO, FUNDO = 92, 1040            # faixas livres acima e abaixo das tabelas, para ligações longas

# Colunas (x): acesso | integrações e ERP | empresa e análise | produto | notas do mês | margem (prevista)
POS = {
    "escritorio": (40, 110), "usuario": (40, 250), "sessao": (40, 500), "token_api": (40, 650),
    "integracao": (440, 110), "cliente_integracao": (440, 370), "erp_simulado_produto": (440, 490),
    "envio_erp": (440, 650),
    "empresa": (840, 110), "cadastro": (840, 300), "enquadramento": (840, 540),
    "produto": (1240, 300),
    "envio_nota": (1640, 110), "nota_fiscal": (1640, 280), "item_nota": (1640, 550),
    "cenario_aliquota": (2040, 110), "simulacao": (2040, 300), "resultado_produto": (2040, 460),
}


def ler_schema(texto: str):
    """{tabela: [(coluna, tipo, marcas)]}, tabelas previstas e FKs (tabela, coluna, tabela pai, obrigatória)."""
    tabelas, previstas, fks = {}, set(), []
    prevista = False
    for bloco in re.split(r"\n(?=CREATE TABLE|-- Previstas -)", texto):
        if bloco.startswith("-- Previstas -"):
            prevista = True
            continue
        m = re.match(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*)\);", bloco, re.S)
        if not m:
            continue
        nome, corpo = m.groups()
        cols, unicos = [], set()
        for linha in corpo.splitlines():
            linha = linha.split("--")[0].strip().rstrip(",")
            u = re.match(r"UNIQUE \((.*)\)", linha)
            if u:
                unicos.add(tuple(c.strip() for c in u.group(1).split(",")))
                continue
            if not linha or linha.startswith(("PRIMARY", "CHECK", "FOREIGN")):
                continue
            partes = linha.split()
            col, tipo = partes[0], partes[1]
            marcas = []
            if "PRIMARY KEY" in linha:
                marcas.append("PK")
            ref = re.search(r"REFERENCES (\w+)\(", linha)
            if ref:
                marcas.append("FK")
                fks.append((nome, col, ref.group(1), "NOT NULL" in linha))
            if "NOT NULL" in linha and "PRIMARY KEY" not in linha:
                marcas.append("NN")
            if re.search(r"\bUNIQUE\b", linha):
                marcas.append("UQ")
            cols.append([col, tipo, marcas])
        for grupo in unicos:                       # UNIQUE composto: marca as colunas
            for c in cols:
                if c[0] in grupo and "UQ" not in c[2]:
                    c[2].append("UQ*")
        tabelas[nome] = cols
        if prevista:
            previstas.add(nome)
    return tabelas, previstas, fks


def caixa(nome, cols):
    x, y = POS[nome]
    return x, y, LARG, CAB + LINHA * len(cols) + 8


def especiais_do_layout(pai, filha, cx):
    """Ligações que contornam outras tabelas (pelos corredores entre as colunas ou pelas faixas de cima e de baixo).
    Também usadas por scripts/diagrama_banco.py, que tem o mesmo layout."""
    px, py, pw, ph = cx[pai]
    fx, fy, fw, fh = cx[filha]
    ix, iy, iw, ih = cx["integracao"]
    vao = (iy + ih + cx["cliente_integracao"][1]) / 2          # entre integracao e cliente_integracao
    rotas = {
        ("escritorio", "empresa"): [(px + pw / 2, py), (px + pw / 2, TOPO), (fx + 40, TOPO), (fx + 40, fy)],
        ("empresa", "usuario"): [(px, py + 80), (px - 65, py + 80), (px - 65, vao), (fx + fw, vao)],
        ("empresa", "cliente_integracao"): [(px, py + 100), (px - 50, py + 100), (px - 50, fy + 36), (fx + fw, fy + 36)],
        ("empresa", "erp_simulado_produto"): [(px, py + 120), (px - 35, py + 120), (px - 35, fy + 50),
                                              (fx + fw, fy + 50)],
        ("cadastro", "envio_erp"): [(px, py + 150), (px - 20, py + 150), (px - 20, fy + 50), (fx + fw, fy + 50)],
        ("usuario", "token_api"): [(px, py + ph - 20), (20, py + ph - 20), (20, fy + 40), (fx, fy + 40)],
        ("empresa", "produto"): [(px + pw, py + 110), (px + pw + 50, py + 110), (px + pw + 50, fy + 40), (fx, fy + 40)],
        ("produto", "enquadramento"): [(px, py + 120), (px - 50, py + 120), (px - 50, fy + 60), (fx + fw, fy + 60)],
        ("empresa", "nota_fiscal"): [(px + pw, py + 90), (fx - 50, py + 90), (fx - 50, fy + 50), (fx, fy + 50)],
        ("produto", "item_nota"): [(px + pw, py + 100), (fx - 35, py + 100), (fx - 35, fy + 60), (fx, fy + 60)],
        ("empresa", "simulacao"): [(px + pw - 40, py), (px + pw - 40, TOPO), (fx - 50, TOPO), (fx - 50, fy + 50),
                                   (fx, fy + 50)],
        ("produto", "resultado_produto"): [(px + pw / 2, py + ph), (px + pw / 2, FUNDO), (fx + fw / 2, FUNDO),
                                           (fx + fw / 2, fy + fh)],
    }
    return {(pai, filha): rotas[(pai, filha)]} if (pai, filha) in rotas else {}


def rota(pai, filha, cx):
    """Pontos da ligação, do pai (lado "um") para a filha (lado "muitos")."""
    px, py, pw, ph = cx[pai]
    fx, fy, fw, fh = cx[filha]
    especiais = especiais_do_layout(pai, filha, cx)
    if (pai, filha) in especiais:
        return especiais[(pai, filha)]
    if fx >= px + pw or px >= fx + fw:              # lado a lado
        y = max(py, fy) + 45
        return [(px + pw, y), (fx, y)] if fx > px else [(px, y), (fx + fw, y)]
    x = px + pw / 2                                   # um em cima do outro
    return [(x, py + ph), (x, fy)] if fy > py else [(x, py), (x, fy + fh)]


def _versor(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = max((dx * dx + dy * dy) ** 0.5, 1)
    return dx / n, dy / n


def ponta_um(p, q, obrigatoria, cor):
    """Lado "um" na ponta p (linha indo para q): || obrigatório, |o opcional."""
    ux, uy = _versor(p, q)
    nx, ny = -uy, ux
    s = []
    for d in ((10, 18) if obrigatoria else (10,)):
        cx, cy = p[0] + ux * d, p[1] + uy * d
        s.append(f'<line x1="{cx + nx * 7:.1f}" y1="{cy + ny * 7:.1f}" x2="{cx - nx * 7:.1f}" y2="{cy - ny * 7:.1f}" '
                 f'stroke="{cor}" stroke-width="1.6"/>')
    if not obrigatoria:
        cx, cy = p[0] + ux * 22, p[1] + uy * 22
        s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="#ffffff" stroke="{cor}" stroke-width="1.5"/>')
    return s


def ponta_muitos(p, q, cor):
    """Lado "muitos" na ponta p (linha indo para q): pé de galinha com círculo (zero ou muitos)."""
    ux, uy = _versor(p, q)
    nx, ny = -uy, ux
    bx, by = p[0] + ux * 16, p[1] + uy * 16
    s = [f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{p[0] + nx * k:.1f}" y2="{p[1] + ny * k:.1f}" stroke="{cor}" '
         f'stroke-width="1.6"/>' for k in (-9, 0, 9)]
    cx, cy = p[0] + ux * 25, p[1] + uy * 25
    s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="#ffffff" stroke="{cor}" stroke-width="1.5"/>')
    return s


def svg(tabelas, previstas, fks):
    cx = {n: caixa(n, c) for n, c in tabelas.items()}
    tinta, cor = "#15212c", "#4a5563"
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         'font-family="IBM Plex Sans, Arial, sans-serif">', f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="40" y="40" font-size="24" font-weight="700" fill="{tinta}">DER do banco de dados · Copiloto da '
         'Reforma Tributária (Grupo 4)</text>',
         '<text x="40" y="64" font-size="13" fill="#4a5563">Nível lógico (SQLite), notação pé de galinha. '
         'PK = chave primária, FK = chave estrangeira, NN = obrigatório, UQ = único (UQ* = único em conjunto).</text>']
    for filha, col, pai, obrig in fks:
        pts = rota(pai, filha, cx)
        traco = ' stroke-dasharray="7 5"' if filha in previstas else ""
        s.append(f'<polyline points="{" ".join(f"{x:.0f},{y:.0f}" for x, y in pts)}" fill="none" stroke="{cor}" '
                 f'stroke-width="1.5"{traco}/>')
        s += ponta_um(pts[0], pts[1], obrig, cor) + ponta_muitos(pts[-1], pts[-2], cor)
    for nome, cols in tabelas.items():
        x, y, w, h = cx[nome]
        prev = nome in previstas
        fundo, borda, cab = ("#f6f7f8", "#8a96a3", "#e3e7eb") if prev else ("#ffffff", "#3d6fa8", "#dceaf7")
        traco = ' stroke-dasharray="7 5"' if prev else ""
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fundo}" stroke="{borda}" stroke-width="1.6"'
                 f'{traco}/><rect x="{x + 0.8}" y="{y + 0.8}" width="{w - 1.6}" height="{CAB - 1}" fill="{cab}"/>'
                 f'<text x="{x + 10}" y="{y + 20}" font-size="14" font-weight="700" fill="{tinta}">'
                 f'{html.escape(nome)}{" (prevista)" if prev else ""}</text>'
                 f'<line x1="{x}" y1="{y + CAB}" x2="{x + w}" y2="{y + CAB}" stroke="{borda}"/>')
        for i, (col, tipo, marcas) in enumerate(cols):
            yy = y + CAB + 14 + i * LINHA
            chave = "PK" in marcas or "FK" in marcas
            s.append(f'<text x="{x + 10}" y="{yy}" font-size="12" fill="{tinta}"'
                     f'{" font-weight=\"700\"" if chave else ""}>{html.escape(col)}</text>'
                     f'<text x="{x + 176}" y="{yy}" font-size="11" fill="#4a5563" font-family="IBM Plex Mono, '
                     f'monospace">{tipo}</text><text x="{x + w - 8}" y="{yy}" font-size="10.5" text-anchor="end" '
                     f'fill="#3d6fa8" font-weight="600">{" ".join(marcas)}</text>')
    leg = ["Azul: tabelas em uso. Cinza tracejado: previstas no roadmap (relatório de margem).",
           "Pontas: || = exatamente um · |o = zero ou um · o< = zero ou muitos. Ex.: uma empresa tem zero ou muitos "
           "produtos; cada produto é de exatamente uma empresa.",
           "Gerado de copiloto/schema.sql por scripts/der_banco.py. Sem CNPJ, CPF, nome ou endereço; datas em UTC."]
    for i, t in enumerate(leg):
        s.append(f'<text x="40" y="{H - 58 + i * 19}" font-size="12.5" fill="#4a5563">{html.escape(t)}</text>')
    s.append("</svg>")
    return "\n".join(s)


def drawio(tabelas, previstas, fks):
    cx = {n: caixa(n, c) for n, c in tabelas.items()}
    cel = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>',
           '<mxCell id="t" value="DER do banco de dados · Copiloto da Reforma Tributária (Grupo 4)" '
           'style="text;html=1;fontSize=20;fontStyle=1;align=left;" vertex="1" parent="1">'
           '<mxGeometry x="40" y="15" width="900" height="36" as="geometry"/></mxCell>']
    for nome, cols in tabelas.items():
        x, y, w, h = cx[nome]
        prev = nome in previstas
        linhas = "<br>".join((f"<b>{c}</b>" if ("PK" in m or "FK" in m) else c) + f" <i>{t}</i> " + " ".join(m)
                             for c, t, m in cols)
        valor = html.escape(f"<b>{nome}{' (prevista)' if prev else ''}</b><hr>{linhas}")
        estilo = ("rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacingLeft=8;fontSize=11;"
                  + ("fillColor=#f6f7f8;strokeColor=#8a96a3;dashed=1;" if prev else "fillColor=#ffffff;strokeColor=#6c8ebf;"))
        cel.append(f'<mxCell id="{nome}" value="{valor}" style="{estilo}" vertex="1" parent="1">'
                   f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (filha, col, pai, obrig) in enumerate(fks):
        estilo = ("edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=ERzeroToMany;endFill=0;"
                  f"startArrow={'ERmandOne' if obrig else 'ERzeroToOne'};startFill=0;"
                  + ("dashed=1;" if filha in previstas else ""))
        cel.append(f'<mxCell id="fk{i}" value="" style="{estilo}" edge="1" parent="1" source="{pai}" target="{filha}">'
                   '<mxGeometry relative="1" as="geometry"/></mxCell>')
    return (f'<mxfile host="app.diagrams.net"><diagram name="DER" id="der"><mxGraphModel dx="{W}" dy="{H}" grid="1" '
            f'gridSize="10" page="1" pageWidth="{W}" pageHeight="{H}"><root>' + "".join(cel) +
            "</root></mxGraphModel></diagram></mxfile>")


def main():
    tabelas, previstas, fks = ler_schema(SCHEMA.read_text(encoding="utf-8"))
    faltando = set(tabelas) - set(POS)
    if faltando:
        raise SystemExit(f"Tabela sem posição no DER: {', '.join(sorted(faltando))}. Inclua em POS.")
    (RAIZ / "docs" / "der.svg").write_text(svg(tabelas, previstas, fks), encoding="utf-8")
    (RAIZ / "docs" / "der.drawio").write_text(drawio(tabelas, previstas, fks), encoding="utf-8")
    print(f"{len(tabelas)} tabelas ({len(previstas)} previstas), {len(fks)} chaves estrangeiras")


if __name__ == "__main__":
    main()
