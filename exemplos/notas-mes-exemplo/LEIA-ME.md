# Notas de um mês: exemplo para a conferência mensal

Tudo aqui é **fictício**. Nenhum XML é documento fiscal válido.

- Emitente: "Distribuidora fictícia (exemplo)", CNPJ `00000000000100` (só zeros).
- Destinatário das NF-e: "Mercado fictício (exemplo)", CNPJ `00000000000200`. A NFC-e não tem destinatário.
- Competência: novembro de 2026 (`2026-11`).
- Os produtos são os do cadastro `exemplos/cadastro-distribuidora-ficticia.csv`, mais um produto novo.
- O grupo `IBSCBS` de cada item segue o leiaute da NT 2025.002 (pacote de schemas PL_010):
  `CST`, `cClassTrib` e `gIBSCBS` com `vBC`, `gIBSUF`, `gIBSMun`, `vIBS` e `gCBS`.
  As alíquotas são as de teste de 2026 (CBS 0,9%, IBS estadual 0,1%, IBS municipal 0%).

## Arquivos

| Arquivo | O que é |
|---|---|
| `enquadramento-aprovado.csv` | Enquadramento aprovado da empresa, no formato da planilha que o Copiloto exporta (`exportar_csv`). Tem os produtos 1001 a 1030 do cadastro. Os de 1031 a 1034 (cadastro com problema) ficaram de fora. |
| `nfe-101.xml` | NF-e 101. Arroz, óleo e shampoo. Tudo certo. |
| `nfe-102.xml` | NF-e 102. Leite e sabonete. |
| `nfe-103.xml` | NF-e 103. Ovos e refrigerante. |
| `nfe-104.xml` | NF-e 104. Creme dental e biscoito. |
| `nfce-105.xml` | NFC-e 105 (modelo 65). Granola e açúcar. |
| `nfe-106.xml` | NF-e 106. Granola, fralda e água mineral. |

## Erros plantados

| Nota | Item | Produto | O que está errado | Situação esperada |
|---|---|---|---|---|
| 102 | 1 | 1003 Leite UHT | Saiu com cClassTrib `200034` (redução de 60%). O aprovado é `200003` (alíquota zero). | `CCLASSTRIB_DIVERGENTE` |
| 103 | 1 | 1015 Ovos | O item não tem o grupo `IBSCBS`. | `CCLASSTRIB_AUSENTE` |
| 104 | 1 | 1010 Creme dental | Saiu com cClassTrib `200099`, que não existe na tabela oficial. | `CODIGO_INEXISTENTE` |
| 105 e 106 | 1 | 1035 Granola com castanhas | Produto novo, que não está no enquadramento aprovado. Aparece em duas notas, mas entra uma vez só na lista de produtos novos. | `PRODUTO_SEM_ENQUADRAMENTO` |

Há também um caso que **não** é erro. Na NFC-e 105, o item 2 tem o código `AC-5` e a descrição "Açúcar Cristal 5kg", com acento e letras minúsculas. O código não está no enquadramento, mas o NCM e a descrição sem acento batem com o produto 1005 (`ACUCAR CRISTAL 5KG`). A conferência casa os dois e marca OK.

Resultado esperado do mês: 6 notas e 14 itens. São 9 itens OK, 1 divergente, 1 ausente, 1 inexistente e 2 sem enquadramento. A lista de produtos novos tem 1 produto.

O teste `tests/test_conferencia_mensal.py::test_REQ103_REQ104_REQ105_exemplo_acha_todos_os_erros_plantados` confere tudo isso.
