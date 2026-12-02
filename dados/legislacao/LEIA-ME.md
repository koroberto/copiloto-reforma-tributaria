# Tabelas da legislação usadas na recuperação de crédito (issues #13 e #14)

Levantadas em 02/12/2026 no texto oficial (Planalto e normas da Receita). Cada linha tem a norma, o dispositivo e a URL.

- `ncm-monofasico.csv`: NCM com PIS/Cofins monofásico (tributação concentrada). Leis 10.147/2000 (medicamentos, perfumaria e
  higiene), 10.485/2002 (autopeças, pneus, veículos e máquinas), 13.097/2015 (bebidas frias) e IN RFB 2.121/2022 (correlação
  com a TIPI atual e GLP). Linhas marcadas "[SOMENTE Ex ...]" ou "[CONDICIONADO À DESTINAÇÃO]" e as bebidas frias não bastam
  pelo NCM: o sistema mostra como "a conferir". Combustíveis sem NCM na lei (gasolina, diesel, etanol) ficaram de fora.
- `simples-partilha.csv`: LC 123/2006, Anexos I e II (redação da LC 155/2016): faixas, alíquota nominal, valor a deduzir e
  percentual de Cofins e PIS/Pasep na repartição. Percentuais em pontos (4.00 = 4%).

Regras ligadas: LC 123, art. 18, §1º-A (alíquota efetiva), §1º-B (repartição) e §4º-A, I (segregar a receita monofásica);
Resolução CGSN 140/2018, art. 25, §6º (desconsiderar o percentual de PIS e Cofins), art. 39 (retificação do PGDAS-D) e
arts. 128 a 132 (restituição e compensação); CTN, art. 168, I, e LC 118/2005, art. 3º (prazo de 5 anos).

A LC 214/2025, art. 542 (efeitos em 1º/01/2027, art. 544, III, red. LC 227/2026), revoga essas leis do monofásico e tira o
PIS e a Cofins do Simples: as tabelas valem para fatos geradores até 31/12/2026.
