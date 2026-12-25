# Editor automático de cartas topográficas (EDGV 3.0)

<!-- RASCUNHO -->
> **Rascunho.** Este texto descreve a versão 0.2.0; o código neste ramo ainda é o da 0.1.1, que exporta a 300 dpi por padrão.

Transforma os vetores de uma folha 1:25.000 na carta editada, com simbologia, nomes, moldura e legenda segundo a ET-RDG, em GeoTIFF e PDF. Funciona como plugin do QGIS ou operado por um agente de IA. Nunca altera os dados de entrada.

> **Protótipo, versão 0.2.0.** A carta gerada é um rascunho e precisa da revisão de um editor antes de virar produto. Este é um projeto em desenvolvimento, não um produto oficial da DSG.

## Como funciona

1. Converte os vetores da EDGV 3.0 para a EDGV Topo 1.4, com os mapeamentos oficiais da DSG.
2. Aplica os algoritmos e os estilos oficiais do plugin [Ferramentas de Edição](https://github.com/dsgoficial/ferramentas_edicao).
3. Escolhe quais nomes entram, abrevia e procura o melhor lugar para cada um, com regras aprendidas em cartas já editadas.
4. Monta a folha com moldura, grade, legenda e tabelas, e exporta o GeoTIFF e o PDF.

A IA não desenha nada: quem desenha é o motor, com regras que podem ser lidas e alteradas. O método está detalhado em [`docs/metodo.md`](docs/metodo.md).

## Requisitos

- QGIS 3.28 a 3.x, com Qt 5. **O QGIS 4 não é suportado.** Testado só no 3.34 em Linux; ainda não foi testado em Windows.
- Vetores de uma folha 1:25.000 na EDGV 3.0: a pasta com os shapefiles ou o `.zip` do BDGEx.
- Cerca de 4 GB (medido a 300 dpi) de memória livre por folha.

O Ferramentas de Edição, a parte necessária do DSGTools e as fontes já vêm no pacote.

## Plugin do QGIS

### Instalar

1. Obtenha o `editor_dsg.zip`: baixe este repositório em **Code > Download ZIP**, descompacte e rode `python empacotar.py` na pasta. O arquivo sai em `dist/`. No Windows, use o OSGeo4W Shell, instalado com o QGIS.
2. No QGIS, abra **Complementos > Gerenciar e instalar complementos > Instalar a partir do ZIP** e escolha o `editor_dsg.zip`. O zip do próprio repositório não serve para instalar.

### Usar

1. Abra **Vetor > Editor de Cartas DSG > Editar carta...**. A ferramenta também está na Caixa de Ferramentas de Processamento, onde é possível rodar várias folhas em lote.
2. Informe a pasta ou o `.zip` da folha, o JSON com os dados da carta e a pasta de saída.
3. Escolha a resolução: **400 dpi** (padrão), 300 ou 500.
4. Leia o relatório na pasta de saída e revise a carta.

O enquadramento (INOM) é calculado pela posição dos vetores.

### Dados da folha

Nome da carta, fases de produção e informações técnicas vão num arquivo JSON. Copie [`folha_modelo.json`](plugin/editor_dsg/exemplos/folha_modelo.json) e preencha. Dois campos opcionais, `municipio` e `uf`, dizem qual lugar pode sair do nome (com `"municipio": "Palmas"`, "Colégio Estadual X de Palmas" vira "EE X"); sem eles, o município é achado pela posição da folha.

Sem o JSON, a margem sai com valores genéricos, inclusive PEC-PCD "A". Informe sempre os dados reais da folha.

## Resolução

| Opção | Uso |
|---|---|
| 300 dpi | Arquivo menor e geração mais rápida, para conferência |
| **400 dpi** | Padrão |
| 500 dpi | Mais detalhe, com arquivo maior e mais memória |

A resolução vale para o GeoTIFF e para o PDF.

## O que sai

| Arquivo | Conteúdo |
|---|---|
| `<INOM>.tif` | Carta em GeoTIFF, SIRGAS 2000 |
| `<INOM>.pdf` | Carta em PDF georreferenciado; é imagem, sem os vetores |
| `<INOM>.gpkg` | Vetores já editados, com nomes e símbolos nos atributos oficiais de edição |
| `<INOM>_relatorio.md` | Passos com falha, classes sem correspondência, nomes sem lugar e nomes omitidos |
| `<INOM>_nomes.json` | Posição de cada nome |

## Ajustar à mão

1. Abra o `.gpkg` da pasta de saída no QGIS.
2. Corrija os nomes nos campos `texto_edicao`, `label_x`, `label_y` e `visivel`.
3. Rode de novo com a mesma pasta de saída e a opção **Só redesenhar**, ou `--redesenhar` no comando.

**Atenção:** sem essa opção, a edição é refeita do zero e os ajustes se perdem.

Correção que se repete em várias folhas deve virar regra em [`regras_rotulo.json`](plugin/editor_dsg/motor/regras_rotulo.json), que guarda abreviações, siglas e tipos que ficam sem nome. As siglas de órgãos foram aprendidas no Tocantins e precisam de ajuste em outros estados.

## Agente de IA

O agente prepara os dados da folha, roda o motor, confere a carta e o relatório, corrige e lista o que ainda pede olho humano. Ele usa o `agente_editor-cartas-dsg.zip`, gerado pelo mesmo `empacotar.py`, com as instruções e o motor juntos.

- **Claude:** envie o zip em Configurações, na parte de habilidades (skills).
- **Codex ou outro agente:** descompacte o zip e peça para seguir o `SKILL.md`.

O agente precisa trabalhar no computador que tem o QGIS e as folhas. Exemplo de pedido:

> Edite a folha de D:\folhas\minha_folha, com o nome "Nome da Carta", e me diga o que preciso revisar.

## Linha de comando

No Windows, com o zip do agente descompactado, o `rodar.bat` encontra o QGIS sozinho (ainda não testado em Windows):

```bat
rodar.bat "D:\folhas\minha_folha" "D:\saida" --dados "D:\folhas\minha_folha.json"
```

No Linux, a partir deste repositório:

```sh
python3 plugin/editor_dsg/editar_carta.py minha_folha saida --dados minha_folha.json
```

| Opção | Função | Padrão |
|---|---|---|
| `--dados` | JSON com os dados da folha | valores genéricos |
| `--dpi` | Resolução: `300`, `400` ou `500` | `400` |
| `--nome` | Nome da carta | o do JSON, ou o INOM |
| `--inom` | Enquadramento | calculado pelos vetores |
| `--municipio`, `--uf` | Lugar que pode sair dos nomes | achado pela posição |
| `--so-tif`, `--so-pdf` | Gera só um dos formatos | gera os dois |
| `--redesenhar` | Usa o GeoPackage já editado da pasta de saída | desligado |

## Treino e validação

As regras foram aprendidas em cinco folhas 1:25.000 da região de Palmas/TO já editadas e publicadas, e conferidas em outras três, geradas com as regras congeladas:

| Folha de validação | Área com a mesma cor | Nomes conferidos | Presentes | Texto igual, entre os presentes |
|---|---|---|---|---|
| MI 1644-1-SO | 97,1% | 121 | 102 (84%) | 90 (88%) |
| MI 1644-3-NE | 95,6% | 175 | 142 (81%) | 99 (70%) |
| MI 1644-3-SO | 99,3% | 11 | 9 (82%) | 9 (100%) |

A posição mediana dos nomes difere de 5 a 8 mm da escolhida pelo editor humano. Como cada número foi medido, e o que mudou depois, está em [`docs/metodo.md`](docs/metodo.md#validação).

## Limites

- Só foi testado em 1:25.000 e na região de Palmas. Outras escalas rodam como experimento.
- Coloca mais nomes que o editor humano, e alguns nomes de córrego faltam.
- Quando não há lugar livre, o número de um ponto cotado ou de uma rodovia aparece encostado em outro símbolo e pede ajuste.
- Desenha o que está no vetor: erro na origem aparece na carta.
- As abreviações variaram entre as folhas de treino ("EM" e "EMEF" para escola municipal). Vale fixar um padrão nas regras.

## Organização

```
plugin/editor_dsg/          plugin do QGIS e linha de comando
  motor/                    conversão, edição, nomes, montagem e regras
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

Projeto irmão: [generalizador de cartas topográficas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG), que gera a 1:50.000 a partir da 1:25.000.
