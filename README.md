# Copiloto da Reforma Tributária para PMEs

Projeto Desafio do **Grupo 4** (Caio Roberto, Danilo Almeida e Guilherme Monteiro) em Sistemas Inteligentes II (Pós em IA do Senac, Prof. Marcelo R. Batalha).

Em uma frase: transformar os dados fiscais que a empresa já tem (XMLs de NF-e e cadastro de produtos) em uma decisão clara de preço para a transição da Reforma Tributária (CBS e IBS no lugar de PIS, Cofins, IPI, ICMS e ISS, de 2026 a 2033).

- Proposta completa: [docs/proposta.md](docs/proposta.md)
- Plano até a entrega (aulas 7 e 8): [docs/plano.md](docs/plano.md)
- Regras da transição (a conferir na lei): [docs/regras-transicao.md](docs/regras-transicao.md)

## Vídeo: o Copiloto do zero (9 min 30 s)

[![Assistir ao vídeo: Copiloto da Reforma Tributária, do zero](docs/video/capa-copiloto-do-zero.jpg)](https://drive.google.com/file/d/14LPaK0CDmAQhbQuacuCInwh1henphwxY/view)

Para quem nunca estudou contabilidade. O vídeo explica o que é a Reforma Tributária e o que o Copiloto faz. Depois mostra como operá-lo, do envio do cadastro do cliente até a planilha com o cClassTrib entregue ao cliente, e fecha com a recuperação de crédito. Os prints são do Copiloto publicado, e os dados do exemplo são fictícios. [Assistir no navegador (Google Drive)](https://drive.google.com/file/d/14LPaK0CDmAQhbQuacuCInwh1henphwxY/view) · [download do MP4 na release](https://github.com/koroberto/copiloto-reforma-tributaria/releases/download/video-do-zero/copiloto-do-zero.mp4) (68 MB).

## Divisão de responsabilidade entre código e IA

| Parte | Quem faz | Por quê |
|---|---|---|
| Ler os XMLs da NF-e | Código | Formato fixo (layout da SEFAZ) |
| Cálculo da carga antes e depois | **Código, com alíquotas parametrizadas** | O imposto não pode ser "inventado" pela IA |
| Enquadramento do produto (alíquota padrão, reduzida, isenta, regime específico) | IA, com nível de confiança | Lê descrição e NCM; o contador revisa |
| Achar inconsistências no cadastro (NCM errado, descrição vaga) | IA | Texto livre e dados sujos |
| Explicar o impacto em linguagem simples | IA | "Este produto perde 3,2 pontos de margem porque..." |
| Priorizar os alertas | Código (impacto × volume), IA explica | Ordem reproduzível |

Toda sugestão de enquadramento passa por **revisão humana do contador**.

A sugestão da IA é conferida com a **tabela oficial da Receita** (NCM por anexo da LC 214/2025), tirada da calculadora de código aberto que a Receita publicou no GitHub em novembro de 2026 (licença MIT, sem efeito normativo). Redução de alíquota sem respaldo na tabela vai para revisão; padrão com NCM que aparece em algum anexo gera alerta. Para atualizar a tabela: `python scripts/tabela_receita.py <clone-da-calculadora>`.

## Uso no dia a dia: o cadastro inteiro (lote)

A aba "Cadastro do cliente (lote)" é o fluxo principal. O contador envia o cadastro de produtos exportado do ERP (CSV ou Excel) ou os XMLs das notas. Para cada produto:

1. a entrada é verificada antes da IA;
2. a IA sugere o enquadramento, com todos os itens num prompt só;
3. a sugestão é conferida com a tabela oficial da Receita.

Quando a tabela e a IA concordam, com confiança alta e um único cClassTrib possível, o item é aprovado sozinho e marcado como "automático". O resto vai para uma fila de revisão, com o motivo escrito. A planilha com o cClassTrib de cada produto só é liberada quando a fila zera.

Para testar sem chave de API, use o modo Simulada com o cadastro de exemplo (`exemplos/cadastro-distribuidora-ficticia.csv`, 34 produtos). Ele usa a resposta real do Gemini gravada em `exemplos/resposta-gemini-cadastro-exemplo.txt`: 27 itens são aprovados automaticamente e 7 vão para a fila. Requisitos em EARS e a tabela requisito → teste: [docs/requisitos-ears.md](docs/requisitos-ears.md).

## Recorte do MVP

Um regime (Lucro Presumido ou Real, a decidir), um setor (ex.: distribuição) e um ano-alvo da simulação. Fluxo:

```
XMLs NF-e + cadastro de produtos
        │
        ▼
 leitura das notas (copiloto/nfe.py) ── NCM, CFOP, valores e tributos por item
        │
        ▼
 enquadramento pela IA ── sugestão + confiança → revisão do contador
        │
        ▼
 cálculo determinístico ── carga atual × carga CBS/IBS no ano-alvo
        │
        ▼
 relatório ── variação de margem por produto, preço sugerido, alertas priorizados
```

## Rodar

```bash
uv venv && uv pip install -r requirements.txt
uv run pytest                 # testes
uv run mutmut run && uv run mutmut results   # teste de mutação (força dos testes)
uv run streamlit run app.py   # MVP em http://localhost:8501
```

Integração automática com o Gemini (opcional): `export GEMINI_API_KEY=...` antes de abrir o app. Sem chave, use os modos Simulada ou Manual. Com chave criada depois de nov/2026, defina também `GEMINI_MODEL=gemini-flash-lite-latest`: o `gemini-2.5-flash` não é mais liberado para chaves novas.

### Recuperação de crédito: PIS/Cofins monofásico no Simples (`copiloto/credito.py`)

Para empresa do Simples que revende produtos com PIS/Cofins monofásico e não separou essa receita no PGDAS-D. A partir dos XMLs das notas de venda, o Copiloto acha a receita monofásica pelo NCM (tabela com a lei de cada linha em `dados/legislacao/`), calcula a parte de PIS e Cofins da alíquota efetiva (LC 123, Anexos I e II) e estima o valor a recuperar nos últimos 5 anos (CTN, art. 168). Produtos em que o NCM sozinho não basta aparecem como "a conferir". Exemplo fictício: `exemplos/credito-simples/` (gerado por `scripts/gerar_exemplo_credito.py`). É uma estimativa: quem confirma no PGDAS-D é o contador.

### Front web para o usuário final (`web/`)

Versão para o contador, sem os detalhes técnicos do Streamlit: enviar o cadastro → revisar só o que a tabela e a IA não confirmaram → baixar a planilha com o cClassTrib. Também tem a consulta de um produto. Usa a mesma lógica de `copiloto/`.

```bash
uv pip install -r web/requirements.txt
uv run uvicorn web.api:app --port 8000   # http://localhost:8000
```

Com `TYPESAFE_API_KEY`, a IA principal é o **Jev** (TypeSafe, versão fixa `jev-1.14.0`, trocável por `JEV_MODEL`): ele escolhe a categoria de cada produto com uma confiança calibrada, e a aprovação pela regra só acontece com confiança de 0,95 ou mais e a tabela oficial de acordo. Se o Jev falhar num produto, o Gemini responde esse produto (reserva). A comparação com o Gemini fica em `docs/avaliacao-jev.md` (`scripts/comparar_jev_gemini.py`). Sem nenhuma das chaves, fica em modo demonstração (só o cadastro de exemplo tem resposta da IA). Os modelos ficam em `GEMINI_MODELS` (padrão: `gemini-flash-lite-latest,gemini-3.5-flash`, o segundo entra quando o primeiro falha). Para publicar com Docker: `docker compose -f web/compose.yml up -d --build`, com a chave num `.env` na raiz (fora do git).

**Uso por quem não é contador (09/12/2026):** a revisão mostra um produto por vez, em linguagem simples, com três saídas: aceitar a sugestão, escolher outra opção (cada uma com exemplos) ou "Não sei, deixar para o contador", que gera uma lista para mandar ao contador. Os aprovados pela regra são conferidos em grupos. A página inicial lista os clientes com busca, filtros e páginas de 20, e mostra no topo o que está em aberto. Requisitos REQ-56 a REQ-64.

**Relatório para o cliente e envio ao ERP (09/12/2026):** com a análise pronta, a tela mostra quantos produtos ficaram em cada enquadramento e quanto imposto o enquadramento correto evita sobre as vendas (cenário base de 2027 e indicativo de 2033), e abre um relatório imprimível para o empresário (`copiloto/relatorio.py`, `web/relatorio_html.py`). A receita vem da coluna opcional do cadastro ou é informada por grupo. O envio direto ao ERP (Omie, Bling, Tiny) é **simulado** nesta versão (`copiloto/erp.py`): valida cada produto, devolve protocolo e resultado, e reenviar dá "sem mudança". Requisitos REQ-65 a REQ-69.

**Integrações por cliente (09/12/2026):** a aba Integrações guarda uma vez a App Key e o App Secret do Omie de cada cliente (`copiloto/integracoes.py`). As chaves são testadas no Omie antes de salvar, ficam cifradas (Fernet, biblioteca `cryptography`) e não voltam para a tela, que mostra só o final da App Key. Cada cliente é associado a uma integração. Na nova análise desse cliente, "Buscar no Omie e analisar" vira a opção principal, e o arquivo continua disponível. A chave da cifra fica fora do banco: na variável `COPILOTO_CHAVE_INTEGRACOES` (gerar com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) ou, sem ela, no arquivo `chave-integracoes.key` (permissão 600), criado na pasta do banco no primeiro uso. Se essa chave se perder, as integrações precisam ter as chaves informadas de novo. Requisitos REQ-70 a REQ-75.

**Omie de demonstração (10/12/2026):** para testar e apresentar sem o Omie de uma empresa real, a aba Integrações oferece "Omie de demonstração" (`copiloto/omie_demo.py`). Ele responde no formato da documentação do `ListarProdutos` com o cadastro de um mercado fictício: 110 itens em 2 páginas, sendo as 34 mercadorias do cadastro de exemplo, a versão fora de linha de cada uma e itens de uso e consumo, imobilizado, embalagem e serviço, que o Copiloto deixa de fora. Não pede chaves nem acessa a internet, e a análise passa pelo mesmo código do Omie real. Requisito REQ-76.

**Código cClassTrib sugerido (10/12/2026):** ao escolher a opção de um produto, a tela lista os cClassTrib oficiais dessa opção, com número, descrição e artigo, em vez de pedir para digitar. Primeiro os que a tabela prevê para o NCM; depois os que a lei liga ao produto e não ao NCM (ex.: absorventes, art. 147, 200013); depois os parecidos com a descrição. A lista vem da tabela completa de cClassTrib da calculadora da Receita (`dados/receita/cclasstrib.csv`, gerada por `scripts/tabela_receita.py`, 104 códigos de IBS e CBS para NF-e e NFC-e). Código inexistente ou de outra opção é recusado, e escolher um código que a tabela não liga ao NCM exige o motivo na observação. Requisito REQ-77.

**Banco de dados:** SQLite, só com a biblioteca padrão. Esquema em `copiloto/schema.sql` e diagrama em `docs/modelo-de-dados.svg`, gerado do esquema por `python scripts/diagrama_banco.py`. O MER (modelo conceitual, com entidades, relacionamentos e cardinalidades) fica em `docs/mer.svg` e `docs/mer.drawio`, desenhado por `python scripts/mer_banco.py`. O DER (nível lógico, notação pé de galinha, com tipos, PK, FK e obrigatoriedade) fica em `docs/der.svg` e `docs/der.drawio`, gerado do esquema por `python scripts/der_banco.py`. Localmente fica em `dados/copiloto.db` (fora do git); no servidor, em `banco/` (volume do compose). Ao atualizar o servidor com rsync, use `--exclude banco --exclude 'dados/copiloto.db*'` para não apagar o banco do servidor nem levar o local.

## Estrutura

```
app.py                  interface Streamlit: aba do lote e aba de um produto passo a passo
copiloto/enquadramento.py  verificação da entrada, prompt V3, conferência da resposta, IA simulada/manual/integrada
copiloto/tabela_oficial.py confere a sugestão da IA com a tabela oficial da Receita (NCM por anexo da LC 214)
copiloto/lote.py        cadastro inteiro: leitura de CSV/XLSX/XML, prompt em lote, aprovação automática, fila e planilha de saída
exemplos/               cadastro fictício de distribuidora e a resposta real do Gemini a ele (modo Simulada)
scripts/tabela_receita.py  extrai essa tabela da calculadora oficial (github.com/ReceitaFederal/calculadora-rtc-regime-regular)
dados/receita/          tabela extraída (CSV) e origem.json com o commit da Receita usado
copiloto/nfe.py         leitura do XML da NF-e (itens, NCM, CFOP, valores e tributos)
tests/                  testes com uma NF-e sintética
dados/                  XMLs e cadastros de exemplo (nunca dados reais de cliente sem anonimizar)
docs/                   proposta, plano, regras da transição
```

## Acesso, portal do cliente e conector MCP (10/12/2026)

- **Login e papéis:** cada escritório tem os seus usuários (administrador, contador e cliente). O primeiro administrador é criado no servidor com `docker exec -it copiloto python scripts/criar_usuario.py --escritorio "Nome" --email ... --nome ... --papel ADMIN` (senha provisória, trocada no primeiro acesso). Depois, o administrador libera os outros acessos na tela **Acessos**, e o contador libera o acesso do cliente na página do cliente.
- **Portal do cliente** (`/portal`): o empresário vê só a própria empresa, só para leitura: situação do cadastro, economia estimada e planilha quando a análise estiver pronta.
- **Conector MCP** (`/mcp`, Streamable HTTP): em **Minha conta**, gere um token pessoal (aparece uma vez). Ele vale com o seu papel e o seu escritório. No Claude Code:

  ```bash
  claude mcp add --transport http copiloto https://caioroberto.com.br/copiloto/mcp --header "Authorization: Bearer cop_..."
  ```

  Ferramentas: `meu_acesso`, `listar_clientes`, `resumo_cliente`, `fila_de_revisao`, `opcoes_de_codigo`, `decidir_produto` (só o escritório, pelas mesmas regras da tela) e `relatorio`. O conector do claude.ai na web pede OAuth, que fica para a próxima versão.
