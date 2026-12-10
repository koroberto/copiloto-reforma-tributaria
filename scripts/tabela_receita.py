"""Extrai da calculadora oficial da Receita a tabela "NCM → tratamento com redução de alíquota" e a tabela
completa de cClassTrib do IBS e da CBS que valem para NF-e e NFC-e (REQ-77).

Fonte: github.com/ReceitaFederal/calculadora-rtc-regime-regular (licença MIT, Portaria Cotec nº 342/2026).
O banco da calculadora é gerado pelas migrações SQL do Flyway; aqui elas são aplicadas direto no SQLite,
em memória, sem precisar de Java.

Uso:
    git clone --depth 1 https://github.com/ReceitaFederal/calculadora-rtc-regime-regular.git /tmp/rfb
    python scripts/tabela_receita.py /tmp/rfb            # grava dados/receita/*.csv e origem.json
    # para repetir exatamente a extração do projeto: git -C /tmp/rfb checkout <commit do origem.json>
"""

import csv
import glob
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

DESTINO = Path(__file__).resolve().parent.parent / "dados" / "receita"
CBS = 2  # TBTO_ID da CBS; o percentual de redução é o mesmo para CBS e IBS nesses tratamentos


def montar_banco(clone: Path) -> sqlite3.Connection:
    sql_dir = clone / "flyway" / "sql"
    arquivos = [sql_dir / "criacao" / "B0001__sistema_tributario_completo.sql"]
    arquivos += sorted((Path(p) for p in glob.glob(str(sql_dir / "manutencao" / "V*.sql"))),
                       key=lambda p: int(p.name[1:5]))
    con = sqlite3.connect(":memory:", isolation_level=None)
    for arquivo in arquivos:
        # As migrações reescrevem tabelas em ordem que o Flyway tolera; a integridade é conferida no fim.
        sql = re.sub(r"(?im)^\s*PRAGMA\s+foreign_keys\s*=\s*ON\s*;", "", arquivo.read_text(encoding="utf-8"))
        con.execute("PRAGMA foreign_keys=OFF")
        con.executescript(sql)
    violacoes = con.execute("PRAGMA foreign_key_check").fetchall()
    if violacoes:
        raise SystemExit(f"Base inconsistente: {len(violacoes)} violações de chave estrangeira")
    return con, len(arquivos)


def main(clone: str) -> None:
    clone = Path(clone)
    con, n_migracoes = montar_banco(clone)
    hoje = date.today().isoformat()
    vigente = "({c}_INICIO_VIGENCIA <= :hoje AND ({c}_FIM_VIGENCIA IS NULL OR {c}_FIM_VIGENCIA >= :hoje))"

    linhas = con.execute(f"""
        SELECT n.NCMA_ID, n.NCMA_NCM_CD, ct.CLTR_CD, ct.CLTR_DESCRICAO, a.ANXO_NUMERO, p.PERE_VALOR
        FROM NCM_APLICAVEL n
        JOIN CLASSIFICACAO_TRIBUTARIA ct ON ct.CLTR_ID = n.NCMA_CLTR_ID
        JOIN PERCENTUAL_REDUCAO p ON p.PERE_CLTR_ID = ct.CLTR_ID AND p.PERE_TBTO_ID = {CBS}
        LEFT JOIN ANEXO a ON a.ANXO_ID = n.NCMA_ANXO_ID
        WHERE {vigente.format(c='n.NCMA')} AND {vigente.format(c='p.PERE')}
        ORDER BY n.NCMA_NCM_CD, ct.CLTR_CD""", {"hoje": hoje}).fetchall()
    ids = {l[0] for l in linhas}
    excecoes = [e for e in con.execute(f"""
        SELECT ENCM_NCMA_ID, ENCM_NCM_CD FROM EXCECAO_NCM_APLICAVEL e
        WHERE {vigente.format(c='e.ENCM')} ORDER BY 1, 2""", {"hoje": hoje}) if e[0] in ids]

    DESTINO.mkdir(parents=True, exist_ok=True)
    with open(DESTINO / "ncm_tratamento.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ncma_id", "ncm_prefixo", "cclasstrib", "descricao", "anexo", "reducao_pct"])
        w.writerows(linhas)
    with open(DESTINO / "ncm_excecao.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ncma_id", "ncm_prefixo_excluido"])
        w.writerows(excecoes)

    # Tabela completa de cClassTrib: só IBS e CBS (sem o Imposto Seletivo, Livro II da LC 214), vigentes hoje e
    # aceitos em NF-e ou NFC-e. Serve para sugerir o código quando a tabela por NCM não tem (ex.: absorventes).
    codigos = con.execute(f"""
        SELECT ct.CLTR_CD, s.SITR_CD, s.SITR_DESCRICAO, ct.CLTR_DESCRICAO,
          (SELECT p.PERE_VALOR FROM PERCENTUAL_REDUCAO p WHERE p.PERE_CLTR_ID = ct.CLTR_ID AND p.PERE_TBTO_ID = {CBS}
             AND {vigente.format(c='p.PERE')}),
          ct.CLTR_TIPO_ALIQUOTA, f.FDLG_TEXTO_CURTO, ct.CLTR_ANEXO, ct.CLTR_NOMENCLATURA,
          (SELECT group_concat(d.TPDF_SIGLA, ' ') FROM TIPO_DFE_CLASSIFICACAO x JOIN TIPO_DFE d ON d.TPDF_ID = x.TDCL_TPDF_ID
             WHERE x.TDCL_CLTR_ID = ct.CLTR_ID AND d.TPDF_SIGLA IN ('NF-e', 'NFC-e') AND {vigente.format(c='x.TDCL')})
        FROM CLASSIFICACAO_TRIBUTARIA ct
        JOIN SITUACAO_TRIBUTARIA s ON s.SITR_ID = ct.CLTR_SITR_ID
        JOIN FUNDAMENTACAO_CLASSIFICACAO fc ON fc.FDCL_CLTR_ID = ct.CLTR_ID AND {vigente.format(c='fc.FDCL')}
        JOIN FUNDAMENTACAO_LEGAL f ON f.FDLG_ID = fc.FDCL_FDLG_ID
        WHERE {vigente.format(c='ct.CLTR')} AND f.FDLG_TEXTO NOT LIKE 'LIVRO II%'
        ORDER BY ct.CLTR_CD""", {"hoje": hoje}).fetchall()
    codigos = [c for c in codigos if c[9]]
    with open(DESTINO / "cclasstrib.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cclasstrib", "cst", "situacao", "descricao", "reducao_pct", "tipo_aliquota", "artigo", "anexo",
                    "nomenclatura", "documentos"])
        w.writerows([(c[0], c[1], c[2], c[3], "" if c[4] is None else c[4], c[5], (c[6] or "").strip(),
                      c[7] or "", c[8] or "", c[9]) for c in codigos])

    commit = subprocess.run(["git", "-C", str(clone), "log", "-1", "--format=%H %cI"],
                            capture_output=True, text=True).stdout.split()
    (DESTINO / "origem.json").write_text(json.dumps({
        "repositorio": "https://github.com/ReceitaFederal/calculadora-rtc-regime-regular",
        "commit": commit[0] if commit else None,
        "data_commit": commit[1] if len(commit) > 1 else None,
        "migracoes_aplicadas": n_migracoes,
        "vigencia_em": hoje,
        "linhas_ncm": len(linhas),
        "linhas_excecao": len(excecoes),
        "linhas_cclasstrib": len(codigos),
        "licenca": "MIT",
        "aviso": "Código e dados sem efeito normativo (Portaria Cotec nº 342/2026). Conferir a LC 214/2025.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(linhas)} linhas, {len(excecoes)} exceções, {len(codigos)} cClassTrib → {DESTINO}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        raise SystemExit(__doc__)
    main(sys.argv[1])
