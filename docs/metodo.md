# Como o editor trabalha

## Etapas

| Etapa | Método | Onde está |
|---|---|---|
| Conversão | Leva os vetores da EDGV 3.0 (shapefiles ou GeoPackage do generalizador) para um GeoPackage na EDGV Topo 1.4, em UTM, com os mapeamentos oficiais do repositório `modelagens`. Classe sem correspondência vai para o relatório | `motor/converter_edgv.py` |
| Enquadramento | Usa o INOM gravado pelo generalizador ou, sem ele, a menor folha em que os vetores cabem | `editar_carta.py` |
| Atributos que faltam | Preenche o que a Topo 1.4 exige e o shapefile não traz. Só mexe em valor vazio ou 9999 | `motor/completar.py` |
| Edição | Executa em sequência os algoritmos do Ferramentas de Edição: grade, orientação das curvas, identificador de rodovia, torres, símbolos de vegetação e de área, cotas das curvas mestras e outros. Em 1:50.000 e 1:100.000, retira números de rodovia repetidos e pontos de mudança entre ruas. Passo que falha não interrompe os demais e aparece no relatório | `motor/preparar.py` |
| Texto dos nomes | Abrevia e troca por sigla segundo regras editáveis | `motor/textos.py`, `motor/regras_rotulo.json` |
| Escolha dos nomes | Regressão logística estima se o nome iria para a carta, pelo tipo da feição, pelo tamanho do nome e pela vizinhança | `motor/pesos_selecao.json` |
| Posição dos nomes | Gera posições em volta de cada feição e dá nota pelo que fica embaixo do texto (edificação, via, água, curva), pela distância e pelo lado. Depois resolve as sobreposições entre nomes | `motor/posicao.py`, `motor/rotular.py`, `motor/pesos_posicao.json` |
| Montagem e desenho | Aplica os estilos e a folha modelo oficiais. O texto recorta as linhas de baixo com um contorno de 0,2 mm | `motor/montar.py` |

O diagrama de elevação da margem usa um modelo de elevação interpolado das curvas e dos pontos cotados da própria folha.

## Treino

Oito folhas da MI 1644 (região de Palmas/TO), com os vetores e a carta final editada:

- **Treino:** 1-NO, 1-NE, 1-SE, 3-NO e 3-SE.
- **Validação:** 1-SO, 3-NE e 3-SO, geradas com as regras já congeladas.

As abreviações saíram da comparação entre o nome no vetor e o texto impresso. Os pesos de posição foram ajustados para reproduzir as escolhas dos editores (logit condicional).

## Validação

| Folha | Área com a mesma cor | Nomes conferidos | Presentes | Texto igual, entre os presentes |
|---|---|---|---|---|
| 1-SO | 97,1% | 121 | 102 (84%) | 90 (88%) |
| 3-NE | 95,6% | 175 | 142 (81%) | 99 (70%) |
| 3-SO | 99,3% | 11 | 9 (82%) | 9 (100%) |

- **Área com a mesma cor:** quadros de 1 mm de lado, dentro da moldura, cuja cor média difere menos de 10 unidades (Lab).
- **Nomes conferidos:** os que puderam ser lidos na carta final. Nomes de rio e de córrego e nomes cortados ficaram fora da medida.
- **Presentes:** praias, pontes e pistas contaram como ausentes, porque a medida só olha os nomes posicionados por este motor.
- **Posição:** a mediana difere de 5 a 8 mm da escolhida pelo editor humano.

Estas medidas foram feitas na versão 0.1, com as cartas a 300 dpi.

Depois de ver as folhas de validação, quatro defeitos foram corrigidos: nome repetido em pista de vários trechos, nome da área de proteção sobre a cidade, número de rodovia sumido e a sigla CMEI para "Ensino Infantil". A nova medida quase não mudou (102, 143 e 9 presentes). Essas correções ainda não foram testadas em folha inédita, e as três folhas já não servem como teste cego: uma nova avaliação precisa de folhas que o editor nunca viu.

## Escalas 1:50.000 e 1:100.000

Rodaram as duas folhas 1:50.000 de Palmas (MI 1644-1 e 1644-3) e a metade oeste da 1:100.000 (MI 1644), geradas pelo generalizador. Não há carta final nessas escalas para comparar, e a escolha e a posição dos nomes usam o que foi aprendido em 1:25.000.

## QGIS 4

O código de terceiros foi escrito para o QGIS 3 e continua sem alteração. O módulo `motor/qt6.py` faz a adaptação ao Qt 6. As tabelas da margem, em HTML na folha modelo, não são mais desenhadas pelo QGIS 4 e são refeitas em SVG por `motor/quadros.py`.

## Diferenças em relação ao Ferramentas de Edição

- As máscaras de texto e as tabelas HTML da folha modelo não funcionam como o plugin espera no QGIS 3.34. O motor contorna as duas coisas sem alterar o plugin.
- O estilo oficial da Topo 1.4 não tem regra para corte. O motor desenha corte e aterro com medidas lidas nas cartas de treino.
- O número de ponto cotado e de rodovia não some quando falta lugar livre: aparece encostado em outro símbolo.
