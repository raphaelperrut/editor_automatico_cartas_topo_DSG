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
2. Antes de rodar, pergunte de uma vez só:
   - executante e data (MM/AAAA) de cada fase da produção: Imageamento, Processamento Digital de Imagens, Aquisição
     Vetorial, Reambulação, Validação e Edição. Pode haver mais de um executante por fase;
   - nome da carta. Sem resposta, não passe `--nome`: a carta leva o MI (como 1644-1);
   - data de criação (MM/AAAA), data de edição (DD/MM/AAAA), PEC planimétrico e altimétrico, especificação técnica e
     origem dos dados altimétricos. Sem resposta valem os padrões: mês atual, hoje, A, A, ET-RDG versão 1.0
     (EB80-N-72.006) e GLO-30 com correção do dossel.

   Não invente: fase sem resposta sai como "Não informado". Datum vertical e dados de terceiros vão no JSON, a
   partir de `editor_dsg/exemplos/folha_modelo.json`. O editor não mede o PEC: se ele sair no padrão, diga isso na entrega.
3. Rode, com pasta de saída fora da de entrada:
   - Windows: `rodar.bat ENTRADA SAIDA --nome "Nome" --fase "Imageamento=1º CGEO;03/2024" --dados folha.json` (acha o
     QGIS sozinho).
   - Linux: `python3 editor_dsg/editar_carta.py` com os mesmos argumentos.
   - Informações técnicas: `--data-criacao`, `--data-edicao`, `--pec-planimetrico`, `--pec-altimetrico`,
     `--especificacao`, `--origem-altimetrica`.
   - Um `--fase` por fase; vários executantes separados por ` + `. `--nome`, `--fase` e `--dados` são opcionais.
   - Resolução: 400 dpi por padrão; `--dpi 300` ou `--dpi 500` se a pessoa pedir.
   - Leva de 1 a 2 minutos e pede uns 5 GB de memória livre por folha. Uma por vez, salvo se houver memória de sobra.
   - Serve o QGIS 4 ou o 3.28 em diante. Sem QGIS na máquina, não tente outro caminho: peça para instalar.
4. O TIFF e o PDF saem com o nome do BDGEx (`SCN_Carta_Topografica_Matricial-<NOME>-<INOM>-<ESCALA>`). Leia `<INOM>_relatorio.md`. Trate passos com FALHA, classes sem correspondência, nomes sem lugar e nomes omitidos.
   A linha de sobreposições deve ter zero nome sobre outro nome, edificação, rio e linha de energia. Se não tiver, é
   número de cota sem lugar livre: olhe cada um.
5. Olhe a carta: recorte o TIFF em quadros de cerca de 1500 pixels e confira cores fora do padrão (vermelho vivo indica
   atributo fora do domínio), nomes cobrindo símbolos, nomes de rio e de serra, e as tabelas da margem.
6. Corrija no GeoPackage de saída, nos campos `texto_edicao`, `label_x`, `label_y` e `visivel`, e rode com
   `--redesenhar`. Rodar sem essa opção apaga os ajustes.
7. Entregue TIFF, PDF, GeoPackage e a lista do que ainda precisa de olho humano.

## Regras

- Uma feição, um nome: se a junção de folhas repetir o nome de ponte, pista, praia ou ilha, deixe só um. Nome de cidade e
  de distrito nunca fica de fora.
- Se o motor avisar que trocou a letra e houver nomes encostados, confira a instalação da Noto Sans no computador.
- Não ponha de volta um nome omitido por falta de lugar se ele for cobrir outro nome, edificação ou rio. A distância
  máxima entre nome e feição está em `editor_dsg/motor/limites.json` (4 mm em 1:25.000, 3 mm em 1:50.000, 2,5 mm em
  1:100.000). É escolha do projeto: a ET-RDG não fixa esse limite.
- Seta de corrente só junto à borda, do lado de dentro. Nome de ponte ao lado do símbolo, nunca em cima.
- Correção que se repete em várias folhas vira regra em `editor_dsg/motor/regras_rotulo.json`, não ajuste à mão.
- Se mudar regras ou pesos, compare com cartas finais que não foram usadas no ajuste antes de dizer que melhorou.
- O resultado é rascunho. Diga isso, e diga o que não foi conferido.
- A posição dos nomes foi aprendida em 1:25.000. Em 1:50.000 e 1:100.000 não há carta final para comparar: confira os
  nomes com mais atenção e diga isso na entrega.
