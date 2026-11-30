# Cenários de alíquota da CBS e do IBS (para aprovação)

Montado em 30/11/2026 para o relatório de margem do Copiloto. Cada número tem a fonte ao lado. Nada aqui foi estimado pelo grupo: o que não tem fonte oficial ficou de fora ou está marcado como "a conferir".

**Status: aprovado pelo Caio em 30/11/2026**, como está (três cenários de 2027 e 2033 como indicativo). Os números estão em `dados/cenarios-aliquotas.json`, e o relatório deixa o usuário escolher o cenário.

## 1. O que já está decidido para 2027 (o ano-alvo do MVP)

| Tributo | 2027 | Fonte |
|---|---|---|
| PIS e Cofins | Extintos | ADCT, art. 126, II (EC 132/2023) |
| IPI | Alíquota zero, exceto produtos com industrialização incentivada na Zona Franca de Manaus | ADCT, art. 126, III, "a" |
| CBS | Alíquota de referência **menos 0,1 ponto percentual** (em 2027 e 2028) | ADCT, art. 127, parágrafo único |
| IBS | **0,05% estadual + 0,05% municipal** (0,1% no total), em 2027 e 2028 | ADCT, art. 127, caput; Resolução CGIBS nº 14/2026, item I |
| ICMS e ISS | Continuam como hoje. Só começam a cair em 2029 | ADCT, art. 128 |

Ou seja: em 2027, para uma distribuidora no Lucro Presumido, **sai o PIS/Cofins cumulativo e entra a CBS com crédito**. O ICMS continua igual. O IBS é simbólico (0,1%).

## 2. A única incógnita de 2027: a alíquota de referência da CBS

- **TCU:** calculou **11,3468%, arredondada para 11,3%** (processo TC 006.529/2026-7, sessão de 28/10/2026). Fontes: [notícia do TCU](https://portal.tcu.gov.br/imprensa/noticias/tcu-calcula-aliquota-de-referencia-de-113-para-novo-tributo-sobre-consumo); a conta aparece na [Nota Técnica nº 62 da IFI/Senado](https://www12.senado.leg.br/ifi/pdf/nt62_nov2026_cbs.pdf), equação (2).
- **Senado:** fixa por resolução até **15/12/2026** ([Agência Senado, 10/11](https://www12.senado.leg.br/noticias/materias/2026/11/10/senado-recebe-acordao-do-tcu-que-propoe-aliquota-de-11-3-para-a-cbs); a nota da IFI cita a mesma data). Uma matéria de 28/10 fala em 22/12 ([Agência Senado, 28/10](https://www12.senado.leg.br/noticias/materias/2026/10/28/reforma-tributaria-tcu-calcula-aliquota-da-cbs-em-11-3-para-2027)). Se o Senado não fixar, vale a do TCU a partir de 1º/01/2027 (mesma matéria de 28/10).
- **Situação hoje (30/11):** não achei resolução do Senado publicada. O TCU avisa que 11,3% "não corresponde, necessariamente" ao que será cobrado.
- **Sensibilidade (IFI, NT 62):** com hipóteses diferentes, a alíquota de referência ficaria entre **10,55% e 11,42%**. O contrafactual da "Tese do Século" dá 10,78%. A banda de conformidade estimada pela Receita dá de 11,03% a 11,42%.

### Cenários propostos para 2027

| Cenário | Alíquota de referência da CBS | CBS cobrada em 2027 (−0,1 p.p.) | IBS 2027 | Fonte da referência |
|---|---|---|---|---|
| **Base** | 11,3% | **11,2%** | 0,1% | TCU, cálculo de 28/10/2026 |
| **Baixo** | 10,78% | **10,68%** | 0,1% | IFI, NT 62, contrafactual da Tese do Século |
| **Alto** | 11,42% | **11,32%** | 0,1% | IFI, NT 62, limite superior da banda de conformidade |

Sobre a alíquota, o enquadramento que o Copiloto já faz aplica a redução de cada produto:
- **Alíquota zero** (Anexo I e outros): CBS e IBS = 0.
- **Redução de 60%**: paga 40% da alíquota. Na Base, a CBS fica em 4,48% (40% de 11,2%).
- **Alíquota cheia**: a alíquota do cenário.

Quando o Senado publicar a resolução, o cenário Base troca para o número oficial.

## 3. Visão de longo prazo (2033, reforma completa): só indicativa

| Cenário | CBS | IBS | Soma | Fonte |
|---|---|---|---|---|
| **Estimativa oficial do IBS (CGIBS)** | 9,21% | 18,7% | 27,91% | Resolução CGIBS nº 14/2026, Quadro 2 (atualiza a estimativa inicial da Fazenda, de 26,5%, pelo fator 1,0532) |
| **CBS do TCU + IBS do CGIBS** | 11,3% | 18,7% | 30,0% | Combinação das duas fontes acima |

**Cuidados:**
- O próprio CGIBS diz que os 18,7% são **metodológicos** (para projetar arrecadação), não a alíquota oficial.
- As duas fontes não batem entre si: o CGIBS usou CBS de 9,21%, e o TCU depois calculou 11,3%. Por isso a segunda linha é só uma combinação conservadora, sem fonte única.
- A Constituição prevê revisão das alíquotas de referência em 2030 e 2035 conforme tetos (ADCT, art. 130, §§ 4º a 6º). Não modelei isso.
- De 2029 a 2032, o ICMS cai para 9/10, 8/10, 7/10 e 6/10 da alíquota atual (ADCT, art. 128), e o IBS desses anos é fixado por resolução do Senado (art. 130). Não há número oficial do IBS ano a ano, então **não proponho cenários de 2029 a 2032**.

**Sugestão:** o relatório v1 usa só 2027 (Base, Baixo e Alto). 2033 aparece como "visão de longo prazo, indicativa", ou fica para depois.

## 4. Pontos a conferir antes de programar o cálculo (não são alíquotas)

1. **Base de cálculo da CBS em 2027:** se o ICMS entra ou não na base da CBS durante a transição. Preciso ler o artigo da LC 214 sobre a base (com as mudanças da LC 227/2026) antes de escrever o código.
2. **Crédito da CBS nas compras:** o Copiloto vai usar a CBS destacada na nota de compra. Fornecedor do Simples gera crédito diferente: no v1, essas compras ficam sinalizadas, sem crédito estimado.
3. **Número do acórdão do TCU:** os sites citam "Acórdão 2933/2026", mas a página do TCU não mostra o número. No relatório, vou citar "TCU, TC 006.529/2026-7, sessão de 28/10/2026" até confirmar.

## Para aprovar

- [x] Cenários de 2027: Base 11,2%, Baixo 10,68%, Alto 11,32% de CBS, e IBS 0,1%
- [x] Incluir 2033 como "indicativo" no v1: sim
- [x] Trocar o Base pela resolução do Senado quando sair (pendente: a resolução ainda não saiu)

## Fontes lidas

- EC 132/2023, ADCT arts. 125 a 130: https://www.planalto.gov.br/ccivil_03/constituicao/emendas/emc/emc132.htm
- TCU, notícia de 28/10/2026: https://portal.tcu.gov.br/imprensa/noticias/tcu-calcula-aliquota-de-referencia-de-113-para-novo-tributo-sobre-consumo
- Agência Senado, 28/10/2026: https://www12.senado.leg.br/noticias/materias/2026/10/28/reforma-tributaria-tcu-calcula-aliquota-da-cbs-em-11-3-para-2027
- Agência Senado, 10/11/2026: https://www12.senado.leg.br/noticias/materias/2026/11/10/senado-recebe-acordao-do-tcu-que-propoe-aliquota-de-11-3-para-a-cbs
- IFI/Senado, Nota Técnica nº 62, novembro de 2026: https://www12.senado.leg.br/ifi/pdf/nt62_nov2026_cbs.pdf
- Resolução CGIBS nº 14, de 29/07/2026: https://www.cgibs.gov.br/upload/arquivos/202607/31144942-resoluc-ao-cgibs-n-14-de-29-de-julho-de-2026-proposta-percentual-ibs-cgibs-2027.pdf
