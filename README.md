# Editor automático de cartas topográficas (EDGV 3.0)

Transforma os vetores de uma folha 1:25.000, 1:50.000 ou 1:100.000 na carta editada, com simbologia, nomes, moldura e legenda segundo a ET-RDG, em GeoTIFF e PDF. Funciona como plugin do QGIS ou operado por um agente de IA. Nunca altera os dados de entrada.

> **Protótipo, versão 0.7.0.** A carta gerada é um rascunho e precisa da revisão de um editor antes de virar produto. Este é um projeto em desenvolvimento, não um produto oficial da DSG.

## Como funciona

1. Converte os vetores da EDGV 3.0 para a EDGV Topo 1.4, com os mapeamentos oficiais da DSG.
2. Aplica os algoritmos e os estilos oficiais do plugin [Ferramentas de Edição](https://github.com/dsgoficial/ferramentas_edicao).
3. Escolhe quais nomes entram, abrevia e procura o melhor lugar para cada um, com regras aprendidas em cartas já editadas. Nome que só caberia em cima de outro nome, de símbolo ou de rio é omitido e vai para o relatório.
4. Monta a folha com moldura, grade, legenda e tabelas, e exporta o GeoTIFF e o PDF.

A IA não desenha nada: quem desenha é o motor, com regras que podem ser lidas e alteradas. O método está detalhado em [`docs/metodo.md`](docs/metodo.md).

## Requisitos

- QGIS 4, ou QGIS 3.28 ou mais novo. Testado no 4.2.3 e no 3.34 em Linux. **No Windows,** a versão 0.4.1 rodou, mas com a letra errada em parte dos nomes; a correção feita na 0.4.2 ainda não foi confirmada nele, e nenhuma versão da 0.5.0 em diante rodou nele.
- Vetores de uma folha na EDGV 3.0: pasta com os shapefiles, `.zip` do BDGEx ou a saída do [generalizador de cartas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG) (pasta ou `.gpkg`).
- Cerca de 5 GB de memória livre por folha.

O Ferramentas de Edição, a parte necessária do DSGTools e as fontes já vêm no pacote.

## Plugin do QGIS

### Instalar

1. Baixe `editor_dsg.zip` na [versão mais recente](https://github.com/raphaelperrut/editor_automatico_cartas_topo_DSG/releases/latest), ou [gere o arquivo a partir do código](#gerar-os-pacotes-a-partir-do-código). Não use o "Source code" nem o **Code > Download ZIP**, que não servem para instalar.
2. No QGIS, abra **Complementos > Gerenciar e instalar complementos > Instalar a partir do ZIP** e escolha esse arquivo.

### Usar

1. Abra **Vetor > Editor de Cartas DSG > Editar carta...**. A ferramenta também está na Caixa de Ferramentas de Processamento, onde é possível rodar várias folhas em lote.
2. Informe a pasta ou o arquivo (`.zip` ou `.gpkg`) da folha e a pasta de saída.
3. Preencha o nome da carta. Vazio, a carta leva o MI da folha, como 1644-1.
4. Preencha as fases da produção: Imageamento, Processamento Digital de Imagens, Aquisição Vetorial, Reambulação, Validação e Edição. Escreva executante e data, como em `1º CGEO;03/2024`, e separe vários executantes com `+`. Fase vazia sai como "Não informado".
5. Confira as informações técnicas, que já vêm com o [texto padrão](#informações-técnicas), e troque o que for diferente.
6. Em **Resolução de saída**, escolha 400 dpi (padrão), 300 ou 500.
7. Leia o relatório na pasta de saída e revise a carta, que sai com a marca RASCUNHO.
8. Aprovada a carta, [gere a versão final](#rascunho-e-versão-final).

A escala e o enquadramento (INOM) são calculados pelos vetores. Se a escala sair errada, escolha-a em **Escala da carta**.

Para rodar de novo na mesma pasta de saída, tire antes do projeto as camadas geradas: o Windows não deixa regravar arquivo aberto.

### Informações técnicas

| Campo | Opção no comando | Texto padrão |
|---|---|---|
| Data de criação | `--data-criacao` | mês atual |
| Data de edição | `--data-edicao` | dia de hoje |
| PEC planimétrico | `--pec-planimetrico` | A |
| PEC altimétrico | `--pec-altimetrico` | A |
| Especificação técnica de representação | `--especificacao` | Norma da Especificação Técnica para Representação de Dados Geoespaciais versão 1.0 (EB80-N-72.006) |
| Origem dos dados altimétricos | `--origem-altimetrica` | GLO-30 com correção do efeito do dossel vegetativo |
| Equidistância das curvas | `--equidistancia` | a da escala (10, 20 ou 40 m), conferida com as curvas |

**O editor não mede o PEC:** "A" é só o texto padrão. O relatório diz quais itens saíram no padrão; confirme cada um antes de publicar a carta.

**Equidistância:** se as curvas dos vetores forem mais espaçadas que a da escala, a carta usa a que existe e avisa. Se você pedir uma que as curvas não permitem, o editor para e explica. Ela não muda no redesenho: para trocar, edite de novo a partir dos vetores.

### Arquivo JSON (opcional)

O datum vertical e os dados de terceiros não têm campo na tela e vão num arquivo JSON, que também pode trazer os demais itens. O que for alterado na tela vale mais que o JSON. Copie [`folha_modelo.json`](plugin/editor_dsg/exemplos/folha_modelo.json) e preencha. Dois campos opcionais, `municipio` e `uf`, dizem qual lugar pode sair do nome (com `"municipio": "Palmas"`, "Colégio Estadual X de Palmas" vira "EE X"); sem eles, o município é achado pela posição da folha.

Sem o JSON, o datum vertical sai como "Não informado".

## Rascunho e versão final

Toda carta sai com a marca **RASCUNHO**, em vermelho, no pé da margem direita, fora do mapa. Depois de revisar:

- **Com problema:** corrija, [com o agente](#corrigir-cartas-reprovadas) ou [à mão](#ajustar-à-mão), e redesenhe. Continua saindo como rascunho.
- **Aprovada:** rode de novo com a mesma pasta de saída, marcando **Só redesenhar** e **Carta revisada e aprovada**, ou `--redesenhar --aprovada` no comando. A edição é a mesma e a marca sai.

A aprovação não vale na primeira edição, porque a carta ainda não foi vista, e não fica guardada: carta corrigida depois volta a ser rascunho. O servidor MCP não oferece essa opção ao agente, porque aprovar cabe ao editor humano.

## Avisos

Durante a execução e no relatório, o editor destaca:

- feição da entrada que não tem lugar na EDGV Topo 1.4 e ficou fora da carta, por classe e quantidade;
- feição que sai em vermelho porque falta um atributo que decide o símbolo, com o atributo e a posição;
- curvas de nível que não combinam com a equidistância;
- obra em ponto cuja via não está nos vetores.

Os dois primeiros se corrigem no vetor de origem. O relatório lista também os atributos que o editor preencheu por conta própria.

## Pontes, bueiros e outras obras em ponto

Na generalização, obras pequenas viram ponto, e a EDGV Topo 1.4 só as guarda como linha. Até a 0.6.0 elas não apareciam na carta. Agora cada uma vira uma linha curta, no mesmo lugar, encostada no eixo da via:

| Obra | Como sai |
|---|---|
| Ponte, vau, aterro e corte | No rumo da via, com 1,5 mm na carta |
| Bueiro | Atravessado na via, um pouco mais largo que ela |
| Barragem | Sobre a via ou, fora dela, atravessada na drenagem |

**O comprimento é o do símbolo, não o da obra,** e o GeoPackage traz essa observação. Obras iguais a menos de 1 mm viram uma só. O bueiro que ficaria embaixo do símbolo de ponte, vau ou barragem é omitido e contado no relatório. O vau não tem símbolo no estilo oficial e aparece pelo texto "Vau".

## Nomes e símbolos

- Um nome não cobre outro nome, edificação, símbolo, linha de energia nem água. A exceção é o nome do que está na água, como o próprio rio, ponte, praia e ilha.
- Cruzar a grade, uma via ou um limite é evitado, mas aceito quando não há lugar melhor.
- O número de um ponto cotado nunca é omitido: sem lugar livre, fica no ponto menos ruim e pede ajuste.
- Nenhum símbolo pontual fica sobre outro, nem sobre o de ponte, bueiro ou barragem. A edificação comum sem nome, a marca de torre e o símbolo repetido são retirados; os demais andam até 1,5 mm na carta. Sem lugar, o símbolo é omitido e o relatório diz qual foi. O que sai do desenho continua no GeoPackage.
- A bandeira de escola, a cruz de templo e o símbolo de saúde de um prédio desenhado em planta trocam de lado, encostados nele. O prédio não se move.
- O nome do afluente fica só no braço dele, nunca no lago do rio principal, mesmo quando o vetor leva a linha até o meio do lago. No braço estreito a letra diminui; se nem assim couber, o nome vai para o trecho de margem simples ou para a margem.
- A seta de corrente aparece só onde o rio de margem dupla cruza a borda da folha, do lado de dentro.
- Cidade, distrito, vila e povoado sempre têm nome, em negrito para cidade e distrito. A caixa alta é usada em cidade; a norma a reserva a mais de 100 mil habitantes e os vetores não trazem a população, então confira cidade pequena. O editor não grava população suposta no GeoPackage; se você preencher a real, vale a sua. Sem ela, o nome da cidade não aparece ao abrir o GeoPackage no QGIS com o estilo oficial.
- Ponte, pista, praia e ilha têm um nome só, mesmo quando a feição vem partida na divisa das folhas de origem.
- Inicial minúscula no vetor é corrigida: "Chac orla Dourada" sai "Chac Orla Dourada".
- O número da quadrícula no meio da folha corre sobre a própria linha para fugir dos símbolos. A edificação genérica que ainda sobrar embaixo dele não é desenhada, mas continua no GeoPackage. O editor não reduz edificações por densidade; isso é feito no generalizador.
- O nome de área especial, como unidade de conservação, sai uma vez por folha, em terra, com a mesma proibição dos demais.
- O símbolo da ponte segue a via e tem a largura dela; o nome fica ao lado.

Distância máxima entre o nome e a feição:

| Escala | Na carta | No terreno |
|---|---|---|
| 1:25.000 | 4,0 mm | 100 m |
| 1:50.000 | 3,0 mm | 150 m |
| 1:100.000 | 2,5 mm | 250 m |

**Esses limites e o de 1,5 mm dos símbolos são uma escolha deste projeto, não da norma:** a ET-RDG não fixa deslocamento máximo por escala. Eles podem ser trocados em [`limites.json`](plugin/editor_dsg/motor/limites.json).

## Resolução

| dpi | Pixels | GeoTIFF | PDF | Tempo |
|---|---|---|---|---|
| 300 | 10018 x 7049 | 14 MB | 15 MB | 65 s |
| **400 (padrão)** | 13358 x 9399 | 22 MB | 24 MB | 79 s |
| 500 | 16697 x 11748 | 30 MB | 33 MB | 96 s |

Medido na folha MI 1644-1-SO, na versão 0.2, com pico de 4,3 GB de memória nas três. Em folhas densas, a 400 dpi, os arquivos chegam a 32 MB (GeoTIFF) e 35 MB (PDF).

A escolha vale para o GeoTIFF e para o PDF. A posição dos nomes é a mesma nas três resoluções; muda só a finura do desenho.

## O que sai

| Arquivo | Conteúdo |
|---|---|
| `SCN_Carta_Topografica_Matricial-<NOME>-<INOM>-<ESCALA>.tif` | Carta em GeoTIFF, SIRGAS 2000 |
| O mesmo nome, em `.pdf` | Carta em PDF georreferenciado; é imagem, sem os vetores |
| `<INOM>.gpkg` | Vetores já editados, com nomes e símbolos nos atributos oficiais de edição |
| `<INOM>_relatorio.md` | Passos com falha, [avisos](#avisos), sobreposições, símbolos deslocados e omitidos, repetições eliminadas, nomes sem lugar, nomes omitidos e itens que saíram no texto padrão |
| `<INOM>_nomes.json` | Posição de cada nome |
| `<INOM>_folha.json` | Nome e rodapé da carta, usados no redesenho |
| `<INOM>_correcoes.json` | Correções pedidas ao agente, se houver |

O nome do GeoTIFF e do PDF segue o padrão do BDGEx, como `SCN_Carta_Topografica_Matricial-PALMAS-S-SC-22-Z-B-III-3-NE-25.000.tif`: nome da carta em maiúsculas e sem espaços, INOM e escala.

## Corrigir cartas reprovadas

O plugin edita o lote e você revisa. Nas cartas reprovadas, o agente de IA corrige só o que você apontar e gera ele mesmo o novo TIFF e o novo PDF, sem voltar ao plugin. As aprovadas não são tocadas. Exemplo de pedido:

> Na 1644-1, tire o nome do Ecoponto Luzimangues e apague a seta de corrente do norte. Na 1644, falta o nome Jardim Aeroporto.

1. O agente acha a feição no GeoPackage da carta, pelo nome ou pelo lugar, e grava a correção. Se uma da lista não puder ser feita, nenhuma é gravada e ele diz por quê.
2. Redesenha a carta com o mesmo nome e o mesmo rodapé.
3. Mostra antes e depois de cada correção e lista qualquer outro ponto da carta que tenha mudado.

| Corrige | Não corrige: mude no vetor e edite de novo |
|---|---|
| Posição, texto, abreviação e tamanho do nome | Rua, rio ou edificação que falta |
| Nome que falta ou que sobra | Classe errada |
| Símbolo que sobra, escondido, com ângulo errado ou fora de lugar (até 0,28 mm) | Nome errado no cadastro |
| Setas de corrente, nome da carta e rodapé | Simbologia da norma |

As correções ficam em `<INOM>_correcoes.json`, ao lado da carta, e são reaplicadas se ela for editada de novo a partir dos vetores. A que não achar mais a feição aparece como aviso. Para começar do zero, desmarque **Reaplicar as correções guardadas** ou use `--sem-correcoes`. Cada correção pode ser desfeita pelo número.

Carta feita antes da 0.5.0 não tem os dados do rodapé guardados: no primeiro redesenho, informe o JSON da folha.

### Ligar o agente ao editor

**Servidor MCP do editor (indicado).** Vem dentro do plugin, funciona com o QGIS fechado e serve a qualquer programa de IA que aceite MCP local. Não abre porta de rede e só alcança as pastas indicadas em `--pasta`, que pode ser repetida. Configuração no Windows, trocando os caminhos pelos seus:

```json
{
  "mcpServers": {
    "editor-cartas-dsg": {
      "command": "C:\\Program Files\\QGIS 4.2.3\\bin\\python-qgis.bat",
      "args": [
        "C:\\Users\\SEU_USUARIO\\AppData\\Roaming\\QGIS\\QGIS4\\profiles\\default\\python\\plugins\\editor_dsg\\servidor_mcp.py",
        "--pasta", "E:\\cartas"
      ]
    }
  }
}
```

**Outros caminhos.** Com o QGIS aberto e um plugin MCP que execute Python, as mesmas funções estão em `from editor_dsg import agente`. Por comando, com o Python do QGIS: `agente.py corrigir @pedido.json`.

O servidor foi testado em Linux e ainda não foi ligado a um programa de IA no Windows.

## Ajustar à mão

1. Abra o `.gpkg` da pasta de saída no QGIS.
2. Corrija os nomes nos campos `texto_edicao`, `label_x`, `label_y` e `visivel`.
3. Rode de novo com a mesma pasta de saída e a opção **Só redesenhar**, ou `--redesenhar` no comando. O nome da carta e o rodapé são mantidos, a menos que você digite outros.

**Atenção:** sem essa opção, a edição é refeita do zero e os ajustes feitos à mão se perdem. Só as correções feitas pelo agente são reaplicadas.

Correção que se repete em várias folhas deve virar regra em [`regras_rotulo.json`](plugin/editor_dsg/motor/regras_rotulo.json), que guarda abreviações, siglas e tipos que ficam sem nome. As siglas de órgãos estaduais ficam em `siglas_por_uf` e só valem nas folhas daquele estado. Hoje há só as do Tocantins; para outro estado, acrescente uma lista com o nome dele.

## Agente de IA

O agente prepara os dados da folha, roda o motor, confere a carta e o relatório, [corrige as cartas reprovadas](#corrigir-cartas-reprovadas) e lista o que ainda pede olho humano. Baixe `agente_editor-cartas-dsg.zip` na [versão mais recente](https://github.com/raphaelperrut/editor_automatico_cartas_topo_DSG/releases/latest); ele reúne as instruções e o motor. Depois:

- **Claude:** envie o zip em Configurações, na parte de habilidades (skills).
- **Codex ou outro agente:** descompacte o zip e peça para seguir o `SKILL.md`.

O agente precisa trabalhar no computador que tem o QGIS e as folhas. Exemplo de pedido:

> Edite a folha de D:\folhas\minha_folha, com o nome "Nome da Carta", e me diga o que preciso revisar.

## Linha de comando

No Windows, com o zip do agente descompactado, o `rodar.bat` encontra o QGIS sozinho (ainda não testado em Windows):

```bat
rodar.bat "D:\folhas\minha_folha" "D:\saida" --nome "Nome da Carta" --fase "Edição=1º CGEO;03/2024"
```

No Linux, a partir deste repositório:

```sh
python3 plugin/editor_dsg/editar_carta.py minha_folha saida --nome "Nome da Carta" --fase "Edição=1º CGEO;03/2024"
```

| Opção | Função | Padrão |
|---|---|---|
| `--fase` | Fase da produção, como `"Imageamento=1º CGEO;03/2024"`; repita para cada fase | "Não informado" |
| `--dados` | JSON com os dados da folha | textos padrão |
| `--data-criacao`, `--pec-planimetrico` e outras | [Informações técnicas](#informações-técnicas) | textos padrão |
| `--dpi` | Resolução: `300`, `400` ou `500` | `400` |
| `--nome` | Nome da carta | o do JSON, ou o MI |
| `--escala` | Escala em milhares: `25`, `50` ou `100` | calculada pelos vetores |
| `--inom` | Enquadramento | calculado pelos vetores |
| `--municipio`, `--uf` | Lugar que pode sair dos nomes | achado pela posição |
| `--so-tif`, `--so-pdf` | Gera só um dos formatos | gera os dois |
| `--redesenhar` | Usa o GeoPackage já editado da pasta de saída | desligado |
| `--aprovada` | Com `--redesenhar`, gera a versão final, sem a marca RASCUNHO | desligado |
| `--equidistancia` | Equidistância das curvas, em metros | a da escala |
| `--sem-correcoes` | Edita do zero, sem reaplicar as correções guardadas | desligado |

## Treino e validação

As regras foram aprendidas em cinco folhas 1:25.000 da região de Palmas/TO já editadas e publicadas, e conferidas em outras três. Medidas da versão 0.7.0:

| Folha de validação | Área com a mesma cor | Nomes conferidos | Presentes | Texto igual, entre os presentes |
|---|---|---|---|---|
| MI 1644-1-SO | 97,0% | 121 | 101 (83%) | 90 (89%) |
| MI 1644-3-NE | 95,5% | 175 | 152 (87%) | 110 (72%) |
| MI 1644-3-SO | 99,2% | 11 | 11 (100%) | 11 (100%) |

**Não é mais um teste cego:** as regras da 0.4 foram escritas depois de ver essas três folhas. Na 0.1, com as regras ainda sem vê-las, os nomes presentes eram 102, 142 e 9. As medidas são em 1:25.000 e a 300 dpi, a resolução das cartas finais. A posição mediana dos nomes difere de 5 a 8 mm da escolhida pelo editor humano. Como cada número foi medido, e o que mudou depois, está em [`docs/metodo.md`](docs/metodo.md#validação).

## Limites

- Só foi testado na região de Palmas.
- Em 1:50.000 e 1:100.000, a escolha e a posição dos nomes usam o que foi aprendido em 1:25.000, e não houve carta final para comparar. Confira com mais atenção.
- Em área urbana densa de 1:50.000 e 1:100.000, muitos nomes de escola, igreja e posto são omitidos por falta de lugar. O símbolo continua na carta e o nome vai para o relatório.
- Quais nomes omitir é escolha do editor, e o motor acerta em parte.
- Córrego sem trecho livre fica sem nome.
- A contagem de sobreposições do relatório não inclui os nomes de rio: confira-os na carta.
- Pontes, bueiros e barragens não saem do lugar para se afastar uns dos outros. Onde estão muito juntos, os símbolos podem se encostar.
- Desenha o que está no vetor: erro na origem aparece na carta.
- As abreviações variaram entre as folhas de treino ("EM" e "EMEF" para escola municipal). Vale fixar um padrão nas regras.

## Gerar os pacotes a partir do código

Rode `python empacotar.py` na raiz do repositório. No Windows, use o OSGeo4W Shell, instalado com o QGIS. Os dois zips saem em `dist/`.

## Organização

```
plugin/editor_dsg/          plugin do QGIS e linha de comando
  motor/                    conversão, edição, nomes, correções, montagem e regras
  agente.py                 funções que o agente usa para corrigir cartas
  servidor_mcp.py           servidor MCP local com essas funções
  exemplos/                 modelo do JSON da folha
  terceiros/                Ferramentas de Edição, DSGTools, modelagens, fontes
agente/editor-cartas-dsg/   instruções do agente e rodar.bat
docs/                       método, treino e validação
empacotar.py                gera os dois zips em dist/
```

Dados cartográficos e cartas geradas não entram no repositório; o `.gitignore` já exclui os formatos mais comuns.

## Licença e créditos

[GNU GPL versão 3](LICENSE) ou posterior. A pasta `terceiros/` traz, com as licenças de origem:

- [Ferramentas de Edição](https://github.com/dsgoficial/ferramentas_edicao) e [DSGTools](https://github.com/dsgoficial/DsgTools), da Diretoria de Serviço Geográfico (GPL), sem os arquivos que o editor não usa;
- [modelagens](https://github.com/dsgoficial/modelagens), da Diretoria de Serviço Geográfico (Apache 2.0);
- fontes [Noto Sans](https://github.com/notofonts/latin-greek-cyrillic) (SIL Open Font License 1.1);
- [NetworkX](https://networkx.org) (BSD de 3 cláusulas).

Projeto irmão: [generalizador de cartas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG), que gera a 1:50.000 a partir da 1:25.000 e, em teste, a 1:100.000. A saída dele entra direto neste editor.
