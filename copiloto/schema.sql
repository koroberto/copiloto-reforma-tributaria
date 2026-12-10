-- Banco do Copiloto da Reforma Tributária (SQLite). Modelo de dados v2, 30/11/2026.
-- O diagrama docs/modelo-de-dados.svg é gerado a partir deste arquivo (scripts/diagrama_banco.py).
--
-- Privacidade (decisão da Aula 2, mantida): não guardamos CNPJ, CPF, nome nem endereço de cliente ou destinatário.
-- A empresa é identificada por um apelido que o escritório escolhe. Da nota fica só o que o cálculo usa.
--
-- Datas em UTC (datetime('now') do SQLite): na tela, converter para o horário de Brasília (UTC−3).
--
-- Em uso desde 30/11: empresa, cadastro, produto, enquadramento, cenario_aliquota.
-- Desde 10/12: escritorio, usuario, sessao e token_api (login e papéis); envio_nota, nota_fiscal e item_nota
-- (histórico da conferência mensal das notas emitidas, REQ-109 a REQ-113).
-- Previstas (roadmap): simulacao, resultado_produto (relatório de margem).

PRAGMA foreign_keys = ON;

-- Escritório de contabilidade que usa o Copiloto (REQ-85, REQ-89). Tudo abaixo pertence a um escritório.
CREATE TABLE IF NOT EXISTS escritorio (
    id          INTEGER PRIMARY KEY,
    nome        TEXT NOT NULL UNIQUE,
    criado_em   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Cliente do escritório de contabilidade. O apelido é único dentro do escritório (REQ-89).
CREATE TABLE IF NOT EXISTS empresa (
    id            INTEGER PRIMARY KEY,
    escritorio_id INTEGER NOT NULL REFERENCES escritorio(id),
    apelido       TEXT NOT NULL,                 -- ex.: "Distribuidora fictícia"; nunca o CNPJ
    regime        TEXT NOT NULL DEFAULT 'LUCRO_PRESUMIDO' CHECK (regime IN ('LUCRO_PRESUMIDO', 'LUCRO_REAL', 'SIMPLES')),
    uf            TEXT,
    criada_em     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (escritorio_id, apelido)
);

-- Quem entra no Copiloto (REQ-85 a REQ-93). ADMIN e CONTADOR são do escritório; CLIENTE é o empresário de uma
-- empresa do escritório e só vê a própria empresa. Senha só como hash scrypt com sal (copiloto/acesso.py).
CREATE TABLE IF NOT EXISTS usuario (
    id            INTEGER PRIMARY KEY,
    escritorio_id INTEGER NOT NULL REFERENCES escritorio(id),
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    nome          TEXT NOT NULL,
    papel         TEXT NOT NULL CHECK (papel IN ('ADMIN', 'CONTADOR', 'CLIENTE')),
    empresa_id    INTEGER REFERENCES empresa(id),
    senha_hash    TEXT NOT NULL,
    trocar_senha  INTEGER NOT NULL DEFAULT 1,   -- senha provisória: troca obrigatória no primeiro acesso (REQ-91)
    ativo         INTEGER NOT NULL DEFAULT 1,
    criado_em     TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK ((papel = 'CLIENTE') = (empresa_id IS NOT NULL))
);

-- Sessão do navegador (REQ-86): só o hash do token fica no banco.
CREATE TABLE IF NOT EXISTS sessao (
    token_hash  TEXT PRIMARY KEY,
    usuario_id  INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    criada_em   TEXT NOT NULL DEFAULT (datetime('now')),
    expira_em   TEXT NOT NULL
);

-- Token pessoal para o conector MCP e outros clientes da API (REQ-93): só o hash e o prefixo ficam no banco.
CREATE TABLE IF NOT EXISTS token_api (
    id            INTEGER PRIMARY KEY,
    usuario_id    INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    nome          TEXT NOT NULL,
    prefixo       TEXT NOT NULL,
    token_hash    TEXT NOT NULL UNIQUE,
    criado_em     TEXT NOT NULL DEFAULT (datetime('now')),
    ultimo_uso_em TEXT,
    revogado_em   TEXT
);

-- Cada envio do cadastro (planilha, SPED ou XMLs) e o modo da IA usado.
CREATE TABLE IF NOT EXISTS cadastro (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresa(id),
    chave         TEXT NOT NULL UNIQUE,         -- identificador usado na API (uuid)
    origem        TEXT NOT NULL CHECK (origem IN ('PLANILHA', 'SPED', 'XML', 'EXEMPLO', 'OMIE')),
    nome_arquivo  TEXT,
    ia            TEXT NOT NULL CHECK (ia IN ('gemini', 'gravada', 'jev')),
    avisos        TEXT NOT NULL DEFAULT '[]',   -- JSON: avisos da leitura e da IA
    automaticos_conferidos_em TEXT,             -- quando o contador confirmou os aprovados pela regra (REQ-40)
    criado_em     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Produto do cliente. O código é o do ERP do cliente.
CREATE TABLE IF NOT EXISTS produto (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresa(id),
    codigo      TEXT NOT NULL,
    descricao   TEXT NOT NULL,
    ncm         TEXT,                           -- 8 dígitos depois da verificação
    gtin        TEXT,                           -- código de barras (liga compra e venda)
    unidade     TEXT,
    UNIQUE (empresa_id, codigo)
);

-- Sugestão da IA, conferência com a tabela oficial e decisão final de cada produto em cada envio.
CREATE TABLE IF NOT EXISTS enquadramento (
    id                  INTEGER PRIMARY KEY,
    cadastro_id         INTEGER NOT NULL REFERENCES cadastro(id),
    produto_id          INTEGER NOT NULL REFERENCES produto(id),
    ordem               INTEGER NOT NULL,       -- nº do item no envio
    codigo_informado    TEXT NOT NULL DEFAULT '',   -- como veio no envio (o produto guarda a versão mais recente)
    descricao_informada TEXT NOT NULL DEFAULT '',
    ncm_informado       TEXT NOT NULL DEFAULT '',
    erros_entrada       TEXT NOT NULL DEFAULT '[]',
    sugestao_ia         TEXT,                   -- ALIQUOTA_ZERO, REDUCAO_60, PADRAO, REGIME_ESPECIFICO, REVISAO_HUMANA
    confianca_ia        TEXT,
    justificativa_ia    TEXT,
    alertas_ia          TEXT NOT NULL DEFAULT '[]',
    origem_ia           TEXT,                   -- JEV, INTEGRADA (Gemini), MANUAL ou SIMULADA
    tabela_situacao     TEXT,                   -- CONFERE, DIVERGE, ATENCAO, INFORMATIVO, NAO_CONFERIDO
    tabela_mensagem     TEXT,
    status              TEXT NOT NULL CHECK (status IN ('AUTOMATICO', 'REVISAR')),
    motivo              TEXT,
    decisao             TEXT,                   -- vazia enquanto o item está na fila
    cclasstrib          TEXT,
    decidido_por        TEXT,                   -- automático ou contador
    observacao          TEXT,
    decidido_em         TEXT,
    sugestao_ia_original TEXT,                  -- categoria da IA antes da conferência com a tabela (REQ-56)
    duvida              INTEGER NOT NULL DEFAULT 0,  -- 1 = deixado para o contador (REQ-58)
    receita             TEXT,                   -- receita anual do produto, se o cadastro trouxe (REQ-65)
    UNIQUE (cadastro_id, ordem)
);

-- Envio da análise ao ERP do cliente: simulado nesta versão (REQ-69).
CREATE TABLE IF NOT EXISTS envio_erp (
    id           INTEGER PRIMARY KEY,
    cadastro_id  INTEGER NOT NULL REFERENCES cadastro(id),
    erp          TEXT NOT NULL,
    protocolo    TEXT NOT NULL,
    enviado_em   TEXT NOT NULL DEFAULT (datetime('now')),
    atualizados  INTEGER NOT NULL,
    sem_mudanca  INTEGER NOT NULL,
    erros        INTEGER NOT NULL,
    resultados   TEXT NOT NULL DEFAULT '[]'
);

-- O cadastro do ERP simulado: o cClassTrib que o ERP "tem" para cada produto do cliente.
CREATE TABLE IF NOT EXISTS erp_simulado_produto (
    empresa_id  INTEGER NOT NULL REFERENCES empresa(id),
    erp         TEXT NOT NULL,
    codigo      TEXT NOT NULL,
    cclasstrib  TEXT NOT NULL,
    PRIMARY KEY (empresa_id, erp, codigo)
);

-- Integração com o ERP de um cliente (REQ-70 a REQ-75). As chaves ficam cifradas (copiloto/integracoes.py), com a
-- chave da cifra fora do banco; a tela só vê os 4 últimos dígitos da App Key.
CREATE TABLE IF NOT EXISTS integracao (
    id           INTEGER PRIMARY KEY,
    escritorio_id INTEGER REFERENCES escritorio(id),   -- REQ-89 (banco antigo: preenchido na migração)
    nome         TEXT NOT NULL,                -- ex.: "Omie da Distribuidora Silva"
    sistema      TEXT NOT NULL CHECK (sistema IN ('OMIE')),
    credencial   TEXT NOT NULL,                -- App Key e App Secret cifrados (Fernet)
    final_chave  TEXT NOT NULL,                -- 4 últimos dígitos da App Key, para reconhecer na tela
    produtos     INTEGER,                      -- produtos no ERP no último teste
    testada_em   TEXT,
    criada_em    TEXT NOT NULL DEFAULT (datetime('now')),
    demonstracao INTEGER NOT NULL DEFAULT 0     -- 1 = Omie de demonstração, dados fictícios (REQ-76)
);

-- Qual integração cada cliente usa: uma por cliente; a mesma integração pode servir a mais de um.
CREATE TABLE IF NOT EXISTS cliente_integracao (
    empresa_id     INTEGER PRIMARY KEY REFERENCES empresa(id),
    integracao_id  INTEGER NOT NULL REFERENCES integracao(id) ON DELETE CASCADE
);

-- Cenários de alíquota aprovados (docs/cenarios-aliquotas.md), carregados de dados/cenarios-aliquotas.json.
CREATE TABLE IF NOT EXISTS cenario_aliquota (
    id          TEXT PRIMARY KEY,               -- ex.: 2027-base
    ano         INTEGER NOT NULL,
    nome        TEXT NOT NULL,
    cbs         TEXT NOT NULL,                  -- % em texto (Decimal sem perda)
    ibs         TEXT NOT NULL,
    indicativo  INTEGER NOT NULL CHECK (indicativo IN (0, 1)),
    fonte       TEXT NOT NULL
);

-- Envio dos XMLs do mês de um cliente para a conferência mensal (REQ-109). Os arquivos que não deu para ler
-- ficam aqui, com o motivo; as notas lidas vão para nota_fiscal.
CREATE TABLE IF NOT EXISTS envio_nota (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresa(id),
    enviado_em  TEXT NOT NULL DEFAULT (datetime('now')),
    arquivos    INTEGER NOT NULL,               -- quantos arquivos vieram no envio
    nao_lidos   TEXT NOT NULL DEFAULT '[]'      -- JSON: arquivo e motivo de cada XML não lido (REQ-107)
);

-- Nota fiscal emitida pela empresa (sem CNPJ, nome ou endereço de terceiros). A chave de acesso é única dentro da
-- empresa: a mesma nota enviada de novo substitui a anterior, com os itens (REQ-110).
CREATE TABLE IF NOT EXISTS nota_fiscal (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresa(id),
    envio_id      INTEGER REFERENCES envio_nota(id),   -- vazio só em nota de banco anterior a 10/12
    chave         TEXT NOT NULL,                -- chave de acesso de 44 dígitos
    direcao       TEXT NOT NULL CHECK (direcao IN ('ENTRADA', 'SAIDA')),
    modelo        TEXT,                         -- 55 = NF-e, 65 = NFC-e
    numero        TEXT,                         -- nNF
    competencia   TEXT,                         -- AAAA-MM da emissão, ou "sem data"
    data_emissao  TEXT,
    uf_origem     TEXT,
    uf_destino    TEXT,
    UNIQUE (empresa_id, chave)
);

-- Item da nota, com a conferência como ficou no envio (REQ-109, REQ-113): o cClassTrib emitido, o aprovado na
-- análise liberada mais recente e a situação. Mudar a decisão depois não muda o que está gravado aqui.
CREATE TABLE IF NOT EXISTS item_nota (
    id                  INTEGER PRIMARY KEY,
    nota_id             INTEGER NOT NULL REFERENCES nota_fiscal(id) ON DELETE CASCADE,
    produto_id          INTEGER REFERENCES produto(id),   -- o produto aprovado que casou; vazio = produto novo
    numero              INTEGER NOT NULL,
    codigo              TEXT,
    descricao           TEXT,
    ncm                 TEXT,
    cfop                TEXT,
    gtin                TEXT,
    unidade             TEXT,
    quantidade          TEXT,
    valor               TEXT,
    icms                TEXT,
    ipi                 TEXT,
    pis                 TEXT,
    cofins              TEXT,
    cst_emitido         TEXT,
    cclasstrib_emitido  TEXT,
    cclasstrib_aprovado TEXT,                   -- vazio = produto sem enquadramento aprovado (produto novo)
    enquadramento_aprovado TEXT,
    codigo_aprovado     TEXT,                   -- código do produto aprovado que casou com o item
    casou_por           TEXT,                   -- codigo, ncm_descricao ou vazio (REQ-102)
    -- situação do REQ-103 a REQ-105 (uma de conferencia_mensal.SITUACOES)
    situacao            TEXT CHECK (situacao IN ('OK', 'CCLASSTRIB_DIVERGENTE', 'CCLASSTRIB_AUSENTE', 'CODIGO_INEXISTENTE', 'PRODUTO_SEM_ENQUADRAMENTO')),
    UNIQUE (nota_id, numero)
);

-- Previstas -------------------------------------------------------------------------------------------------

-- Rodada do relatório de margem num cenário.
CREATE TABLE IF NOT EXISTS simulacao (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresa(id),
    cenario_id  TEXT NOT NULL REFERENCES cenario_aliquota(id),
    criada_em   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Resultado por produto: hoje × cenário, e o preço para manter a margem.
CREATE TABLE IF NOT EXISTS resultado_produto (
    id                INTEGER PRIMARY KEY,
    simulacao_id      INTEGER NOT NULL REFERENCES simulacao(id),
    produto_id        INTEGER NOT NULL REFERENCES produto(id),
    preco_medio       TEXT,
    custo_medio       TEXT,
    carga_atual_pct   TEXT,
    carga_nova_pct    TEXT,
    margem_atual_pct  TEXT,
    margem_nova_pct   TEXT,
    preco_sugerido    TEXT,
    motivo            TEXT,
    UNIQUE (simulacao_id, produto_id)
);
