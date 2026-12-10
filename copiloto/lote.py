"""Processamento de um cadastro inteiro (lote): o uso do dia a dia do contador.

Fluxo: planilha do cadastro ou XMLs de NF-e → verificação de cada item → IA num prompt só (ou uma
chamada por bloco) → conferência com a tabela oficial → aprovação automática quando a tabela e a IA
concordam → fila de revisão do contador só com o resto → planilha com o cClassTrib de cada produto.

Regra da aprovação automática: categoria da IA confirmada pela tabela oficial (CONFERE), confiança
alta, resposta sem alertas e um único cClassTrib possível. Todo o resto vai para a fila.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

from copiloto.enquadramento import (CASOS_DE_TESTE, NOMES, REGRAS_V3, Entrada, IAIndisponivel, Sugestao, chamar_gemini,
                                    classificar_simulado, conferir_resposta, formatar_ncm,
                                    verificar_entrada)
from copiloto import jev
from copiloto.nfe import ler_nfe
from copiloto.tabela_oficial import (CCLASSTRIB_PADRAO, DEPENDE_DA_OPERACAO, Conferencia, Tratamento,
                                     candidatos, codigo_oficial, conferir, fora_da_tabela)

AUTOMATICO, REVISAR = "AUTOMATICO", "REVISAR"
DECISOES = ("ALIQUOTA_ZERO", "REDUCAO_60", "PADRAO", "REGIME_ESPECIFICO")  # o contador não "decide revisão"
TAMANHO_BLOCO = 40  # itens por chamada no modo integrado
JEV_PARALELO = 8    # chamadas simultâneas ao Jev (uma por item; o limite da conta é de ~40 por segundo)

EXEMPLOS = Path(__file__).resolve().parent.parent / "exemplos"
CADASTRO_EXEMPLO = EXEMPLOS / "cadastro-distribuidora-ficticia.csv"
RESPOSTA_EXEMPLO = EXEMPLOS / "resposta-gemini-cadastro-exemplo.txt"
SPED_EXEMPLO = EXEMPLOS / "efd-distribuidora-ficticia.txt"

FORMATO_LOTE = """
Você vai receber uma lista numerada de produtos. Responda com uma linha por produto, na mesma ordem, sem nenhum texto antes ou depois, sem tabela e sem markdown, neste formato:
número | enquadramento | confianca | justificativa
- enquadramento: uma das opções acima
- confianca: alta, media ou baixa; em REVISAO_HUMANA use sempre baixa
- justificativa: uma frase curta baseada na descrição e no NCM
Produtos:
{produtos}"""


@dataclass
class ItemLote:
    id: int
    codigo: str
    descricao: str
    ncm_informado: str
    entrada: Entrada | None = None
    erros: list[str] = field(default_factory=list)
    observacao: str = ""
    sugestao: Sugestao | None = None
    conferencia: Conferencia | None = None
    status: str = REVISAR
    motivo: str = ""
    # decisão final (automática ou do contador); vazia enquanto o item está na fila
    decisao: str = ""
    cclasstrib: str = ""
    decidido_por: str = ""
    # categoria que a IA sugeriu antes da conferência com a tabela (REQ-56)
    sugestao_ia: str = ""
    # "Não sei, deixar para o contador": o item segue pendente, com a pergunta na observação (REQ-58)
    duvida: bool = False
    # receita anual do produto, quando o cadastro traz (REQ-65); base do relatório de economia
    receita: Decimal | None = None

    @property
    def ncm(self) -> str:
        return self.entrada.ncm if self.entrada else ""

    @property
    def candidatos(self) -> list[Tratamento]:
        return self.conferencia.candidatos if self.conferencia else candidatos(self.ncm)


# ---------------------------------------------------------------- 1. leitura do cadastro

# Coluna opcional de receita (REQ-65): só entra no dicionário da linha quando a planilha a tem.
# "Vendas" sozinho fica de fora: muitos ERPs usam esse nome para a quantidade vendida, não para o valor.
COLUNAS_RECEITA = ("receita", "receita anual", "faturamento", "faturamento anual", "valor vendido", "valor das vendas",
                   "vendas r$", "receita 12 meses", "receita12m", "receita ultimos 12 meses")


def ler_valor(texto: str) -> Decimal | None:
    """'R$ 1.234,56' → Decimal('1234.56'); '420.000' → 420000 (milhar sem centavos). Vazio ou inválido → None."""
    t = re.sub(r"[R$\s]", "", texto or "")
    if not t:
        return None
    if "," in t and "." in t and t.rindex(".") > t.rindex(","):      # formato americano: 1,234.56
        t = t.replace(",", "")
    elif "," in t:                                                     # formato brasileiro: 1.234,56
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):                       # milhar brasileiro sem centavos: 420.000
        t = t.replace(".", "")
    try:
        valor = Decimal(t)
    except InvalidOperation:
        return None
    return valor if valor >= 0 else None

COLUNAS = {
    "codigo": ("codigo", "cod", "sku", "cprod", "codigo do produto", "cod produto", "referencia", "ref"),
    "descricao": ("descricao", "produto", "nome", "descricao do produto", "nome do produto", "xprod"),
    "ncm": ("ncm", "codigo ncm", "ncm/sh", "classificacao fiscal"),
}


def _chave(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9/ ]", " ", texto).split())


def _decodificar(conteudo: bytes) -> str:
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return conteudo.decode("cp1252")  # exportação comum de ERP no Windows


def _linhas_xlsx(conteudo: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    planilha = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True).worksheets[0]
    linhas = []
    for linha in planilha.iter_rows(values_only=True):
        linhas.append(["" if v is None else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
                       for v in linha])
    return linhas


def ler_planilha(conteudo: bytes, nome: str) -> list[dict]:
    """Lê o cadastro exportado do ERP (CSV ou XLSX). Acha as colunas pelo nome, em qualquer ordem."""
    if nome.lower().endswith((".xlsx", ".xlsm")):
        linhas = _linhas_xlsx(conteudo)
    else:
        texto = _decodificar(conteudo)
        # O separador é o que mais aparece no começo do arquivo. (O csv.Sniffer erra quando alguma linha
        # vem com menos colunas, o que é comum em exportação de ERP.)
        inicio = "\n".join(texto.splitlines()[:10])
        separador = max(";,\t", key=inicio.count)
        linhas = list(csv.reader(io.StringIO(texto), delimiter=separador))

    for pos, cabecalho in enumerate(linhas[:10]):
        nomes = [_chave(c) for c in cabecalho]
        indice = {campo: next((i for i, n in enumerate(nomes) if n in apelidos), None)
                  for campo, apelidos in COLUNAS.items()}
        if indice["descricao"] is not None:
            col_receita = next((i for i, n in enumerate(nomes) if n in COLUNAS_RECEITA), None)
            break
    else:
        raise ValueError("Não achei a coluna de descrição do produto. Use um cabeçalho como "
                         "\"codigo;descricao;ncm\".")

    def valor(linha, campo):
        i = indice[campo]
        return linha[i].strip() if i is not None and i < len(linha) and linha[i] else ""

    itens = []
    for linha in linhas[pos + 1:]:
        item = {campo: valor(linha, campo) for campo in COLUNAS}
        if any(item.values()):
            if col_receita is not None:
                item["receita"] = linha[col_receita].strip() if col_receita < len(linha) else ""
            itens.append(item)
    return itens


def ler_xmls(arquivos: list[tuple[str, bytes]]) -> tuple[list[dict], list[str]]:
    """Itens das NF-e, sem repetir o mesmo produto. XML ruim não para o lote: vira uma falha listada."""
    itens, vistos, falhas = [], set(), []
    for nome, conteudo in arquivos:
        try:
            nota = ler_nfe(io.BytesIO(conteudo))
        except Exception as erro:  # noqa: BLE001 - qualquer XML ruim vira mensagem
            falhas.append(f"{nome}: {erro}")
            continue
        for it in nota.itens:
            chave = (it.codigo or it.descricao.lower(), it.ncm)
            if chave not in vistos:
                vistos.add(chave)
                itens.append({"codigo": it.codigo, "descricao": it.descricao, "ncm": it.ncm})
    return itens, falhas


# Tipos de item do registro 0200 (Guia Prático da EFD) que a empresa não vende: ficam fora do enquadramento.
TIPOS_FORA = {"01": "matéria-prima", "02": "embalagem", "03": "produto em processo", "06": "produto intermediário",
              "07": "uso e consumo", "08": "ativo imobilizado", "09": "serviço", "10": "outros insumos"}


def eh_sped(conteudo: bytes) -> bool:
    """Arquivo da EFD (SPED Fiscal ou Contribuições): começa pelo registro 0000, seja qual for a extensão."""
    return conteudo.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"|0000|")


def ler_sped(conteudo: bytes) -> tuple[list[dict], list[str]]:
    """Cadastro de itens do SPED (registro 0200): |0200|COD_ITEM|DESCR_ITEM|COD_BARRA|COD_ANT_ITEM|UNID_INV|
    TIPO_ITEM|COD_NCM|... Devolve as linhas no mesmo formato da planilha e os avisos do que ficou de fora."""
    linhas, vistos, fora = [], set(), {}
    for registro in _decodificar(conteudo).splitlines():
        campos = registro.strip().split("|")
        if len(campos) < 3 or campos[1] != "0200":
            continue
        campos += [""] * (9 - len(campos))
        codigo, descricao, tipo, ncm = campos[2].strip(), campos[3].strip(), campos[7].strip(), campos[8].strip()
        if codigo in vistos:
            continue
        vistos.add(codigo)
        if tipo in TIPOS_FORA:
            fora[tipo] = fora.get(tipo, 0) + 1
            continue
        linhas.append({"codigo": codigo, "descricao": descricao, "ncm": ncm})
    if not vistos:
        raise ValueError("O arquivo SPED não tem o cadastro de itens (registro 0200). Gere a EFD com o bloco 0 completo.")
    avisos = []
    if fora:
        total = sum(fora.values())
        partes = ", ".join(f"{n} de {TIPOS_FORA[t]}" for t, n in sorted(fora.items()))
        avisos.append(f"{total} {'item ficou' if total == 1 else 'itens ficaram'} fora do enquadramento porque a "
                      f"empresa não os vende ({partes}).")
    return linhas, avisos


def preparar(linhas: list[dict]) -> list[ItemLote]:
    """Verifica cada item antes da IA (a mesma verificação do fluxo de um produto)."""
    itens = []
    for n, linha in enumerate(linhas, start=1):
        ncm, obs = linha.get("ncm", ""), ""
        digitos = re.sub(r"[.\-\s]", "", ncm)
        if re.fullmatch(r"\d{7}", digitos):
            ncm, obs = "0" + digitos, "NCM com 7 dígitos: completado com zero à esquerda (o Excel costuma tirar)."
        v = verificar_entrada(linha.get("descricao", ""), ncm)
        itens.append(ItemLote(n, linha.get("codigo", ""), linha.get("descricao", ""), linha.get("ncm", ""),
                              v.entrada, v.erros, obs, receita=ler_valor(linha.get("receita", ""))))
    return itens


# ---------------------------------------------------------------- 2. IA em lote

def montar_prompt_lote(itens: list[ItemLote]) -> str:
    produtos = "\n".join(f'{i.id}. "{i.entrada.descricao}" | NCM: {formatar_ncm(i.entrada.ncm)}'
                         for i in itens if i.entrada)
    return REGRAS_V3 + FORMATO_LOTE.format(produtos=produtos)


_LINHA = re.compile(r"^\s*\|?\s*\**\s*(\d+)\s*[.)]?\s*\**\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(.+?)\s*\|?\s*$")


def ler_resposta_lote(texto: str, ids: set[int], origem: str) -> tuple[dict[int, Sugestao], list[str]]:
    """Uma linha por produto. Cada linha passa pela mesma conferência do fluxo de um produto."""
    achados: dict[int, Sugestao] = {}
    avisos = []
    for linha in (texto or "").splitlines():
        m = _LINHA.match(linha)
        if not m:
            continue
        n = int(m[1])
        if n not in ids or n in achados:
            avisos.append(f"Linha ignorada (item {n} {'repetido' if n in achados else 'fora da lista'}).")
            continue
        s = conferir_resposta(f"enquadramento: {m[2]}\nconfianca: {m[3]}\njustificativa: {m[4]}", origem)
        s.resposta_bruta = linha.strip()
        achados[n] = s
    faltando = sorted(ids - achados.keys())
    if faltando:
        lista = ", ".join(map(str, faltando[:15])) + (f" e mais {len(faltando) - 15}" if len(faltando) > 15 else "")
        avisos.append(f"A IA não respondeu {len(faltando)} item(ns) ({lista}). Eles foram para a fila.")
    return achados, avisos


def _gravadas_do_exemplo() -> dict[tuple[str, str], Sugestao]:
    """Resposta real do Gemini ao cadastro de exemplo, gravada para a demonstração (modo simulado)."""
    if not (CADASTRO_EXEMPLO.exists() and RESPOSTA_EXEMPLO.exists()):
        return {}
    itens = preparar(ler_planilha(CADASTRO_EXEMPLO.read_bytes(), CADASTRO_EXEMPLO.name))
    sugs, _ = ler_resposta_lote(RESPOSTA_EXEMPLO.read_text(encoding="utf-8"),
                                {i.id for i in itens if i.entrada}, "SIMULADA")
    return {(i.entrada.descricao.lower(), i.ncm): sugs[i.id] for i in itens if i.id in sugs}


def _chave_demo(descricao: str, ncm: str) -> tuple[str, str]:
    """Chave tolerante: sem acento, sem caixa, sem pontuação e sem espaços (\"500 g\" = \"500G\")."""
    sem_acento = unicodedata.normalize("NFKD", descricao or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower()), re.sub(r"\D", "", ncm or "")


def produtos_simulados() -> list[tuple[str, str]]:
    """Produtos com resposta gravada do Gemini: os casos T1 a T6 e o cadastro de exemplo."""
    produtos = [(desc, ncm) for _, _, desc, ncm, _ in CASOS_DE_TESTE]
    if CADASTRO_EXEMPLO.exists():
        for i in preparar(ler_planilha(CADASTRO_EXEMPLO.read_bytes(), CADASTRO_EXEMPLO.name)):
            produtos.append((i.descricao, formatar_ncm(i.ncm) if i.ncm else ""))
    return produtos


def sugestao_simulada(entrada) -> Sugestao:
    """Modo Simulada para um produto: resposta gravada dos casos de teste ou do cadastro de exemplo."""
    try:
        return conferir_resposta(classificar_simulado(entrada), "SIMULADA")
    except IAIndisponivel:
        pass
    alvo = _chave_demo(entrada.descricao, entrada.ncm)
    for _, _, desc, ncm, _ in CASOS_DE_TESTE:
        if _chave_demo(desc, ncm) == alvo:
            return conferir_resposta(classificar_simulado(Entrada(desc.lower(), re.sub(r"\D", "", ncm))), "SIMULADA")
    for (desc, ncm), sug in _gravadas_do_exemplo().items():
        if _chave_demo(desc, ncm) == alvo:
            return replace(sug)
    raise IAIndisponivel("Modo de demonstração: só há resposta gravada do Gemini para os 6 casos de teste e os "
                         "34 produtos do cadastro de exemplo. Escolha um deles em \"Carregar um caso de teste\" "
                         "ou troque para o modo Manual na barra lateral")


def classificar_lote(itens: list[ItemLote], modo: str, resposta_manual: str | None = None,
                     chamar=chamar_gemini, classificar_jev=None) -> list[str]:
    """Preenche a sugestão de cada item e decide o que é automático e o que vai para a fila."""
    validos = [i for i in itens if i.entrada]
    avisos: list[str] = []
    if modo == "SIMULADA":
        for i in validos:
            try:
                i.sugestao = sugestao_simulada(i.entrada)
            except IAIndisponivel:
                i.sugestao = None
        sem = sum(1 for i in validos if i.sugestao is None)
        if sem:
            avisos.append(f"{sem} item(ns) sem resposta simulada (só há gravação para o cadastro de exemplo e "
                          "os casos T1 a T6). Eles foram para a fila; use o modo manual ou o integrado.")
    elif modo == "MANUAL":
        sugs, avisos = ler_resposta_lote(resposta_manual or "", {i.id for i in validos}, "MANUAL")
        for i in validos:
            i.sugestao = sugs.get(i.id)
    elif modo == "JEV":  # REQ-78 a REQ-82: Jev item a item; o que falhar vai em bloco para o Gemini de reserva
        um = classificar_jev or jev.classificar

        def tentar(item):
            try:
                return um(item.entrada)
            except IAIndisponivel as erro:
                return erro
            except Exception as erro:  # noqa: BLE001 - falha inesperada do Jev não pode derrubar o lote (REQ-82)
                return IAIndisponivel(f"erro inesperado do Jev ({type(erro).__name__}).")

        with ThreadPoolExecutor(max_workers=JEV_PARALELO) as ex:
            resultados = list(ex.map(tentar, validos))
        falhou = []
        for item, r in zip(validos, resultados):
            if isinstance(r, IAIndisponivel):
                falhou.append((item, str(r)))
            else:
                item.sugestao = r
        if falhou:
            motivos = sorted({m for _, m in falhou})
            avisos.append(f"Jev indisponível em {len(falhou)} item(ns) ({' '.join(motivos)}); "
                          "eles foram para a IA de reserva (Gemini).")
            avisos += _por_blocos([i for i, _ in falhou], chamar)
    else:  # INTEGRADA
        avisos += _por_blocos(validos, chamar)
    for i in itens:
        decidir(i)
    return avisos


def _por_blocos(itens: list[ItemLote], chamar) -> list[str]:
    """Gemini: um bloco por chamada; um bloco que falha não derruba o lote (REQ-10)."""
    avisos: list[str] = []
    for ini in range(0, len(itens), TAMANHO_BLOCO):
        bloco = itens[ini:ini + TAMANHO_BLOCO]
        try:
            texto = chamar(montar_prompt_lote(bloco))
        except IAIndisponivel as erro:
            avisos.append(f"IA indisponível nos itens {bloco[0].id} a {bloco[-1].id}: {erro}")
            continue
        sugs, av = ler_resposta_lote(texto, {i.id for i in bloco}, "INTEGRADA")
        avisos += av
        for i in bloco:
            i.sugestao = sugs.get(i.id)
    return avisos


# ---------------------------------------------------------------- 3. decisão automática ou fila

def escolher_cclasstrib(categoria: str, cands: list[Tratamento]) -> tuple[str, str]:
    """Código cClassTrib da categoria para o NCM. Devolve (código, motivo quando não dá para escolher)."""
    if categoria == "PADRAO":
        return CCLASSTRIB_PADRAO[0], ""
    if categoria not in ("ALIQUOTA_ZERO", "REDUCAO_60"):
        return "", ""
    mesmos = [t for t in cands if t.categoria == categoria]
    codigos = sorted({t.cclasstrib for t in mesmos if not t.depende_da_operacao})
    if len(codigos) == 1:
        return codigos[0], ""
    if len(codigos) > 1:
        return "", f"Mais de um cClassTrib possível ({', '.join(codigos)}): escolha o que se aplica."
    if mesmos:
        return "", "O tratamento só vale numa operação específica: " + "; ".join(
            sorted({DEPENDE_DA_OPERACAO[t.cclasstrib] for t in mesmos})) + "."
    return "", "A tabela oficial não tem cClassTrib para esta categoria neste NCM."


def decidir(item: ItemLote) -> None:
    item.status, item.motivo, item.decisao, item.cclasstrib, item.decidido_por = REVISAR, "", "", "", ""
    if item.erros:
        item.motivo = "Entrada com problema: " + " ".join(item.erros)
        return
    if item.sugestao is None:
        cands = candidatos(item.ncm)
        item.motivo = "Sem sugestão da IA." + (
            f" A tabela oficial prevê para o NCM: {', '.join(sorted({f'Anexo {t.anexo}' for t in cands}))}."
            if cands else "")
        return

    item.sugestao_ia = item.sugestao.enquadramento
    item.sugestao, item.conferencia = conferir(item.sugestao, item.ncm)
    s, c = item.sugestao, item.conferencia
    codigo, motivo_codigo = escolher_cclasstrib(s.enquadramento, c.candidatos)

    # REQ-55: quando a validação barrou a resposta, quem mandou para a fila foi a aplicação, não a IA
    recusa = next((a for a in s.alertas if a.startswith(("Categoria inesperada", "Resposta vazia"))), "")
    if recusa:
        item.motivo = ("Resposta da IA fora do formato combinado e recusada pela aplicação. " + recusa +
                       " Decida pelo produto e pela tabela oficial.")
    elif s.enquadramento == "REVISAO_HUMANA":
        item.motivo = (c.mensagem if c.situacao == "DIVERGE" else "A IA pediu revisão: " + s.justificativa)
        if c.situacao == "DIVERGE" and fora_da_tabela(item.ncm):
            item.motivo += " Atenção: " + fora_da_tabela(item.ncm) + "."
    elif s.enquadramento == "REGIME_ESPECIFICO":
        item.motivo = "Regime específico: a tabela usada não cobre; confira e informe o cClassTrib."
    elif c.situacao != "CONFERE":
        item.motivo = c.mensagem
    elif fora_da_tabela(item.ncm):
        item.motivo = "Confira o produto: " + fora_da_tabela(item.ncm) + "."
    elif s.confianca != "alta":
        item.motivo = f"A IA ficou com confiança {s.confianca}."
    elif s.alertas:
        item.motivo = " ".join(s.alertas)
    elif not codigo:
        item.motivo = motivo_codigo
    else:
        item.status, item.decisao, item.cclasstrib, item.decidido_por = AUTOMATICO, s.enquadramento, codigo, "automático"
        item.motivo = "Tabela oficial e IA de acordo."


def aplicar_decisao(item: ItemLote, decisao: str, cclasstrib: str = "", observacao: str | None = None) -> str | None:
    """Decisão do contador para um item. Devolve uma mensagem de erro, ou None se a decisão valeu."""
    if observacao is not None:
        item.observacao = observacao
    if decisao not in DECISOES:
        item.decisao = item.cclasstrib = item.decidido_por = ""
        return "Escolha o enquadramento."
    cclasstrib = (cclasstrib or "").strip() or escolher_cclasstrib(decisao, item.candidatos)[0]
    if decisao in ("ALIQUOTA_ZERO", "REDUCAO_60") and not re.fullmatch(r"\d{6}", cclasstrib):
        item.decisao = item.cclasstrib = item.decidido_por = ""
        return "Informe o cClassTrib (6 dígitos) para a redução."
    if decisao == "PADRAO" and cclasstrib != CCLASSTRIB_PADRAO[0]:
        item.decisao = item.cclasstrib = item.decidido_por = ""
        return f"Para {NOMES['PADRAO']} o cClassTrib é {CCLASSTRIB_PADRAO[0]}."
    erro = _conferir_codigo(item, decisao, cclasstrib)
    if erro:
        item.decisao = item.cclasstrib = item.decidido_por = ""
        return erro
    automatico = item.status == AUTOMATICO and decisao == item.sugestao.enquadramento and \
        cclasstrib == escolher_cclasstrib(decisao, item.candidatos)[0]
    item.decisao, item.cclasstrib = decisao, cclasstrib
    item.decidido_por = "automático" if automatico else "contador"
    item.duvida = False
    return None


def _conferir_codigo(item: ItemLote, decisao: str, cclasstrib: str) -> str | None:
    """O código digitado ou escolhido existe na tabela oficial e é da opção escolhida? E, quando a tabela não
    prevê o código para o NCM, o motivo foi escrito? (REQ-77)"""
    if not cclasstrib or decisao == "PADRAO":
        return None
    if cclasstrib in {t.cclasstrib for t in item.candidatos if t.categoria == decisao}:
        return None                       # a tabela por NCM prevê este código para esta opção
    oficial = codigo_oficial(cclasstrib)
    if oficial is None:
        return (f"O cClassTrib {cclasstrib} não existe na tabela oficial de IBS e CBS para NF-e. Confira o número ou "
                "escolha um da lista.")
    if oficial.categoria != decisao:
        return (f"O cClassTrib {cclasstrib} é de outra tributação ({oficial.descricao}), não de "
                f"{NOMES[decisao]}. Escolha um código da lista desta opção.")
    if decisao in ("ALIQUOTA_ZERO", "REDUCAO_60") and cclasstrib not in {t.cclasstrib for t in item.candidatos} \
            and not (item.observacao or "").strip():
        return (f"A tabela oficial não liga o cClassTrib {cclasstrib} ao NCM deste produto. Escreva em Observação por "
                "que ele vale (ex.: \"absorvente, art. 147\"): o motivo vai para a planilha.")
    return None


def marcar_duvida(item: ItemLote, pergunta: str | None = None) -> None:
    """"Não sei, deixar para o contador": o item volta (ou fica) pendente, com a pergunta na observação (REQ-58)."""
    item.duvida = True
    item.decisao = item.cclasstrib = item.decidido_por = ""
    if pergunta is not None:
        item.observacao = pergunta.strip()


def desmarcar_duvida(item: ItemLote) -> None:
    item.duvida = False


def aplicar_linhas(linhas: list[dict], por_id: dict[int, ItemLote]) -> list[str]:
    """Aplica as linhas da tabela de revisão (colunas nº, aceitar sugestão, decisão, cClassTrib, observação).

    "Aceitar sugestão" vale como decisão quando a decisão está em branco. Linha sem decisão deixa o item pendente.
    Devolve os erros por item.
    """
    erros = []
    for linha in linhas:
        item = por_id[linha["nº"]]
        decisao = linha.get("decisão") or ""
        obs = linha.get("observação") or ""
        aceitar = bool(linha.get("aceitar sugestão"))
        if not decisao and aceitar and item.sugestao:
            decisao = item.sugestao.enquadramento
        if not decisao:
            item.decisao = item.cclasstrib = item.decidido_por = ""
            item.observacao = obs
            if aceitar:
                erros.append(f"Item {item.id}: não há sugestão da IA para aceitar; escolha a decisão.")
            continue
        if decisao not in DECISOES:
            item.decisao = item.cclasstrib = item.decidido_por = ""
            item.observacao = obs
            erros.append(f"Item {item.id}: a sugestão da IA foi {decisao}; escolha a decisão.")
            continue
        erro = aplicar_decisao(item, decisao, linha.get("cClassTrib") or "", obs)
        if erro:
            erros.append(f"Item {item.id}: {erro}")
    return erros


# ---------------------------------------------------------------- 4. saída

def descricao_cclasstrib(item: ItemLote) -> tuple[str, str]:
    """(descrição do cClassTrib, anexo) para a planilha."""
    if item.cclasstrib == CCLASSTRIB_PADRAO[0]:
        return CCLASSTRIB_PADRAO[1], ""
    for t in item.candidatos:
        if t.cclasstrib == item.cclasstrib:
            return t.descricao, t.anexo
    oficial = codigo_oficial(item.cclasstrib)      # código fora da tabela por NCM (ex.: 200013, absorventes)
    return (f"{oficial.descricao} ({oficial.artigo})", "") if oficial else ("", "")


def resumo(itens: list[ItemLote]) -> dict[str, int]:
    return {
        "itens": len(itens),
        "automáticos": sum(1 for i in itens if i.decidido_por == "automático"),
        "revisados": sum(1 for i in itens if i.decidido_por == "contador"),
        "pendentes": sum(1 for i in itens if not i.decisao),
        "dúvidas": sum(1 for i in itens if i.duvida and not i.decisao),
    }


def pronto_para_exportar(itens: list[ItemLote], automaticos_conferidos: bool) -> tuple[bool, str]:
    """A planilha só sai sem fila e com os aprovados pela regra conferidos pelo contador (REQ-39)."""
    pendentes = sum(1 for i in itens if not i.decisao)
    duvidas = sum(1 for i in itens if i.duvida and not i.decisao)
    if pendentes and duvidas == pendentes:
        plural = pendentes > 1
        return False, (f"Falta{'m' if plural else ''} {pendentes} produto{'s' if plural else ''}, "
                       f"deixado{'s' if plural else ''} para o contador.")
    if pendentes:
        return False, f"Faltam {pendentes} produto(s) na fila de revisão." + (
            f" {duvidas} deixado(s) para o contador." if duvidas else "")
    pela_regra = sum(1 for i in itens if i.decidido_por == "automático")
    if pela_regra and not automaticos_conferidos:
        return False, (f"Faltam conferir os {pela_regra} aprovados pela regra (tabela oficial e IA de acordo): "
                       "confirme que você os conferiu.")
    return True, ""


def exportar_csv(itens: list[ItemLote]) -> bytes:
    """Planilha para o cliente cadastrar no ERP (ponto e vírgula e BOM: abre direto no Excel)."""
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";")
    w.writerow(["codigo", "descricao", "ncm", "enquadramento", "cclasstrib", "descricao_cclasstrib", "anexo",
                "decidido_por", "sugestao_ia", "confianca_ia", "tabela_oficial", "motivo_revisao", "observacao"])
    for i in itens:
        desc, anexo = descricao_cclasstrib(i)
        w.writerow([i.codigo, i.descricao, formatar_ncm(i.ncm) if i.ncm else i.ncm_informado, i.decisao,
                    i.cclasstrib, desc, anexo, i.decidido_por or "pendente",
                    i.sugestao.enquadramento if i.sugestao else "", i.sugestao.confianca if i.sugestao else "",
                    i.conferencia.situacao if i.conferencia else "", "" if i.status == AUTOMATICO else i.motivo,
                    i.observacao])
    return saida.getvalue().encode("utf-8-sig")


def sugestao_em_palavras(item: ItemLote) -> str:
    """O que a IA sugeriu, em palavras, dizendo quando a tabela oficial não confirmou (REQ-56, REQ-57)."""
    if not item.sugestao_ia:
        return "sem sugestão da IA"
    if item.sugestao_ia == "REVISAO_HUMANA":
        return "a IA não soube enquadrar"
    texto = NOMES.get(item.sugestao_ia, item.sugestao_ia.lower())
    if item.conferencia and item.conferencia.situacao == "DIVERGE":
        texto += " (a tabela oficial não confirma)"
    return texto


def exportar_duvidas_csv(itens: list[ItemLote]) -> bytes:
    """Lista dos produtos deixados para o contador, para mandar a ele (REQ-59)."""
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";")
    w.writerow(["codigo", "produto", "ncm", "sugestao_da_ia", "por_que_ficou_em_duvida", "pergunta"])
    for i in itens:
        if i.duvida and not i.decisao:
            w.writerow([i.codigo, i.descricao, formatar_ncm(i.ncm) if i.ncm else i.ncm_informado,
                        sugestao_em_palavras(i), i.motivo, i.observacao])
    return saida.getvalue().encode("utf-8-sig")
