---
name: editor-cartas-dsg
description: Edita cartas topográficas (1:25.000 a 1:100.000) automaticamente, dos vetores EDGV 3.0 ao GeoTIFF e PDF, segundo a ET-RDG. Use para gerar, revisar ou redesenhar cartas a partir de vetores.
---

# Editor automático de cartas

Você opera o motor `editor_dsg/editar_carta.py`, que roda no Python do QGIS. O motor desenha e posiciona os nomes;
você prepara os dados da folha, confere e corrige. **Nunca altere os dados de entrada.**

## Passos

1. Confira a entrada, uma folha por vez: pasta de shapefiles EDGV 3.0, `.zip` do BDGEx ou `.gpkg` do generalizador.
   A escala e o INOM saem dos vetores; use `--escala 25`, `50` ou `100` só se o cálculo errar.
2. Monte o JSON da folha a partir de `editor_dsg/exemplos/folha_modelo.json`. Nome, fases de produção, PEC e origem dos
   dados vêm da pessoa ou dos metadados. Não invente: o que faltar, pergunte ou deixe "Não informado".
3. Rode, com pasta de saída fora da de entrada:
   - Windows: `rodar.bat ENTRADA SAIDA --dados folha.json` (acha o QGIS sozinho).
   - Linux: `python3 editor_dsg/editar_carta.py ENTRADA SAIDA --dados folha.json`.
   - Resolução: 400 dpi por padrão; `--dpi 300` ou `--dpi 500` se a pessoa pedir.
   - Leva de 1 a 2 minutos e pede uns 5 GB de memória livre por folha. Uma por vez, salvo se houver memória de sobra.
   - Serve o QGIS 4 ou o 3.28 em diante. Sem QGIS na máquina, não tente outro caminho: peça para instalar.
4. Leia `<INOM>_relatorio.md`. Trate passos com FALHA, classes sem correspondência, nomes sem lugar e nomes omitidos.
5. Olhe a carta: recorte o TIFF em quadros de cerca de 1500 pixels e confira cores fora do padrão (vermelho vivo indica
   atributo fora do domínio), nomes cobrindo símbolos, nomes de rio e de serra, e as tabelas da margem.
6. Corrija no GeoPackage de saída, nos campos `texto_edicao`, `label_x`, `label_y` e `visivel`, e rode com
   `--redesenhar`. Rodar sem essa opção apaga os ajustes.
7. Entregue TIFF, PDF, GeoPackage e a lista do que ainda precisa de olho humano.

## Regras

- Correção que se repete em várias folhas vira regra em `editor_dsg/motor/regras_rotulo.json`, não ajuste à mão.
- Se mudar regras ou pesos, compare com cartas finais que não foram usadas no ajuste antes de dizer que melhorou.
- O resultado é rascunho. Diga isso, e diga o que não foi conferido.
- A posição dos nomes foi aprendida em 1:25.000. Em 1:50.000 e 1:100.000 não há carta final para comparar: confira os
  nomes com mais atenção e diga isso na entrega.
