# Plano até a entrega

## O que a disciplina pede
- MVP demonstrável, com a IA numa tarefa específica e com resultado que dá para avaliar.
- Artigo técnico de no mínimo 5 páginas.
- Apresentação de 10 a 15 minutos com demonstração, explicando decisões, testes e limitações.
- Projeto Desafio vale 40% da nota, entregue nas **aulas 7 e 8** (datas a confirmar no Blackboard). Avaliação em grupo: mais 40%, na aula 8.
- Cuidados cobrados: verificação das respostas, entradas incompletas, proteção dos dados, limites para decisões automáticas e revisão humana (NIST AI RMF – GenAI Profile 2024).

## Decisões em aberto (fechar com o grupo)
- [x] Integrantes do Grupo 4: Caio Roberto, Danilo Almeida e Guilherme Monteiro
- [ ] Quem faz cada parte
- [ ] Regime do recorte: Lucro Presumido ou Lucro Real
- [ ] Setor do recorte (sugestão: distribuição)
- [ ] Ano-alvo da simulação (sugestão: 2027, quando a CBS entra inteira)
- [ ] Interface: Streamlit (mais rápido) ou outra
- [ ] De onde vêm os XMLs de teste (NF-e sintéticas ou de empresa real anonimizada)

## Etapas
1. [x] Fechar as decisões acima (16/11: Lucro Presumido, distribuição, 2027; interface em Streamlit, e desde 30/11 também o front web)
2. [x] Leitura do XML da NF-e ([copiloto/nfe.py](../copiloto/nfe.py))
3. [x] (30/11, cenários aprovados em [cenarios-aliquotas.md](cenarios-aliquotas.md)) Conferir as regras e alíquotas da transição na lei ([regras-transicao.md](regras-transicao.md)) e parametrizar
4. [ ] Cálculo determinístico: carga atual × carga CBS/IBS no ano-alvo, margem e preço para manter a margem
5. [x] Enquadramento pela IA: prompt V3, confiança, conferência com a tabela oficial e revisão do contador (um produto e cadastro em lote)
6. [ ] Relatório: alertas priorizados e explicação em linguagem simples
7. [x] (125 testes, requisitos EARS e teste de mutação) Testes: base de produtos com enquadramento conhecido (gabarito), medir acerto da IA e conferir o cálculo à mão em alguns casos
8. [ ] Artigo (5+ páginas): problema, solução, arquitetura, testes, limitações
9. [ ] Apresentação com demonstração

## Onde acompanhar

Desde 30/11/2026, o andamento fica nas [milestones](https://github.com/koroberto/copiloto-reforma-tributaria/milestones) e [issues](https://github.com/koroberto/copiloto-reforma-tributaria/issues) do GitHub: Aula 6 (#1 a #5), Entrega final (#6, #7), Rotina mensal e conector (#8 a #12) e Módulo Simples Nacional (#13 a #16). O que foi feito em 30/11 está nas issues fechadas #17 a #24, com o commit de cada uma. Este arquivo guarda o contexto e as decisões; uma tarefa nova vira issue.

## Feito em 30/11/2026

- Front web para o contador (`web/`), publicado com senha em caioroberto.com.br/copiloto/, com o Gemini ligado.
- Homepage com o histórico das análises e a visão por cliente (REQ-41 a 43).
- Importação do cadastro pelo SPED, registro 0200 (REQ-22 a 25).
- Preço médio, custo médio e carga atual por produto pelos XMLs (REQ-26 a 30), ainda sem tela.
- Cenários de alíquota aprovados, com fonte (REQ-31 a 33).
- Banco de dados SQLite (REQ-34 a 38), com modelo lógico ([modelo-de-dados.svg](modelo-de-dados.svg)), DER ([der.svg](der.svg)) e MER ([mer.svg](mer.svg)).
- Ajustes da Aula 5: aprovados pela regra conferidos pelo contador antes da planilha (REQ-39, 40), quadro de integrações, botão e aviso de dados fictícios.

## Roadmap depois do MVP

O enquadramento do cadastro é a implantação: para um cliente, acontece uma vez. O uso recorrente vem destes itens, em ordem de prioridade.

1. [ ] **Conferência mensal das notas emitidas** (decidido pelo Caio em 30/11/2026). O escritório sobe os XMLs das NF-e emitidas no mês, e o app compara o cClassTrib de cada item com o enquadramento aprovado do produto e com a tabela oficial da Receita. Saída: a lista dos itens com código errado ou ausente, com o motivo e a nota em que apareceu, antes da fiscalização. Hoje `copiloto/nfe.py` lê os itens da nota, mas não lê o cClassTrib que saiu nela.
2. [ ] Cálculo de carga e margem por produto no ano-alvo, com o preço para manter a margem (etapa 4).
3. [ ] Aviso quando a regra muda: nova versão da tabela da Receita → lista dos produtos já aprovados, de todos os clientes, que precisam de revisão.
4. [ ] Produto novo no cadastro: classificar só o que mudou desde o último envio.

### Três frentes decididas em 30/11/2026 (pedido do Caio)

**Frente 1, até a Aula 6 (07/12): importação sem planilha manual + relatório de margem**
- [x] (30/11, REQ-22 a REQ-25) Importar o cadastro pelo arquivo SPED (EFD ICMS/IPI ou EFD Contribuições), registro 0200: código, descrição, tipo do item e NCM. O escritório já tem o arquivo de cada cliente; não depende de ERP nem de senha. Limitação: a maioria das empresas do Simples não entrega EFD.
- [x] (30/11, REQ-26 a REQ-30, `copiloto/precos.py`) Custo e preço médio por produto a partir dos XMLs de entrada e de saída, com a carga atual de ICMS, PIS e Cofins. Compra ligada à venda pelo GTIN; unidade diferente fica sem custo, com o motivo. Ainda sem tela.
- [ ] Relatório v1: carga atual × carga CBS/IBS no ano-alvo por produto, margem e preço para manter a margem, com cenários de alíquota (as alíquotas de referência ainda não são definitivas). A IA só explica e prioriza; o cálculo é do código.

**Frente 2, depois: rotina mensal e conector**
- [ ] Conferência mensal das notas emitidas (item 1 acima).
- [ ] Conector com um ERP de API aberta (Omie primeiro; Bling, Tiny/Olist e Conta Azul depois).
- [ ] Captura das notas de entrada pela SEFAZ (Distribuição DF-e), com o certificado A1 do cliente.

**Frente 3, módulo à parte: Simples Nacional**
- [x] (02/12, REQ-49 a REQ-54, issues #13 e #14; pedido do professor para a apresentação de 07/12) Recuperação de PIS/Cofins monofásico pago de novo no DAS (revenda de medicamentos, higiene e perfumaria, autopeças, bebidas frias, combustíveis, pneus), identificada pelo NCM e valorizada pelas notas de saída.
- [ ] Receita com ICMS por substituição tributária não separada no PGDAS-D.
- [ ] Decisão na Reforma: IBS/CBS dentro do DAS ou por fora, pela mistura de clientes empresa × consumidor final das notas de saída.
- [x] (02/12) Tabela de NCM monofásico com a fonte legal em `dados/legislacao/` (combustíveis sem NCM na lei ficaram de fora). Falta a de ICMS-ST.
- Antes de mostrar qualquer valor: montar a tabela de NCM monofásico e de ST com a fonte legal conferida (federal e do estado) e conferir na LC 214 as regras e os prazos da opção do Simples.

## Limitações (para o artigo)
- Não substitui o contador: o enquadramento é sugestão.
- Alíquotas de referência do IBS e da CBS ainda dependem de definição oficial; o simulador trabalha com cenários.
- Recorte de um regime e um setor.
