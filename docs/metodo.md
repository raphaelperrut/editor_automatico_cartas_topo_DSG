# Como o editor trabalha

## Etapas

| Etapa | Método | Onde está |
|---|---|---|
| Conversão | Leva os vetores da EDGV 3.0 (shapefiles ou GeoPackage do generalizador) para um GeoPackage na EDGV Topo 1.4, em UTM, com os mapeamentos oficiais do repositório `modelagens`. Classe sem correspondência vai para o relatório | `motor/converter_edgv.py` |
| Enquadramento | Usa o INOM gravado pelo generalizador ou, sem ele, a menor folha em que os vetores cabem | `editar_carta.py` |
| Atributos que faltam | Preenche o que a Topo 1.4 exige e o shapefile não traz. Só mexe em valor vazio ou 9999, e o relatório conta cada um. A população das cidades nunca é gravada: o valor suposto fica só no estilo da carta | `motor/completar.py` |
| Edição | Executa em sequência os algoritmos do Ferramentas de Edição: grade, orientação das curvas, identificador de rodovia, torres, símbolos de vegetação e de área, cotas das curvas mestras e outros. Em 1:50.000 e 1:100.000, retira números de rodovia repetidos e pontos de mudança entre ruas. Passo que falha não interrompe os demais e aparece no relatório | `motor/preparar.py` |
| Texto dos nomes | Abrevia e troca por sigla segundo regras editáveis | `motor/textos.py`, `motor/regras_rotulo.json` |
| Escolha dos nomes | Regressão logística estima se o nome iria para a carta, pelo tipo da feição, pelo tamanho do nome e pela vizinhança | `motor/pesos_selecao.json` |
| Posição dos nomes | Gera posições em volta de cada feição e dá nota pelo que fica embaixo do texto (edificação, via, água, curva), pela distância e pelo lado. Descarta as posições que cobrem símbolo, rio ou linha de energia, lidos do desenho da própria carta, e as que passam da distância máxima. Nome sem posição livre é omitido e listado | `motor/posicao.py`, `motor/rotular.py`, `motor/obstaculos.py`, `motor/pesos_posicao.json`, `motor/limites.json` |
| Números da quadrícula | Cada número no meio da folha corre até 11 mm sobre a própria linha, para o trecho com menos símbolos. A edificação genérica que sobrar embaixo recebe `visivel` = 2 e não é desenhada | `motor/grade.py` |
| Símbolo sobre símbolo | Mede o desenho real de cada símbolo pontual. Quando dois se tocam, retira a edificação comum sem nome, a marca de torre e a repetição, e desloca o de menor importância até 1,5 mm, de preferência sem atravessar rua. Sem lugar, omite (`visivel` = 2) e lista no relatório | `motor/simbolos.py`, `motor/limites.json` |
| Nome de rio | Separa o corpo do rio principal dos braços, pelo polígono com nome ou pela largura da água, e escreve o nome do afluente só no braço dele, entre as duas margens, com letra de 14 a 7 pontos | `motor/rotular.py` |
| Nome único | Pedaços de ponte, pista, praia ou ilha com o mesmo nome, ou encostados em que um nome contém o outro, contam como uma feição. Fica o nome mais completo, no pedaço maior | `motor/rotular.py` |
| Letra | Compara a largura com que o QGIS desenha cada estilo com a do arquivo da fonte. Se for outra, como acontecia no Windows, troca pela certa e avisa | `motor/letras.py` |
| Obras em ponto | Ponte, bueiro, vau, barragem, aterro e corte recebidos como ponto viram uma linha curta, do tamanho do símbolo, orientada pela via ou pela drenagem | `motor/obras_ponto.py` |
| Equidistância | Confere a da escala com as cotas das curvas, usa a que os vetores permitem e marca as curvas mestras a partir dela | `motor/curvas.py` |
| Avisos | Lista o que ficou fora da carta e as feições que saem em vermelho por falta de atributo | `motor/avisos.py` |
| Pontes | O símbolo passa a ser um trecho da própria via, com a largura dela, e o corte ou aterro para onde a ponte começa. Em 1:50.000 e 1:100.000, a ponte curta tem pelo menos 1,5 mm | `motor/pontes.py` |
| Correção dirigida | Muda só o que foi pedido em uma carta já editada, direto no GeoPackage, e guarda o valor de antes e o de depois. Se uma correção da lista falhar, nenhuma é gravada. Depois do redesenho, compara a imagem nova com a anterior e lista o que mudou fora dos pontos corrigidos | `motor/correcoes.py`, `agente.py`, `servidor_mcp.py` |
| Montagem e desenho | Aplica os estilos e a folha modelo oficiais. O texto recorta as linhas de baixo com um contorno de 0,2 mm | `motor/montar.py` |

O diagrama de elevação da margem usa um modelo de elevação interpolado das curvas e dos pontos cotados da própria folha.

## Limites de deslocamento

A ET-RDG (EB80-N-72.006) manda deslocar para manter a leitura, evitar deslocar hidrografia, deixar 0,2 mm entre símbolos e pôr o nome a 0,5 mm da feição. Ela não traz um deslocamento máximo por escala. Os valores usados aqui, de 4,0 mm em 1:25.000, 3,0 mm em 1:50.000 e 2,5 mm em 1:100.000, são uma escolha deste projeto e ficam em `motor/limites.json`. O limite de 1,5 mm para separar um símbolo de outro também é escolha do projeto: a norma manda separar, mas não diz até quanto. Pontos cotados não são deslocados.

A seta de corrente fica só junto à borda da folha, do lado de dentro. A ET-RDG prevê também a repetição ao longo do rio, que não é feita, por decisão do projeto.

Até a 0.4.3, parte dos nomes de duas e três linhas ficava a 6 ou 10 mm do símbolo, além desses limites. A 0.5.0 corrigiu o defeito, e por isso alguns nomes a mais ficam sem lugar.

## Treino

Oito folhas da MI 1644 (região de Palmas/TO), com os vetores e a carta final editada:

- **Treino:** 1-NO, 1-NE, 1-SE, 3-NO e 3-SE.
- **Validação:** 1-SO, 3-NE e 3-SO. Na versão 0.1, foram geradas com as regras já congeladas.

As abreviações saíram da comparação entre o nome no vetor e o texto impresso. Os pesos de posição foram ajustados para reproduzir as escolhas dos editores (logit condicional).

## Validação

Medidas da versão 0.7.0. As regras de não sobreposição foram escritas depois de ver estas folhas: a tabela mostra que a presença de nomes se manteve ou melhorou, mas não é um teste cego. Na 0.1, com as regras ainda sem vê-las, os presentes eram 102, 142 e 9.

| Folha | Área com a mesma cor | Nomes conferidos | Presentes | Texto igual, entre os presentes |
|---|---|---|---|---|
| 1-SO | 97,0% | 121 | 101 (83%) | 90 (89%) |
| 3-NE | 95,5% | 175 | 152 (87%) | 110 (72%) |
| 3-SO | 99,2% | 11 | 11 (100%) | 11 (100%) |

- **Área com a mesma cor:** quadros de 1 mm de lado, dentro da moldura, cuja cor média difere menos de 10 unidades (Lab).
- **Nomes conferidos:** os que puderam ser lidos na carta final. Nomes de rio e de córrego e nomes cortados ficaram fora da medida.
- **Posição:** a mediana difere de 5 a 8 mm da escolhida pelo editor humano.

As cartas foram geradas a 300 dpi.

Ainda na versão 0.1, depois de ver as folhas de validação, quatro defeitos foram corrigidos: nome repetido em pista de vários trechos, nome da área de proteção sobre a cidade, número de rodovia sumido e a sigla CMEI para "Ensino Infantil". A nova medida quase não mudou (102, 143 e 9 presentes). Essas correções ainda não foram testadas em folha inédita, e as três folhas já não servem como teste cego: uma nova avaliação precisa de folhas que o editor nunca viu.

## Escalas 1:50.000 e 1:100.000

Rodaram as duas folhas 1:50.000 de Palmas (MI 1644-1 e 1644-3) e a metade oeste da 1:100.000 (MI 1644), geradas pelo generalizador. Não há carta final nessas escalas para comparar, e a escolha e a posição dos nomes usam o que foi aprendido em 1:25.000.

| Folha | Nomes colocados | Sem lugar livre | Omitidos pela seleção | Repetições eliminadas |
|---|---|---|---|---|
| MI 1644-1, 1:50.000 | 383 | 146 | 356 | 62 |
| MI 1644-3, 1:50.000 | 259 | 120 | 77 | 15 |
| MI 1644, metade oeste, 1:100.000 | 272 | 133 | 570 | 28 |

Vetores de entrada: generalizador 0.7.1. Nenhum nome cobre outro nome, rio ou linha de energia. Na MI 1644-3, uma cota encosta em um símbolo; na 1:100.000, uma cota encosta em um símbolo e outra em um texto fixo, e o Ribeirão Taquaruçu Grande ficou sem nome, por falta de lugar.

Obras que chegaram como ponto e saem na carta:

| Folha | Pontes | Bueiros | Vaus | Barragens | Aterros | Cortes | Fora, sem a via |
|---|---|---|---|---|---|---|---|
| MI 1644-1, 1:50.000 | 26 | 81 | 2 | 0 | 4 | 0 | 0 |
| MI 1644-3, 1:50.000 | 11 | 64 | 5 | 0 | 0 | 0 | 2 |
| MI 1644, metade oeste, 1:100.000 | 48 | 130 | 6 | 15 | 3 | 1 | 12 |

## QGIS 4

O código de terceiros foi escrito para o QGIS 3 e continua sem alteração. O módulo `motor/qt6.py` faz a adaptação ao Qt 6. As tabelas da margem, em HTML na folha modelo, não são mais desenhadas pelo QGIS 4 e são refeitas em SVG por `motor/quadros.py`.

## Diferenças em relação ao Ferramentas de Edição

- As máscaras de texto e as tabelas HTML da folha modelo não funcionam como o plugin espera no QGIS 3.34. O motor contorna as duas coisas sem alterar o plugin.
- O estilo oficial da Topo 1.4 não tem regra para corte. O motor desenha corte e aterro com medidas lidas nas cartas de treino.
- O número de ponto cotado e de rodovia não some quando falta lugar livre: fica no ponto menos ruim.
