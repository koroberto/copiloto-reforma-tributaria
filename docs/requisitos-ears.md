# Requisitos do enquadramento em lote (EARS)

Formato EARS, como na Aula 07 de Construção de Assistentes (EARS → BDD → TDD → teste de mutação). Cada requisito é uma frase testável e tem número. O número vai no nome do teste (`test_REQ05_...`), e a tabela no fim liga cada requisito aos testes que o cobrem. Os requisitos detalham o RF01 a RF04 e o RNF02 a RNF04 da Aula 2 para a versão em lote.

## Entrada

- **REQ-01** Quando o contador envia um cadastro em CSV ou XLSX, o sistema deve achar as colunas de código, descrição e NCM pelo nome, em qualquer ordem e com ou sem acento.
- **REQ-02** Se a planilha não tiver uma coluna de descrição, o sistema deve recusar o arquivo e dizer qual cabeçalho usar.
- **REQ-22** Quando o contador envia um arquivo SPED (EFD ICMS/IPI ou EFD Contribuições), o sistema deve ler o registro 0200 e trazer código, descrição e NCM de cada item, sem exigir cabeçalho de planilha nem extensão específica.
- **REQ-23** Onde o item do registro 0200 for de uso e consumo (tipo 07), ativo imobilizado (08) ou serviço (09), ou insumo que a empresa não revende (01, 02, 03, 06 e 10), o sistema deve deixá-lo fora do enquadramento e informar quantos ficaram de fora e por quê.
- **REQ-24** Se o mesmo código de item aparecer mais de uma vez no SPED, o sistema deve considerá-lo uma vez só.
- **REQ-25** Se o arquivo SPED não tiver nenhum registro 0200, o sistema deve recusar o arquivo e dizer que falta o cadastro de itens.
- **REQ-03** Quando o contador envia XMLs de NF-e, o sistema deve listar cada produto uma vez só, mesmo que ele apareça em várias notas.
- **REQ-04** Se um XML estiver com defeito, o sistema deve listar o arquivo como não lido e seguir com os outros.

## Verificação, antes da IA

- **REQ-05** Se a descrição estiver vazia ou o NCM não tiver 8 dígitos, o sistema deve barrar o item antes da IA e mostrar o motivo.
- **REQ-06** Se o NCM tiver 7 dígitos, o sistema deve completar o zero à esquerda e anotar a correção no item.

## IA

- **REQ-07** O sistema deve mandar à IA só a descrição e o NCM dos itens válidos, num único prompt (ou em blocos de 40 no modo integrado).
- **REQ-08** Se a IA responder com categoria fora da lista, resposta vazia ou fora do formato, o sistema deve tratar o item como REVISAO_HUMANA com confiança baixa.
- **REQ-09** Se a IA deixar de responder um item, o sistema deve mandar o item para a fila e avisar quais faltaram.
- **REQ-10** Se a IA estiver indisponível (sem chave, sem rede ou com erro num bloco), o sistema deve seguir com o resto do lote e mandar os itens afetados para a fila, sem inventar resultado.

## Conferência e aprovação automática

- **REQ-11** Se a IA sugerir uma redução que a tabela oficial não prevê para o produto, o sistema deve mandar o item para a fila. Um tratamento que depende de quem compra (produtor rural, órgão público) não confirma a redução.
- **REQ-12** Quando a tabela oficial e a IA concordam, com confiança alta, sem alertas e com um único cClassTrib possível, o sistema deve aprovar o item sozinho, com o cClassTrib, e marcá-lo como "automático".
- **REQ-13** Se o NCM puder ter um tratamento que a tabela por NCM não mostra (9619 para absorvente e fralda, capítulo 30 para medicamentos), o sistema deve mandar o item para a fila.
- **REQ-14** Se a IA sugerir PADRAO para um NCM que aparece num anexo do produto, o sistema deve mandar o item para a fila com os anexos possíveis.

## Decisão do contador e saída

- **REQ-15** Quando o contador aceita a sugestão ou escolhe o enquadramento, o sistema deve preencher o cClassTrib pela tabela oficial se houver um só.
- **REQ-16** Se o contador escolher uma redução sem informar um cClassTrib possível, ou PADRAO com código diferente de 000001, o sistema deve recusar a decisão e dizer o motivo.
- **REQ-17** Quando o contador muda um item aprovado automaticamente, o sistema deve registrar a decisão como do contador.
- **REQ-18** Enquanto houver item pendente, o sistema deve bloquear o download da planilha de saída.
- **REQ-20** Enquanto o modo Simulada estiver ativo, quando o contador consulta um único produto que está no cadastro de exemplo ou nos casos T1 a T6, o sistema deve devolver a resposta gravada do Gemini, sem diferenciar maiúsculas, acentos, pontuação e espaços.
- **REQ-21** Se, no modo Simulada, o produto consultado não tiver resposta gravada, o sistema deve dizer que é um modo de demonstração e indicar o que fazer (escolher um produto de exemplo ou usar o modo Manual), sem sugerir enquadramento.
- **REQ-19** O sistema deve exportar, por item, código, descrição, NCM, enquadramento, cClassTrib, descrição do cClassTrib, anexo e quem decidiu, em CSV que abre direto no Excel.

## Preço, custo e carga atual (base do relatório de margem)

- **REQ-26** Quando o contador envia XMLs de NF-e para a análise de margem, o sistema deve descobrir o CNPJ da empresa (o que mais aparece como emitente ou destinatário), tratar as notas emitidas por ela como saídas e as recebidas como entradas, e ignorar com aviso as notas em que ela não aparece.
- **REQ-27** Para cada produto vendido, o sistema deve somar quantidade, receita e ICMS, PIS, Cofins e IPI, e calcular o preço médio e a carga atual (ICMS + PIS + Cofins sobre a receita), contando só CFOP de venda (grupos 100 e 400, sem as transferências 408 e 409).
- **REQ-28** Se a nota tiver CFOP de devolução, remessa, bonificação ou outra operação que não é compra nem venda, o sistema deve deixá-la fora das médias e contar quantos itens ficaram de fora.
- **REQ-29** Onde a compra e a venda de um produto tiverem o mesmo código de barras (GTIN) e a mesma unidade, o sistema deve calcular o custo médio de compra (valor do produto + IPI, por unidade) e a margem bruta estimada sobre o preço médio.
- **REQ-30** Se o produto vendido não tiver compra com o mesmo GTIN, ou a unidade da compra for diferente da unidade da venda, o sistema deve deixar o custo e a margem em branco e dizer o motivo.

## Cenários de alíquota (aprovados em 30/11/2026, `docs/cenarios-aliquotas.md`)

- **REQ-31** O sistema deve oferecer só os cenários aprovados (Base, Baixo e Alto de 2027; os de 2033 marcados como indicativos), cada um com a fonte escrita.
- **REQ-32** Quando o produto tem enquadramento decidido, o sistema deve aplicar a alíquota de CBS e de IBS do cenário conforme o enquadramento: alíquota zero → 0; redução de 60% → 40% da alíquota; alíquota cheia → alíquota do cenário.
- **REQ-33** Se o enquadramento for regime específico, estiver em revisão ou ainda não tiver sido decidido, o sistema não deve calcular a alíquota e deve dizer o motivo.

## Banco de dados (SQLite, `copiloto/schema.sql`, modelo em `docs/modelo-de-dados.svg`)

- **REQ-34** Quando o contador envia um cadastro, o sistema deve gravar no banco a empresa (por apelido, sem CNPJ), o envio, os produtos e o enquadramento de cada item, com a sugestão da IA, a conferência da tabela oficial e a situação (automático ou fila).
- **REQ-35** Quando o contador decide, altera ou desfaz o enquadramento de um item, o sistema deve gravar a decisão, o cClassTrib, quem decidiu, a observação e a data.
- **REQ-36** Enquanto o servidor estiver de pé ou depois de reiniciado, o sistema deve conseguir abrir de novo um envio gravado, com as decisões, e gerar a mesma planilha.
- **REQ-37** Se o mesmo código de produto voltar num envio novo da mesma empresa, o sistema deve atualizar o produto, sem duplicar, e manter o histórico de cada envio.
- **REQ-38** O sistema deve gravar os cenários de alíquota aprovados no banco, iguais ao arquivo de dados, sem duplicar quando o banco for aberto de novo.

## Conferência dos aprovados pela regra (slides 14 e 16 da Aula 5: sugestão ≠ decisão confirmada por pessoa)

- **REQ-39** Enquanto houver itens aprovados pela regra (tabela oficial e IA de acordo) que o contador ainda não conferiu, o sistema não deve liberar a planilha e deve dizer quantos faltam conferir.
- **REQ-40** Quando o contador confirma os aprovados pela regra, o sistema deve gravar a confirmação e a data; quando ele desfaz, a planilha volta a ficar bloqueada.

## Homepage: histórico das análises e visão por cliente

- **REQ-41** Quando o contador abre o Copiloto, o sistema deve mostrar o histórico das análises, da mais recente para a mais antiga, com cliente, data e hora de Brasília, origem do cadastro, número de produtos e situação (em revisão, falta conferir ou pronta para baixar).
- **REQ-42** Quando o contador escolhe um cliente, o sistema deve mostrar só as análises desse cliente e o resumo dele (análises, produtos e data da última análise).
- **REQ-43** Quando o contador abre uma análise do histórico, o sistema deve reabri-la na revisão com as decisões gravadas.

## Conector Omie (issue #9)

- **REQ-44** Quando o contador busca os produtos pela integração do cliente com o Omie (REQ-73), o sistema deve buscá-los página a página (100 por página, uma página por vez) e trazer código, descrição e NCM para a análise. (Até 09/12/2026 as chaves eram digitadas a cada importação; agora ficam na integração.)
- **REQ-45** Onde o produto do Omie estiver inativo ou for de um tipo que a empresa não vende (uso e consumo, imobilizado, serviço, insumos), o sistema deve deixá-lo fora e dizer quantos ficaram de fora e por quê.
- **REQ-46** Se o Omie recusar a chamada (chave inválida, limite de uso, aplicativo sem API) ou não responder, o sistema deve mostrar a mensagem do Omie, sem criar a análise.
- **REQ-47** Se o cliente tiver mais produtos que o limite por análise, o sistema deve analisar os primeiros até o limite e avisar quantos ficaram de fora.
- **REQ-48** O banco deve aceitar a origem OMIE, inclusive num banco criado antes do conector, sem perder as análises gravadas.

## Recuperação de crédito: PIS/Cofins monofásico no Simples (issues #13 e #14)

- **REQ-49** Quando o NCM do produto vendido estiver na tabela de tributação monofásica (dados/legislacao/ncm-monofasico.csv), o sistema deve marcá-lo como monofásico, com a norma, o dispositivo e o link; quando o NCM cair numa exceção expressa da lei (ex.: 33.06, 3003.90.56), deve marcá-lo como não monofásico.
- **REQ-50** Onde o NCM sozinho não basta (código só para um "Ex" da TIPI, exceção por "Ex", autopeça que depende da destinação, bebida fria que só zera para o varejista), o sistema deve marcar o produto como "a conferir", com o motivo, e não somá-lo ao valor confirmado.
- **REQ-51** Quando o contador informa o anexo e a receita bruta dos últimos 12 meses (RBT12), o sistema deve achar a faixa e calcular a alíquota efetiva ((RBT12 × alíquota − parcela a deduzir) / RBT12) e a parte dela que é PIS e Cofins, pela tabela da LC 123.
- **REQ-52** Se a RBT12 passar do limite do Simples (R$ 4,8 milhões) ou não for informada, o sistema deve recusar o cálculo e dizer por quê.
- **REQ-53** Quando o contador envia os XMLs das notas de venda, o sistema deve somar, por competência e por produto, a receita monofásica das vendas da própria empresa e estimar o valor pago a mais (receita monofásica × parte de PIS e Cofins da alíquota efetiva).
- **REQ-54** Se a competência já passou de 5 anos (CTN, art. 168) ou for de 2027 em diante (sem PIS/Cofins pela LC 214), o sistema deve deixá-la fora do valor e avisar; e deve destacar as competências que completam 5 anos nos próximos 90 dias.

## Qualidade da IA (Aula 6, 07/12/2026)

- **REQ-55** Se a validação recusar a resposta da IA (categoria fora da lista ou resposta vazia), o sistema deve mandar o item para a fila dizendo que a resposta foi recusada pela aplicação e qual categoria chegou, sem apresentar a justificativa da IA como um pedido de revisão dela.

## Uso por quem não é contador (09/12/2026, proposta de UX em linguagem simples)

- **REQ-56** Se a tabela oficial não confirmar a categoria sugerida pela IA, o sistema deve guardar a sugestão original da IA e mostrá-la como sugestão não confirmada pela tabela, em vez de apresentá-la como "incerta".
- **REQ-57** O sistema deve escrever as mensagens ao usuário com o nome das categorias em palavras (alíquota zero, redução de 60%, alíquota cheia, regime específico, revisão humana), nunca com o código interno.
- **REQ-58** Quando a pessoa marca um item como "Não sei, deixar para o contador", o sistema deve mantê-lo pendente, guardar a pergunta opcional, contá-lo como dúvida no resumo e não liberar a planilha enquanto ele não for decidido; decidir o item ou desfazer a marca tira a dúvida.
- **REQ-59** Enquanto houver itens deixados para o contador, o sistema deve oferecer uma lista para baixar com código, produto, NCM, sugestão da IA em palavras, motivo da dúvida e a pergunta de cada um, e só com esses itens.
- **REQ-60** O sistema deve gravar no banco a marca de dúvida e a sugestão original da IA, e devolvê-las iguais ao reabrir a análise; um banco criado antes deve ganhar as colunas sem perder dados.

## Página inicial para muitos clientes (09/12/2026)

- **REQ-61** Quando o usuário busca um cliente, o sistema deve achar pelo apelido sem diferenciar maiúsculas, minúsculas e acentos, em qualquer parte do nome.
- **REQ-62** O sistema deve mostrar a situação de cada cliente pela análise mais recente dele (produtos para decidir, falta conferir ou pronta) e permitir filtrar por "com pendência" e "prontos", com a contagem de cada filtro.
- **REQ-63** O sistema deve listar os clientes em páginas de 20, informando o total encontrado, e ordenar por análise mais recente, por nome ou por número de pendências.
- **REQ-64** O sistema deve mostrar no topo da página inicial até 5 análises que ainda precisam de alguém (produtos para decidir ou falta conferir), da mais recente para a mais antiga, uma por cliente, com o total.

## Relatório para o empresário e envio ao ERP (09/12/2026)

- **REQ-65** Onde a planilha do cadastro tiver uma coluna de receita (receita, receita anual, faturamento, vendas, valor vendido ou receita 12 meses), o sistema deve ler o valor de cada produto em formato brasileiro (ex.: "R$ 1.234,56"); valor vazio ou inválido deixa o produto sem receita, sem barrar o envio.
- **REQ-66** Quando a análise estiver pronta, o sistema deve montar um relatório com a quantidade de produtos em cada enquadramento e, para quem tem receita, o imposto sobre as vendas com a alíquota cheia, o imposto com o enquadramento decidido e a diferença (economia), no cenário base de 2027 e no cenário indicativo de 2033; produtos sem receita e em regime específico entram na contagem, mas não na soma, com o motivo.
- **REQ-67** Se nenhum produto de um enquadramento tiver receita no cadastro, o sistema deve aceitar a receita anual do grupo informada pelo usuário e usá-la no cálculo desse grupo, marcando que o valor foi informado.
- **REQ-68** Enquanto a análise não estiver pronta (fila zerada e aprovados conferidos), o sistema deve recusar o relatório e o envio ao ERP, dizendo o que falta.
- **REQ-69** Quando o usuário envia a análise a um ERP (simulado nesta versão), o sistema deve validar cada produto (código e cClassTrib de 6 dígitos), devolver um protocolo e o resultado de cada um (atualizado, sem mudança ou erro, com o motivo), gravar o envio e o estado dos produtos no ERP simulado; reenviar a mesma análise deve resultar em "sem mudança".

## Integrações com o ERP por cliente (09/12/2026)

- **REQ-70** Quando o contador cadastra uma integração (sistema, nome, App Key e App Secret, e opcionalmente o cliente), o sistema deve testar as chaves no ERP e só gravar se o ERP aceitar, mostrando quantos produtos encontrou; se recusar, não grava nada e mostra a mensagem do ERP.
- **REQ-71** O sistema deve gravar as chaves cifradas, com a chave da cifra fora do banco (variável de ambiente ou arquivo com permissão 600), e nunca devolvê-las para a tela: a lista mostra só o nome, o sistema, os 4 últimos dígitos da App Key, os clientes associados e o último teste.
- **REQ-72** O sistema deve permitir associar cada cliente a uma integração (uma por cliente; a mesma integração pode servir a mais de um), trocar e desfazer a associação, pela tela de Integrações ou pela página do cliente.
- **REQ-73** Onde o cliente da nova análise tiver integração, o sistema deve mostrar "Buscar no ERP e analisar" como opção principal, sem pedir as chaves; enviar planilha, SPED ou XMLs continua disponível.
- **REQ-74** Quando o contador remove uma integração, o sistema deve apagar as chaves e as associações; as análises já feitas continuam.
- **REQ-75** Se as chaves guardadas não puderem ser lidas (chave da cifra do servidor trocada) ou o ERP passar a recusá-las, o sistema deve pedir para trocar as chaves, sem criar a análise; trocar as chaves só vale depois de o ERP aceitar as novas.
- **REQ-76** Onde o contador escolhe a integração "Omie de demonstração", o sistema deve responder no formato documentado da API do Omie (ListarProdutos e ListarProdutosResumido: páginas de até 100, `filtrar_apenas_omiepdv` com padrão "S", campos `codigo`, `descricao`, `ncm`, `ean`, `unidade`, `inativo`, `tipoItem`) com o cadastro de um mercado fictício, sem pedir chaves e sem acessar a internet, e a análise deve seguir o mesmo caminho do Omie real; essa integração não aceita troca de chaves.

## Código cClassTrib sugerido na decisão (10/12/2026)

- **REQ-77** Quando o contador escolhe a opção de um produto (alíquota zero, redução de 60% ou regime específico), o sistema deve listar os cClassTrib oficiais dessa opção (tabela completa de IBS e CBS para NF-e e NFC-e, extraída da calculadora da Receita, dados/receita/cclasstrib.csv), com número, descrição e artigo da LC 214/2025, nesta ordem: os que a tabela prevê para o NCM, os que a lei liga ao produto e não ao NCM (ex.: absorventes no 9619), os parecidos com a descrição e os demais, com os de operação específica no fim de cada grupo. Se o código escolhido ou digitado não existir na tabela oficial ou for de outra opção, o sistema deve recusar e dizer por quê; se a tabela não ligar o código ao NCM do produto, o sistema deve exigir o motivo na observação, que vai para a planilha.

## Jev como IA principal, Gemini de reserva (10/12/2026)

- **REQ-78** O sistema deve mandar ao Jev (TypeSafe, `POST /v1/systemone`) só a descrição e o NCM de cada item, com a versão do modelo fixada (`jev-1.14.0`, trocável por `JEV_MODEL`), numa única pergunta de escolha entre as 5 categorias do prompt V3.
- **REQ-79** Quando o Jev responder, o sistema deve converter a confiança calibrada em "alta" (≥ 0,95), "média" (≥ 0,70) ou "baixa" e escrever a justificativa com a opção escolhida, a confiança e a segunda opção mais provável quando ela tiver pelo menos 5%; a aprovação pela regra continua exigindo tabela oficial de acordo, confiança alta e um único cClassTrib.
- **REQ-80** Se o Jev devolver uma opção fora da lista ou uma resposta sem a escolha, o sistema deve tratar o item como no REQ-08: revisão humana, confiança baixa e o motivo de recusa da aplicação.
- **REQ-81** Se a resposta vier de um modelo cujo nome não comece com "jev", o sistema deve mandar o item para a fila com o aviso, mesmo com confiança alta.
- **REQ-82** Se o Jev responder 429 ou 529, ou a rede falhar, o sistema deve tentar de novo até 3 vezes com espera crescente; se ainda assim falhar (ou responder 401 ou 422), o item deve ser classificado pelo Gemini de reserva, com um aviso de quantos itens foram para a reserva e por quê; se o Gemini também falhar, o item vai para a fila (REQ-10).
- **REQ-83** Onde houver `TYPESAFE_API_KEY`, o sistema deve usar o Jev como IA principal e informar "jev" em `/api/info` e em cada análise; sem ela, o sistema segue com o Gemini, e sem as duas chaves, no modo demonstração.
- **REQ-84** O sistema deve aceitar "jev" como IA da análise no banco, refazendo a tabela de bancos antigos sem perder análises.

## Escritório, login e papéis (10/12/2026)

- **REQ-85** O sistema deve ligar cada usuário a um escritório, com o papel ADMIN, CONTADOR ou CLIENTE (o CLIENTE ligado a uma empresa do mesmo escritório), e guardar a senha só como hash scrypt com sal próprio.
- **REQ-86** Quando o usuário entrar com e-mail e senha certos, o sistema deve abrir uma sessão de 12 horas num cookie HttpOnly, Secure e SameSite=Strict, guardando no banco só o hash do token; sair encerra a sessão. Se um pedido de escrita com sessão (ou o login) vier de outra origem (cabeçalho Origin diferente do endereço do Copiloto), o sistema deve recusar com 403.
- **REQ-87** Se o e-mail ou a senha estiverem errados, o sistema deve responder a mesma mensagem nos dois casos; se houver 5 erros em 15 minutos para o mesmo e-mail ou o mesmo IP, o sistema deve recusar novas tentativas por 15 minutos, mesmo com a senha certa.
- **REQ-88** Se uma chamada à API não tiver sessão válida nem token válido (vencido, revogado ou de usuário desativado), o sistema deve responder 401; só a entrada (login) e a página ficam abertas.
- **REQ-89** Enquanto o usuário for de um escritório, o sistema deve mostrar e aceitar só os clientes, as análises e as integrações desse escritório; o que for de outro escritório responde 404, como se não existisse. O mesmo apelido de cliente pode existir em escritórios diferentes.
- **REQ-90** Enquanto o usuário for CLIENTE, o sistema deve deixar ver só a própria empresa (análises, planilha, dúvidas e relatório) e recusar com 403 decidir, conferir, enviar cadastro, enviar ao ERP, consultar, integrações, crédito e usuários.
- **REQ-91** Quando o ADMIN cadastrar um usuário, ou o contador liberar o acesso de um cliente, o sistema deve gerar uma senha provisória, mostrada uma vez, e exigir a troca no primeiro acesso; o CONTADOR só cadastra CLIENTE, e um e-mail já usado é recusado.
- **REQ-92** Se a senha nova tiver menos de 10 ou mais de 200 caracteres, for igual à atual ou a senha atual estiver errada, o sistema deve recusar a troca e dizer por quê.
- **REQ-93** Onde o usuário gerar um token de acesso (para o conector MCP), o sistema deve mostrar o token uma vez, guardar só o hash e o prefixo, registrar o último uso e permitir revogar (trocar a senha revoga todos os tokens); o token vale com o mesmo papel e escritório do usuário.
- **REQ-94** Quando um banco antigo for aberto, o sistema deve criar o escritório "Grupo 4 (demonstração)" e ligar a ele todas as empresas e integrações, sem perder análises.
- **REQ-95** O relatório para imprimir deve usar o nome do cliente gravado na análise, sem aceitar outro nome pela URL.

## Portal do cliente (10/12/2026)

- **REQ-96** Enquanto o usuário for CLIENTE, o sistema deve abrir o portal da empresa dele, só de leitura, com a situação do cadastro (produtos enquadrados, quantos ainda estão com o escritório e a data da última análise) e, com a análise pronta, a economia estimada em 2027 e 2033, o relatório para imprimir e a planilha com o cClassTrib.
- **REQ-97** Se a empresa ainda não tiver análise, ou a última ainda estiver com o escritório, o portal deve dizer isso e o que falta, sem mostrar valores de uma análise incompleta.

## Conector MCP (10/12/2026)

- **REQ-98** Quando um assistente de IA chamar o conector MCP (`/mcp`, Streamable HTTP) com um token pessoal válido, o sistema deve atender como o dono do token, com o mesmo papel, escritório e empresa, oferecendo ferramentas para ver clientes, análises, a fila de revisão, os códigos possíveis e o relatório e, para o contador, decidir um produto pelas mesmas regras da tela (REQ-77); sem token, com token revogado ou de usuário desativado, o sistema deve responder 401.
- **REQ-99** Enquanto o dono do token for CLIENTE, as ferramentas devem ler só a própria empresa e recusar decidir produtos e listar clientes; análise de outro escritório ou de outra empresa deve ser tratada como inexistente.

## Conferência mensal das notas emitidas (10/12/2026)

Todo mês a empresa envia os XMLs das NF-e e NFC-e que emitiu, e o Copiloto confere se cada item saiu com o cClassTrib do enquadramento aprovado (a planilha que o próprio Copiloto exporta). Faixa REQ-100 a REQ-119.

- **REQ-100** Quando o sistema lê um item de NF-e ou NFC-e que tem o grupo IBSCBS (leiaute da NT 2025.002, Reforma Tributária do Consumo), deve trazer o CST e o cClassTrib e, quando informados, a base de cálculo, as alíquotas e os valores do IBS estadual, do IBS municipal e da CBS, além do modelo (55 ou 65), do número e da competência (AAAA-MM) da nota.
- **REQ-101** Se o item não tiver o grupo IBSCBS, o sistema deve ler a nota normalmente e deixar o cClassTrib do item vazio, sem tratar a falta como erro de leitura.
- **REQ-102** Quando o sistema confere as notas do mês, deve casar cada item com o enquadramento aprovado primeiro pelo código do produto e, se o código não estiver no enquadramento, pelo NCM com a descrição normalizada (sem acento, sem diferença de maiúsculas e de espaços), dizendo por qual dos dois casou.
- **REQ-103** Quando o item casou com um produto aprovado, o sistema deve marcar OK se o cClassTrib emitido for igual ao aprovado e CCLASSTRIB_DIVERGENTE se for diferente, mostrando os dois códigos.
- **REQ-104** Se o item saiu sem cClassTrib, o sistema deve marcar CCLASSTRIB_AUSENTE; se o cClassTrib emitido não existir na tabela oficial completa (dados/receita/cclasstrib.csv), deve marcar CODIGO_INEXISTENTE. Essas duas situações valem antes das outras, porque são erro da nota qualquer que seja o produto.
- **REQ-105** Se o item não casar com nenhum produto do enquadramento aprovado, ou casar com uma linha sem cClassTrib aprovado, o sistema deve marcar PRODUTO_SEM_ENQUADRAMENTO (quando não for ausente nem inexistente) e pôr o produto na lista de produtos novos para analisar, uma vez só, mesmo que apareça em várias notas, com código, descrição, NCM e os números das notas.
- **REQ-106** O sistema deve resumir a conferência por competência (ano e mês da emissão), com o número de notas e de itens, a contagem de cada situação (inclusive as que ficaram em zero) e, para cada situação que teve item fora do OK, o que fazer em linguagem para quem não é contador.
- **REQ-107** Se um XML do mês estiver com defeito ou não for NF-e, o sistema deve listá-lo como não lido, com o motivo, e conferir os outros.
- **REQ-108** Quando o sistema recebe o enquadramento aprovado na planilha que o próprio Copiloto exporta (ponto e vírgula, com BOM), deve ler código, descrição, NCM, enquadramento e cClassTrib de cada produto.

### Histórico da conferência no banco e na página do cliente

- **REQ-109** Quando o contador envia os XMLs de NF-e e NFC-e emitidos por um cliente, o sistema deve gravar cada nota, cada item e a situação do item, e devolver o resumo de cada competência recebida, como no REQ-106. Se um arquivo passar de 5 MB, o sistema deve recusar o envio inteiro, dizendo o nome do arquivo, sem gravar nada. Se a soma dos arquivos de um envio passar de 100 MB, o sistema deve recusar o envio inteiro, dizendo o limite, sem gravar nada e sem guardar mais do que o limite enquanto recebe o envio; o limite vale para o envio do contador e do CLIENTE (REQ-115). Se um arquivo não for NF-e ou NFC-e lida, ou se a nota não tiver chave de acesso, o sistema deve listá-lo como não lido, com o motivo, e gravar os outros (REQ-107).
- **REQ-110** Se chegar uma nota com chave de acesso já gravada no mesmo cliente, o sistema deve substituir a nota anterior e os itens dela, de modo que o resumo conte cada nota e cada item uma vez só. A mesma chave em clientes diferentes são notas diferentes: o reenvio num cliente não muda o outro.
- **REQ-111** O sistema deve conferir cada produto contra a decisão mais recente dele entre as análises do cliente com planilha liberada (sem item na fila e com os aprovados pela regra conferidos, REQ-18, REQ-39). Se o produto só tiver decisão em análise ainda não liberada, essa decisão não conta.
- **REQ-112** Se o cliente não tiver nenhuma análise com planilha liberada, o sistema deve recusar o envio das notas, sem gravar nenhuma, e dizer que é preciso terminar e liberar a análise do cadastro antes.
- **REQ-113** Quando o contador abre a conferência de um cliente, o sistema deve listar as competências gravadas, a mais recente primeiro, com o resumo de cada uma; quando escolhe uma competência, deve mostrar os itens fora do OK, os produtos novos e os arquivos não lidos dos envios dela. Se uma decisão de enquadramento mudar depois do envio, o sistema deve manter a situação gravada até as notas serem enviadas de novo.
- **REQ-114** Quando o contador abre um cliente, a tela deve mostrar a seção "Conferência mensal", com o envio dos XMLs e o histórico por competência, cada situação em palavras e o texto "o que fazer" do REQ-106, nunca o código interno da situação (REQ-57).
- **REQ-119** Onde uma competência tiver produtos novos, o sistema deve oferecer a planilha deles, com código, descrição e NCM, num formato que a "Nova análise" aceita sem ajuste. Se a competência pedida não tiver notas, o sistema deve responder que não a encontrou.
- **REQ-115** Enquanto o usuário for CLIENTE, o sistema deve deixar enviar os XMLs do mês e ver a conferência só da própria empresa, com as mesmas regras e limites do envio do contador (REQ-109 a REQ-113), e mostrar no portal a competência mais recente com as contagens, cada item fora do OK (nota, produto, situação em palavras e o que fazer), os produtos novos com o aviso de que o escritório vai analisá-los, os arquivos não lidos e as outras competências numa lista que abre o detalhe; se a competência não tiver item fora do OK, o portal deve dizer que todas as notas do mês saíram com o código aprovado. Se o CLIENTE pedir a conferência ou enviar notas de outra empresa, o sistema deve responder 404, como se ela não existisse, sem gravar nada; se pedir a planilha dos produtos novos, o sistema deve recusar com 403 (quem analisa os produtos novos é o escritório, REQ-90). Se a empresa não tiver análise liberada, o sistema deve recusar o envio do CLIENTE sem gravar nada e dizer que o escritório precisa liberar a análise do cadastro antes. O envio pelo CLIENTE nunca muda produtos, análises nem decisões de enquadramento (INV-2).
- **REQ-116** Se a empresa do CLIENTE ainda não tiver notas gravadas, o portal deve explicar como enviar os XMLs do mês, sem mostrar contagens nem a frase de que está tudo certo.

### Conferência pelo assistente de IA (MCP)

- **REQ-117** Quando o assistente pedir a lista de ferramentas, o conector MCP deve incluir `conferencia_mensal`, para o contador e para o CLIENTE. Quando o contador chamar `conferencia_mensal` com o apelido de um cliente do escritório e uma competência, a ferramenta deve devolver o resumo dessa competência; se o assistente não informar a competência, a ferramenta deve devolver a competência gravada mais recente. A ferramenta deve devolver cada item fora do OK com a nota, o produto, a situação em palavras e o texto "o que fazer"; onde a competência tiver produtos novos, deve listá-los com código, descrição e NCM e, enquanto o dono do token for CLIENTE, avisar junto deles que o escritório vai analisá-los; onde os envios da competência tiverem arquivos não lidos, deve listá-los com o motivo. A ferramenta deve devolver as mesmas contagens e os mesmos itens fora do OK que a tela do contador mostra na competência (REQ-113). Enquanto o dono do token for CLIENTE, a ferramenta deve consultar a empresa dele, sem exigir o apelido, e reconhecer o apelido da própria empresa sem diferença de acento, de maiúsculas e de espaços nas pontas. Se o CLIENTE informar um apelido que não é o da empresa dele, a ferramenta deve responder "Você só consulta a sua empresa", a mesma frase exista ou não a empresa do apelido, sem indicar `listar_clientes` (REQ-99). Se o contador não informar um cliente do escritório, ou pedir um cliente de outro escritório, a ferramenta deve responder que o cliente não foi encontrado, com o mesmo texto de um apelido inexistente, e indicar `listar_clientes` (INV-1). A ferramenta só lê: não deve gravar notas, envios, produtos, análises nem decisões de enquadramento (INV-2); enviar as notas e baixar a planilha dos produtos novos continuam na tela e no portal.
- **REQ-118** Se a competência pedida não tiver notas gravadas, a ferramenta deve dizer que não há notas enviadas nessa competência e listar as competências gravadas da empresa, a mais recente primeiro. Se a empresa não tiver nenhuma nota gravada, a ferramenta deve dizer que ainda não há notas enviadas. Quando disser que não há notas, a ferramenta deve devolver só a mensagem e a lista de competências, sem contagens, itens fora do OK, produtos novos nem a indicação de que está tudo certo, nem zerados (REQ-116). A ferramenta não deve listar a competência "sem data" nem devolvê-la como a mais recente; onde a empresa tiver notas sem data de emissão, deve dizer quantas são e que o escritório precisa conferi-las, e nunca dizer que a empresa não tem notas. Se a competência não estiver no formato AAAA-MM, a ferramenta deve dizer o formato esperado e listar as competências gravadas da empresa, a mais recente primeiro.

## Requisito → teste

| Requisito | Testes (pytest) |
|---|---|
| REQ-01 | `test_lote.py::test_REQ01_*` |
| REQ-02 | `test_lote.py::test_REQ02_*` |
| REQ-03, REQ-04 | `test_lote.py::test_REQ03_REQ04_*`, `test_nfe.py` |
| REQ-05 | `test_lote.py::test_REQ05_*`, `test_enquadramento.py::test_descricao_vazia_para_o_fluxo`, `test_ncm_malformado_para_o_fluxo` |
| REQ-06 | `test_lote.py::test_REQ01_REQ06_*` |
| REQ-07 | `test_lote.py::test_REQ07_*` |
| REQ-08 | `test_lote.py::test_REQ08_REQ09_*`, `test_enquadramento.py::test_categoria_inesperada_vira_revisao`, `test_resposta_vazia_vira_revisao`, `test_revisao_humana_sempre_com_confianca_baixa` |
| REQ-09 | `test_lote.py::test_REQ08_REQ09_*` |
| REQ-10 | `test_lote.py::test_REQ10_*`, `test_enquadramento.py::test_integrada_sem_chave_e_ia_indisponivel`, `test_integrada_com_erro_de_rede` |
| REQ-11 | `test_lote.py::test_REQ11_*`, `test_tabela_oficial.py` (casos DIVERGE) |
| REQ-12 | `test_lote.py::test_REQ12_*` |
| REQ-13, REQ-14 | `test_lote.py::test_REQ13_REQ14_*`, `test_tabela_oficial.py` (casos ATENCAO) |
| REQ-15, REQ-16, REQ-19 | `test_lote.py::test_REQ15_REQ16_REQ19_*` |
| REQ-17 | `test_lote.py::test_REQ17_*` |
| REQ-20, REQ-21 | `test_lote.py::test_REQ20_*`, `test_lote.py::test_REQ21_*` |
| REQ-22 a REQ-25 | `test_lote.py::test_REQ22_*` a `test_REQ25_*` |
| REQ-26 a REQ-30 | `test_precos.py::test_REQ26_*` a `test_REQ30_*` |
| REQ-31 a REQ-33 | `test_cenarios.py::test_REQ31_*` a `test_REQ33_*` |
| REQ-34 a REQ-38 | `test_banco.py::test_REQ34_*` a `test_REQ38_*` |
| REQ-39, REQ-40 | `test_lote.py::test_REQ39_*`, `test_banco.py::test_REQ40_*` |
| REQ-41 a REQ-43 | `test_banco.py::test_REQ41_*` a `test_REQ43_*` |
| REQ-44 a REQ-47 | `test_omie.py::test_REQ44_*` a `test_REQ47_*` |
| REQ-48 | `test_banco.py::test_REQ48_*` |
| REQ-49 a REQ-54 | `test_credito.py::test_REQ49_*` a `test_REQ54_*` |
| REQ-55 | `test_lote.py::test_REQ55_*` |
| REQ-56 a REQ-59 | `test_lote.py::test_REQ56_*` a `test_REQ59_*` |
| REQ-60 | `test_banco.py::test_REQ60_*` |
| REQ-61 a REQ-64 | `test_banco.py::test_REQ61_*` a `test_REQ64_*` |
| REQ-65 | `test_lote.py::test_REQ65_*` |
| REQ-66 a REQ-68 | `test_relatorio.py::test_REQ66_*` a `test_REQ68_*` |
| REQ-69 | `test_erp.py::test_REQ69_*`, `test_banco.py::test_REQ69_*` |
| REQ-70 a REQ-75 | `test_integracoes.py::test_REQ70_*` a `test_REQ75_*` |
| REQ-76 | `test_omie_demo.py::test_REQ76_*` |
| REQ-77 | `test_cclasstrib.py::test_REQ77_*` |
| REQ-78 a REQ-82 | `test_jev.py::test_REQ78_*` a `test_REQ82_*`, `test_lote.py::test_REQ79_*`, `test_lote.py::test_REQ82_*` |
| REQ-83 | `test_jev.py::test_REQ83_*` |
| REQ-84 | `test_banco.py::test_REQ84_*` |
| REQ-85 a REQ-87, REQ-91 a REQ-94 | `test_acesso.py::test_REQ85_*` a `test_REQ94_*` |
| REQ-86 a REQ-93, REQ-95 | `test_api_acesso.py::test_REQ86_*` a `test_REQ95_*` |
| REQ-96, REQ-97 | `test_api_acesso.py::test_REQ96_*`, `test_REQ97_*` (a tela foi conferida no navegador) |
| REQ-98, REQ-99 | `test_mcp.py::test_REQ98_*`, `test_REQ99_*` |
| REQ-100, REQ-101 | `test_nfe.py::test_REQ100_*`, `test_nfe.py::test_REQ101_*` |
| REQ-102 a REQ-108 | `test_conferencia_mensal.py::test_REQ102_*` a `test_REQ108_*`; os erros plantados no exemplo do mês em `test_conferencia_mensal.py::test_REQ103_REQ104_REQ105_exemplo_*` |
| REQ-109 a REQ-113, REQ-119 | `test_conferencia_historico.py::test_REQ109_*` a `test_REQ113_*`, `test_api_conferencia.py::test_REQ109_*` a `test_REQ119_*`; escopo de acesso em `test_api_conferencia.py::test_INV1_*` |
| REQ-114 | `test_api_conferencia.py::test_REQ114_*` (a seção existe na página; a tela é conferida no navegador) |
| REQ-109 (limite de 100 MB por envio) | `test_api_conferencia.py::test_REQ109_envio_acima_de_100_mb_*` (contador e CLIENTE, recusa durante o recebimento) |
| REQ-115, REQ-116 | `test_api_conferencia.py::test_REQ115_*`, `test_REQ116_*`; escopo e enquadramento intocado em `test_api_conferencia.py::test_INV1_*`, `test_INV2_*` (o portal é conferido no navegador) |
| REQ-117, REQ-118 | `test_mcp_conferencia.py::test_REQ117_*`, `test_REQ118_*`; escopo de acesso e só leitura em `test_mcp_conferencia.py::test_INV1_*`, `test_INV2_*` |
| REQ-18 | `test_lote.py::test_REQ18_*` (contagem de pendentes; o botão desabilitado foi conferido na tela) |

## Teste de mutação

O `mutmut` (configurado em `setup.cfg`) altera o código de propósito, um "mutante" por vez, e roda os testes. Mutante que sobrevive aponta um teste fraco ou um caso que ninguém escreveu. Rodar e ver o resultado:

```bash
.venv/bin/mutmut run
.venv/bin/mutmut results
```
