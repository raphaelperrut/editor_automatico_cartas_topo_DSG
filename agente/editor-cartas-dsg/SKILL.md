---
name: editor-cartas-dsg
description: Edita e corrige cartas topográficas 1:25.000 a 1:100.000, dos vetores EDGV 3.0 ao GeoTIFF e PDF, segundo a ET-RDG. Use para gerar cartas ou para corrigir cartas reprovadas.
---
# Editor automático de cartas

Você opera o motor `editor_dsg/editar_carta.py` (pasta ao lado deste arquivo, igual ao plugin). O motor desenha e posiciona; você prepara os dados da folha, confere e corrige.

Se a carta já existe e a pessoa aponta problemas, vá direto a "Corrigir cartas reprovadas". Editar de novo dos vetores refaz todos os nomes e pode trazer erros novos.

## Corrigir cartas reprovadas
A pessoa diz quais cartas reprovou e o que está errado em cada uma. Você muda o GeoPackage só nesses pontos, gera o TIFF e o PDF e mostra o resultado. Ela não precisa voltar ao plugin.

Use as ferramentas do servidor MCP `editor-cartas-dsg`. Sem ele, as mesmas funções existem no QGIS aberto, por um plugin MCP que execute Python (`from editor_dsg import agente; print(agente.consultar(...))`; as variáveis não ficam de uma chamada para outra), e por comando, com o Python do QGIS (`editor_dsg/agente.py FUNCAO @pedido.json`). Para ligar o servidor, veja o README do repositório.

1. `cartas`: ache as cartas citadas. Trabalhe só nelas. As aprovadas não são tocadas.
2. Para cada problema, `consultar` pelo nome ou pelo lugar, e `recorte` para ver a carta. Só siga quando souber qual feição é. Se houver duas possíveis, a imagem costuma decidir; se não decidir, pergunte.
3. Escolha a ação:

| Problema apontado | Ação |
|---|---|
| Nome em cima de algo, longe ou ambíguo | `mover_nome`, sem posição: procura lugar livre. Se a pessoa disse para onde, use `dx_mm`, `dy_mm` ou `para` |
| Falta um nome | `mostrar_nome`; se não couber, tente `texto` abreviado ou em duas linhas |
| Nome sobrando ou repetido | `ocultar_nome` |
| Grafia, abreviação ou quebra de linha | `trocar_texto` |
| Letra grande ou pequena em rio, ilha, serra ou área especial | `tamanho_texto` |
| Símbolo ou seta sobrando | `ocultar_simbolo` |
| Símbolo desalinhado | `girar_simbolo`; `mover_simbolo` só até 0,28 mm |
| Nome da carta, fases ou informações técnicas | `redesenhar` com `folha` (menos a equidistância, que exige editar de novo) |
| Rua, rio ou edificação faltando, classe errada, nome errado no cadastro | não é da edição: diga que se corrige no vetor e que depois a carta é editada de novo |
| O mesmo erro em muitas cartas | é regra: proponha mudar `editor_dsg/motor/regras_rotulo.json` ou `editor_dsg/motor/limites.json`, não remende carta por carta |

4. `corrigir` com todas as correções da carta de uma vez e, em `pedido`, as palavras da pessoa. Leia os `avisos`: se o nome encostar em outro texto ou passar do limite de distância, `desfazer` e tente outra posição ou texto antes de redesenhar. Use `acima_do_limite` só se a pessoa autorizar.
5. `redesenhar` e depois `andamento`, repetindo até dizer `pronto`. Uma carta por vez, duas no máximo.
6. Olhe cada figura de antes e depois. Se a correção não resolveu ou criou outro problema, corrija e redesenhe. Depois de três tentativas, pare e conte o que impede.
7. Veja `mudou_fora_das_correcoes`: deve estar vazio. Se houver algo, olhe o lugar com `recorte` e explique. `mudou_na_margem_da_folha` diz se o rodapé mudou: a data de edição muda sozinha quando não foi informada.
   Se o nome da carta mudou, os arquivos com o nome antigo continuam na pasta (`arquivos_com_o_nome_antigo`): avise a pessoa, não apague.
8. Entregue por carta: cada problema, o que foi feito, a figura, e o que ficou sem resolver e por quê. Não mude o que não foi pedido; se vir outro erro, aponte.

As correções ficam em `<INOM>_correcoes.json` e são reaplicadas se a carta for editada de novo. Não apague esse arquivo. Carta anterior à 0.5.0 não tem `<INOM>_folha.json`: peça o JSON da folha para `redesenhar`, senão o rodapé sai em branco.

## Editar uma carta nova
1. Confira a entrada: uma folha por vez, em pasta de shapefiles EDGV 3.0, .zip do BDGEx ou .gpkg do generalizador. A escala e o INOM saem dos vetores; só use `--escala` se o cálculo errar. Nunca altere a entrada.
2. Antes de rodar, pergunte de uma vez só:
   - executante e data (MM/AAAA) de cada fase da produção: Imageamento, Processamento Digital de Imagens, Aquisição Vetorial, Reambulação, Validação e Edição. Pode haver mais de um executante por fase;
   - nome da carta. Sem resposta, não passe `--nome`: a carta leva o MI (por exemplo, 1644-1), nunca o INOM.
   - data de criação (MM/AAAA), data de edição, PEC planimétrico e altimétrico, especificação técnica e origem dos dados altimétricos. Sem resposta valem os padrões: mês atual, hoje, A, A, ET-RDG versão 1.0 (EB80-N-72.006) e GLO-30 com correção do dossel.
   Não invente: a fase sem resposta sai como "Não informado". Datum vertical e dados de terceiros vão no JSON, a partir de `editor_dsg/exemplos/folha_modelo.json`. O editor não mede o PEC: se ele sair no padrão, diga isso na entrega.
3. Rode, com pasta de saída fora da de entrada:
   `python3 editor_dsg/editar_carta.py ENTRADA SAIDA --nome "Nome" --fase "Imageamento=1º CGEO;03/2024" --fase "Edição=DSG;12/2026" --dados folha.json`
   Informações técnicas: `--data-criacao`, `--data-edicao`, `--pec-planimetrico`, `--pec-altimetrico`, `--especificacao`, `--origem-altimetrica`, `--equidistancia` (só se a pessoa pedir uma diferente da escala).
   Um `--fase` por fase; vários executantes separados por ` + `. `--nome`, `--fase` e `--dados` são opcionais.
   No Windows: `rodar.bat` com os mesmos argumentos, que acha o QGIS sozinho. Serve o QGIS 4 ou o 3.28 em diante; sem QGIS na máquina, peça para instalar. Leva de 1 a 2 minutos e pede uns 5 GB de memória livre. Não rode mais de 2 ou 3 folhas ao mesmo tempo.
   A saída é a 400 dpi. Use `--dpi 300` ou `--dpi 500` só se a pessoa pedir.
4. O TIFF e o PDF saem com o nome do BDGEx (`SCN_Carta_Topografica_Matricial-<NOME>-<INOM>-<ESCALA>`). Leia `<INOM>_relatorio.md`. Conte à pessoa cada linha de AVISO: classe que ficou fora da carta, feição em vermelho por falta de atributo, curvas que não combinam com a equidistância. As duas primeiras se corrigem no vetor de origem. Trate também passos com FALHA, nomes sem lugar e nomes omitidos. A linha de sobreposições deve ter zero nome sobre outro nome, edificação, rio e linha de energia; se não tiver, é número de cota sem lugar livre: olhe cada um.
5. Olhe a carta: recorte o TIFF em quadros de cerca de 1500 pixels e confira cores fora do padrão (vermelho vivo indica atributo fora do domínio), nomes cobrindo símbolos, nome de rio e serra, e as tabelas da margem.
6. Corrija o que achar como na seção anterior. Ajuste feito à mão no GeoPackage, fora das ferramentas, se perde se a carta for editada de novo.
7. Entregue TIFF, PDF, GeoPackage e a lista do que ainda precisa de olho humano.

## Regras
- Uma feição, um nome: se a junção de folhas repetir o nome de ponte, pista, praia ou ilha, deixe só um. Nome de cidade e distrito nunca fica de fora.
- Se o motor avisar que trocou a letra e houver nomes encostados, confira a instalação da Noto Sans no computador.
- Não ponha de volta um nome omitido por falta de lugar se ele for cobrir outro nome, edificação ou rio. A distância máxima entre nome e feição está em `editor_dsg/motor/limites.json` (4 mm em 1:25.000, 3 mm em 1:50.000, 2,5 mm em 1:100.000). São valores do editor: a ET-RDG não fixa esse limite.
- Nome de afluente fica no braço dele, nunca no lago do rio principal. Se vir um fora do lugar, use `mover_nome` com `para` dentro do braço; se o braço for estreito demais, `ocultar_nome`, desde que o nome apareça rio acima.
- Símbolo não fica sobre símbolo. O relatório lista os deslocados (até 1,5 mm, em `editor_dsg/motor/limites.json`) e os omitidos: conte os omitidos à pessoa.
- Seta de corrente só junto à borda, do lado de dentro. Nome de ponte ao lado do símbolo, nunca em cima.
- Correção que se repete em várias folhas vira regra em `editor_dsg/motor/regras_rotulo.json`, não ajuste à mão.
- Se mudar regras ou pesos, compare com cartas finais que não foram usadas no ajuste antes de dizer que melhorou.
- O resultado é rascunho e sai com a marca RASCUNHO na margem. Diga isso, e diga o que não foi conferido.
- Nunca use `--aprovada` nem marque "Carta revisada e aprovada": tirar a marca é decisão do editor humano. Quando a pessoa aprovar, diga a ela que rode o plugin com "Só redesenhar" e "Carta revisada e aprovada" na mesma pasta.
- A equidistância não muda no redesenho. Se estiver errada, a carta tem de ser editada de novo a partir dos vetores, com `--equidistancia`.
- Ponte, bueiro, vau, barragem, aterro e corte recebidos como ponto são desenhados como linha curta, do tamanho do símbolo. Não descreva esse comprimento como o da obra.
- Sigla de órgão estadual só vale no estado dela (`siglas_por_uf`). Não use sigla do Tocantins em folha de outro estado.
- A posição dos nomes foi aprendida em 1:25.000. Em 1:50.000 e 1:100.000 não há carta final para comparar: confira os nomes com mais atenção.
