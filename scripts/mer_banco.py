"""Desenha o MER (modelo entidade-relacionamento, conceitual) do banco do Copiloto.

Entidades em retângulos, relacionamentos em losangos, atributos em círculos (identificador preenchido) e
cardinalidade (mín, máx). O modelo lógico (tabelas e colunas) é outro desenho: docs/modelo-de-dados.svg, gerado
do schema.sql. Se uma entidade ou ligação mudar no schema.sql, atualize também este arquivo.

Saídas: docs/mer.svg e docs/mer.drawio.   Uso: python scripts/mer_banco.py
"""

from __future__ import annotations

import html
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
C1, C2, CE, C3, C4, C5 = 420, 830, 1245, 1660, 2070, 2460
R1, R2, R3 = 250, 540, 810
W, H = 2720, 990
EW, EH = 204, 50                      # entidade
DW, DH = 124, 50                      # losango

# nome: (rótulo, x, y, prevista, atributos [o primeiro é o identificador], lado do leque de atributos)
ENTIDADES = {
    "cadastro": ("CADASTRO (ENVIO)", C1, R1, False,
                 ["id_cadastro", "origem (planilha, SPED, XML, Omie)", "nome do arquivo", "IA usada", "data do envio",
                  "conferência dos aprovados pela regra"],
                 "left"),
    "empresa": ("EMPRESA", C2, R1, False, ["id_empresa", "apelido (sem CNPJ)", "regime tributário", "UF"], "up-left"),
    "envio": ("ENVIO DE NOTAS", CE, R1, False, ["id_envio", "data do envio", "quantos arquivos",
                                                "arquivos não lidos (motivo)"], "down"),
    "nota": ("NOTA FISCAL", C3, R1, False, ["id_nota", "chave de acesso", "modelo (NF-e/NFC-e)",
                                           "número", "competência (mês)", "data de emissão"], "right"),
    "simulacao": ("SIMULAÇÃO", C4, R1, True, ["id_simulacao", "data"], "up-right"),
    "cenario": ("CENÁRIO DE ALÍQUOTA", C5, R1, False, ["id_cenario", "ano", "alíquota da CBS", "alíquota do IBS",
                                                       "fonte"], "down"),
    "enquadramento": ("ENQUADRAMENTO", C1, R2, False,
                      ["id_enquadramento", "sugestão da IA", "confiança", "conferência da tabela oficial",
                       "situação (automático/fila)", "decisão final", "cClassTrib", "decidido por"], "left"),
    "produto": ("PRODUTO", C2, R2, False, ["id_produto", "código", "descrição", "NCM", "GTIN", "unidade"],
                "down-left"),
    "item": ("ITEM DA NOTA", C3, R2, False, ["id_item", "CFOP", "quantidade e valor", "cClassTrib emitido",
                                             "cClassTrib aprovado", "situação na conferência"], "right"),
    "resultado": ("RESULTADO POR PRODUTO", C4, R3, True,
                  ["id_resultado", "preço médio", "custo médio", "carga atual", "carga nova",
                   "margem atual e nova", "preço sugerido"], "right"),
}

# (verbo, entidade A, card. junto de A, entidade B, card. junto de B, pontos A→B, posição do losango, prevista)
L, R, T, B = (lambda n: (ENTIDADES[n][1] - EW / 2, ENTIDADES[n][2]), lambda n: (ENTIDADES[n][1] + EW / 2, ENTIDADES[n][2]),
              lambda n: (ENTIDADES[n][1], ENTIDADES[n][2] - EH / 2), lambda n: (ENTIDADES[n][1], ENTIDADES[n][2] + EH / 2))
RELACOES = [
    ("ENVIA", "empresa", "(1,1)", "cadastro", "(0,N)", [L("empresa"), R("cadastro")], ((C1 + C2) / 2, R1), False),
    ("GERA", "cadastro", "(1,1)", "enquadramento", "(1,N)", [B("cadastro"), T("enquadramento")],
     (C1, (R1 + R2) / 2), False),
    ("POSSUI", "empresa", "(1,1)", "produto", "(0,N)", [B("empresa"), T("produto")], (C2, (R1 + R2) / 2), False),
    ("CLASSIFICA", "produto", "(1,1)", "enquadramento", "(1,N)", [L("produto"), R("enquadramento")],
     ((C1 + C2) / 2, R2), False),
    ("ENVIA NOTAS", "empresa", "(1,1)", "envio", "(0,N)", [R("empresa"), L("envio")], ((C2 + CE) / 2, R1), False),
    ("TRAZ", "envio", "(1,1)", "nota", "(0,N)", [R("envio"), L("nota")], ((CE + C3) / 2, R1), False),
    ("CONTÉM", "nota", "(1,1)", "item", "(1,N)", [B("nota"), T("item")], (C3, (R1 + R2) / 2), False),
    ("APARECE EM", "produto", "(0,1)", "item", "(0,N)", [R("produto"), L("item")], ((C2 + C3) / 2, R2), False),
    ("SIMULA", "empresa", "(1,1)", "simulacao", "(0,N)", [(C2 + 40, R1 - EH / 2), (C2 + 40, 120), (C4, 120),
                                                          T("simulacao")], (C3, 120), True),
    ("USA", "cenario", "(1,1)", "simulacao", "(0,N)", [L("cenario"), R("simulacao")], ((C4 + C5) / 2, R1), True),
    ("PRODUZ", "simulacao", "(1,1)", "resultado", "(1,N)", [B("simulacao"), T("resultado")], (C4, R2), True),
    ("TEM", "produto", "(1,1)", "resultado", "(0,N)", [B("produto"), (C2, R3), L("resultado")], (C3, R3), True),
]

COR = {"tinta": "#15212c", "linha": "#4a5563", "ent": "#dceaf7", "ent_borda": "#3d6fa8", "prev": "#f1f3f5",
       "prev_borda": "#8a96a3", "rel": "#fff4dc", "rel_borda": "#b07d1a"}


def leque(nome):
    """Pontos do leque de atributos: (âncora, [(x do círculo, y, rótulo, identificador)], alinhamento do texto)."""
    _, x, y, _, attrs, lado = ENTIDADES[nome]
    n, passo = len(attrs), 19
    if lado == "left":
        ax, ay, cx, alinha = x - EW / 2, y, x - EW / 2 - 50, "end"
        pts = [(cx, ay + (i - (n - 1) / 2) * passo) for i in range(n)]
    elif lado == "right":
        ax, ay, cx, alinha = x + EW / 2, y, x + EW / 2 + 50, "start"
        pts = [(cx, ay + (i - (n - 1) / 2) * passo) for i in range(n)]
    elif lado in ("up-left", "up-right"):
        sinal = -1 if lado == "up-left" else 1
        ax, ay = x + sinal * 55, y - EH / 2
        alinha = "end" if sinal < 0 else "start"
        pts = [(ax + sinal * 45, ay - 16 - i * passo) for i in range(n)]
    elif lado == "down-left":
        ax, ay, alinha = x - 55, y + EH / 2, "end"
        pts = [(ax - 45, ay + 16 + i * passo) for i in range(n)]
    else:  # down: à direita, para baixo
        ax, ay, alinha = x + 20, y + EH / 2, "start"
        pts = [(ax + 45, ay + 16 + i * passo) for i in range(n)]
    return (ax, ay), [(px, py, a, i == 0) for i, (px, py) in enumerate(pts) for a in [attrs[i]]], alinha


def rotulo_card(p0, p1, texto):
    """Cardinalidade junto da ponta p0, deslocada para fora da linha."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    comp = max((dx * dx + dy * dy) ** 0.5, 1)
    ux, uy = dx / comp, dy / comp
    if abs(ux) > abs(uy):                  # linha horizontal: rótulo acima, perto da entidade (o losango é perto)
        x, y = p0[0] + ux * 20, p0[1] - 9
    else:                                   # vertical: à direita
        x, y = p0[0] + 26, p0[1] + uy * 30
    return x, y + 4, texto


def svg():
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         'font-family="IBM Plex Sans, Arial, sans-serif">', f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="40" y="46" font-size="26" font-weight="700" fill="{COR["tinta"]}">MER do banco de dados · '
         'Copiloto da Reforma Tributária (Grupo 4)</text>',
         f'<text x="40" y="72" font-size="14" fill="#4a5563">Modelo conceitual. Entidades em retângulos, '
         'relacionamentos em losangos, atributos em círculos (preenchido = identificador), cardinalidade (mín, máx).'
         '</text>']
    for verbo, a, ca, b, cb, pts, (dx, dy), prev in RELACOES:
        traco = ' stroke-dasharray="7 5"' if prev else ""
        s.append(f'<polyline points="{" ".join(f"{x:.0f},{y:.0f}" for x, y in pts)}" fill="none" '
                 f'stroke="{COR["linha"]}" stroke-width="1.6"{traco}/>')
        for x, y, t in (rotulo_card(pts[0], pts[1], ca), rotulo_card(pts[-1], pts[-2], cb)):
            s.append(f'<text x="{x:.0f}" y="{y:.0f}" font-size="13" font-weight="600" text-anchor="middle" '
                     f'fill="{COR["tinta"]}">{t}</text>')
        losango = f"{dx},{dy - DH / 2} {dx + DW / 2},{dy} {dx},{dy + DH / 2} {dx - DW / 2},{dy}"
        s.append(f'<polygon points="{losango}" fill="{COR["prev"] if prev else COR["rel"]}" '
                 f'stroke="{COR["prev_borda"] if prev else COR["rel_borda"]}" stroke-width="1.6"{traco}/>'
                 f'<text x="{dx}" y="{dy + 4.5}" font-size="12" font-weight="700" text-anchor="middle" '
                 f'fill="{COR["tinta"]}">{html.escape(verbo)}</text>')
    for nome, (rot, x, y, prev, _, _) in ENTIDADES.items():
        (ax, ay), atributos, alinha = leque(nome)
        for px, py, a, ident in atributos:
            s.append(f'<line x1="{ax:.0f}" y1="{ay:.0f}" x2="{px:.0f}" y2="{py:.0f}" stroke="{COR["linha"]}" '
                     'stroke-width="1"/>'
                     f'<circle cx="{px:.0f}" cy="{py:.0f}" r="5" fill="{COR["tinta"] if ident else "#ffffff"}" '
                     f'stroke="{COR["tinta"]}" stroke-width="1.2"/>')
            tx = px - 9 if alinha == "end" else px + 9
            peso = ' font-weight="700"' if ident else ""
            s.append(f'<text x="{tx:.0f}" y="{py + 4:.0f}" font-size="12" text-anchor="{alinha}" '
                     f'fill="{COR["tinta"]}"{peso}>{html.escape(a)}</text>')
        traco = ' stroke-dasharray="7 5"' if prev else ""
        s.append(f'<rect x="{x - EW / 2}" y="{y - EH / 2}" width="{EW}" height="{EH}" '
                 f'fill="{COR["prev"] if prev else COR["ent"]}" stroke="{COR["prev_borda"] if prev else COR["ent_borda"]}" '
                 f'stroke-width="1.8"{traco}/><text x="{x}" y="{y + 5}" font-size="13.5" font-weight="700" '
                 f'text-anchor="middle" fill="{COR["tinta"]}">{html.escape(rot)}</text>')
    leg = ["Azul e laranja: em uso (as notas do mês desde 10/12/2026). Cinza tracejado: previsto no roadmap (relatório "
           "de margem).",
           "Lê-se, por exemplo: uma EMPRESA envia (0,N) CADASTROS; cada CADASTRO é enviado por (1,1) EMPRESA.",
           "Privacidade: não há CNPJ, CPF, nome nem endereço. A empresa é identificada por um apelido.",
           "Modelo lógico (tabelas e colunas): docs/modelo-de-dados.svg, gerado de copiloto/schema.sql."]
    for i, t in enumerate(leg):
        s.append(f'<text x="40" y="{H - 82 + i * 20}" font-size="13" fill="#4a5563">{html.escape(t)}</text>')
    s.append("</svg>")
    return "\n".join(s)


def drawio():
    cel, n = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>'], 0

    def novo(valor, estilo, x, y, w, h):
        nonlocal n
        n += 1
        cel.append(f'<mxCell id="v{n}" value="{html.escape(valor)}" style="{estilo}" vertex="1" parent="1">'
                   f'<mxGeometry x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" as="geometry"/></mxCell>')
        return f"v{n}"

    def linha(pts, tracejado=False):
        nonlocal n
        n += 1
        meio = "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}"/>' for x, y in pts[1:-1])
        cel.append(f'<mxCell id="e{n}" style="endArrow=none;html=1;{"dashed=1;" if tracejado else ""}" edge="1" '
                   f'parent="1"><mxGeometry relative="1" as="geometry"><mxPoint x="{pts[0][0]:.0f}" '
                   f'y="{pts[0][1]:.0f}" as="sourcePoint"/><mxPoint x="{pts[-1][0]:.0f}" y="{pts[-1][1]:.0f}" '
                   f'as="targetPoint"/><Array as="points">{meio}</Array></mxGeometry></mxCell>')

    novo("MER do banco de dados · Copiloto da Reforma Tributária (Grupo 4)",
         "text;html=1;fontSize=22;fontStyle=1;align=left;", 40, 20, 1200, 36)
    for verbo, a, ca, b, cb, pts, (dx, dy), prev in RELACOES:
        linha(pts, prev)
        for x, y, t in (rotulo_card(pts[0], pts[1], ca), rotulo_card(pts[-1], pts[-2], cb)):
            novo(t, "text;html=1;fontStyle=1;align=center;", x - 25, y - 14, 50, 18)
        estilo = ("rhombus;whiteSpace=wrap;html=1;fontStyle=1;" +
                  ("fillColor=#f1f3f5;strokeColor=#8a96a3;dashed=1;" if prev else "fillColor=#fff2cc;strokeColor=#d6b656;"))
        novo(verbo, estilo, dx - DW / 2, dy - DH / 2, DW, DH)
    for nome, (rot, x, y, prev, _, _) in ENTIDADES.items():
        (ax, ay), atributos, alinha = leque(nome)
        for px, py, a, ident in atributos:
            linha([(ax, ay), (px, py)])
            novo("", "ellipse;html=1;" + ("fillColor=#000000;" if ident else "fillColor=#ffffff;"), px - 5, py - 5, 10, 10)
            tw = 220
            novo(a, f"text;html=1;align={'right' if alinha == 'end' else 'left'};" + ("fontStyle=1;" if ident else ""),
                 (px - 9 - tw) if alinha == "end" else px + 9, py - 9, tw, 18)
        estilo = ("rounded=0;whiteSpace=wrap;html=1;fontStyle=1;" +
                  ("fillColor=#f1f3f5;strokeColor=#8a96a3;dashed=1;" if prev else "fillColor=#dae8fc;strokeColor=#6c8ebf;"))
        novo(rot, estilo, x - EW / 2, y - EH / 2, EW, EH)
    return (f'<mxfile host="app.diagrams.net"><diagram name="MER" id="mer"><mxGraphModel dx="{W}" dy="{H}" grid="1" '
            f'gridSize="10" page="1" pageWidth="{W}" pageHeight="{H}"><root>' + "".join(cel) +
            "</root></mxGraphModel></diagram></mxfile>")


def main():
    (RAIZ / "docs" / "mer.svg").write_text(svg(), encoding="utf-8")
    (RAIZ / "docs" / "mer.drawio").write_text(drawio(), encoding="utf-8")
    print(f"{len(ENTIDADES)} entidades, {len(RELACOES)} relacionamentos")


if __name__ == "__main__":
    main()
