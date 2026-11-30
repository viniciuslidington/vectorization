# SPEC-12 — Contorno branco ou preto para logos vetorizados

**Status da proposta** · Pronta para implementação após revisão de produto. Complementa a [SPEC-10](SPEC-10-product.md).

## Resultado esperado

Depois que uma região tiver um SVG aprovado, oferecer a pergunta **Adicionar contorno?** com três opções **Sem contorno**, **Branco** e **Preto**. A opção selecionada vale para aquele logo e aparece na comparação e nos downloads individuais, inclusive para impressão. O padrão é **Sem contorno**. A escolha pode ser revertida a qualquer momento durante a sessão do editor, sem disparar outro job.

O contorno acompanha o perímetro externo da arte visível, inclusive elementos separados, como um acento ou um símbolo. Ele tem espessura fixa no MVP, acabamento arredondado e usa branco puro (`#FFFFFF`) ou preto puro (`#000000`). Vazados internos e o fundo externo à faixa continuam transparentes onde a arte original era transparente. Se o fundo foi mantido intencionalmente como parte da arte, a borda acompanha esse fundo. A espessura variável, a aplicação em lote e a persistência após recarregar a página ficam para outra entrega.

## Estudo do código

| Ponto atual | Implicação para a implementação |
| --- | --- |
| O [job](../src/logo_vectorization/product/jobs.py) publica bytes por região aprovada e expõe `asset_url`. O bundle usa esses mesmos bytes e seus hashes. | Derivar o contorno no momento da entrega. O job, o bundle, o manifesto e o CLI continuam usando a arte aprovada. |
| O [painel de resultados](../frontend/features/editor/panels/results-panel.tsx) oferece **Comparar**, **Exportar com tamanho** e **Baixar SVG** na linha de cada região. O [Workbench](../frontend/features/editor/workbench.tsx) coordena a região ativa, a prévia e os downloads. | Colocar a escolha na linha do resultado e usá-la também quando o usuário baixa um SVG direto da lista. |
| A [comparação](../frontend/features/editor/panels/asset-comparison.tsx) recebe o SVG carregado por [useAsset](../frontend/features/editor/use-asset.ts). O [PNG em pixels](../frontend/features/editor/export/download.ts) rasteriza esse blob no navegador. O cálculo atual da proporção usa o `view_box` do asset aprovado. | A URL da prévia depende da escolha. O PNG em pixels usa o blob e a proporção da variante efetivamente carregada. |
| O [endpoint de impressão](../src/logo_vectorization/product/api.py) autoriza a região, lê o [contrato de layout](../src/logo_vectorization/product/contracts.py) e chama um [worker isolado](../src/logo_vectorization/product/_print_worker.py). O worker ajusta o SVG à página e usa Typst para PDF ou resvg para PNG. A árvore local também oferece SVG com tamanho. | Usar a mesma variante antes de calcular o encaixe na área útil. O PDF pode continuar vetorial e o PNG mantém os limites de tamanho e DPI em vigor. |
| O [validador de SVG](../src/logo_vectorization/evaluation/_svg.py) aceita paths, grupos, clips, máscaras e referências internas sob limites. A [moldura de raster](../src/logo_vectorization/pipeline/_frame.py) já usa resampling de contornos de máscara para criar um clip vetorial. | Extrair a silhueta a partir da composição renderizada. Um stroke aplicado a cada path desenharia divisões internas e daria resultados incorretos em arte recortada ou mascarada. |

## OUT-01 · Interação no editor

- Exibir um seletor rotulado **Adicionar contorno?** na linha de cada resultado com `asset_url`. Reutilizar o seletor nativo do MUI e os estados de foco e de erro já usados no editor. O rótulo acessível identifica a região quando houver vários seletores na página.
- Manter a escolha por `job.id` e `region_id` no `Workbench`. Preservar a escolha ao alternar entre logos e limpar ao remover o resultado, trocar de documento ou encerrar a sessão. Abrir ou fechar a comparação e alterar tamanho, fundo de prévia ou DPI não redefine a escolha.
- Quando a comparação estiver aberta, atualizar a coluna do SVG e a prévia da folha. A região original e seus limites continuam sendo os da seleção processada. Manter os fundos claro, escuro e quadriculado disponíveis para conferir a borda.
- Usar a URL completa da variante como identidade de carregamento em `useAsset`. Enquanto ela carrega, exibir o estado de carregamento no lugar da imagem anterior e bloquear os downloads que dependem do blob atual. Descartar respostas atrasadas ao trocar rapidamente de logo ou cor.
- Em caso de erro, manter a opção escolhida e exibir uma mensagem inline, por exemplo **Não foi possível preparar o contorno. Tente novamente ou selecione Sem contorno.** Oferecer nova tentativa. Downloads com contorno devem falhar explicitamente se a variante estiver indisponível.
- Para o PNG em pixels, ler a proporção do `viewBox` da variante carregada quando houver contorno. Para impressão, encaixar a variante inteira, inclusive a borda, dentro da área útil após a margem. Em uma folha com dimensões fixas, a arte original pode ficar ligeiramente menor para acomodar o contorno.

## OUT-02 · Contrato HTTP e exportação

| Operação | Contrato proposto |
| --- | --- |
| `GET /v1/jobs/{identifier}/assets/{region_id}` | Aceitar o parâmetro opcional `outline=none\|white\|black`. Sem parâmetro ou com `none`, devolver os bytes e o nome originais. Com uma cor, devolver o SVG da variante. O campo `asset_url` continua sendo a URL base. |
| `POST /v1/jobs/{identifier}/assets/{region_id}/print` | Adicionar ao `PrintRequest` o campo opcional `outline` com o mesmo conjunto de valores e padrão `none`. Aplicar a variante a PDF, PNG e SVG com tamanho antes de calcular escala, posição e margem. |
| PNG em pixels | Rasterizar o mesmo blob SVG mostrado na comparação, com o fluxo atual de canvas e as dimensões escolhidas no editor. |

- Definir `OutlineStyle` nos contratos HTTP e no cliente TypeScript. Aceitar os três valores exatos. Rejeitar valor inválido e parâmetros `outline` repetidos no GET com HTTP 422 e código `INVALID_REQUEST`. Atualizar a documentação OpenAPI e a tabela de endpoints em `docs/product-api.md` durante a implementação.
- Manter autorização por workspace, disponibilidade do asset aprovado, `Cache-Control: no-store`, tipos de conteúdo e política de sandbox existentes. Autorizar o asset antes de iniciar o trabalho e revalidar o acesso antes de retornar o derivado. Asset de outra sessão, removido ou revogado segue o comportamento de ausência do endpoint existente.
- Usar `-contorno-branco` ou `-contorno-preto` antes da extensão em todos os arquivos com efeito, tanto em `Content-Disposition` quanto no download iniciado pelo editor. Exemplo `logo-1-420x594mm-contorno-preto.pdf`. Os nomes atuais continuam valendo com `none`.
- Reutilizar a capacidade limitada e a execução em subprocesso do produto para as variantes, compartilhando o limite de concorrência com impressão. O GET sem contorno segue o caminho direto. Usar o limite de bytes do SVG também para a variante, os limites de complexidade de `inspect_svg` e os limites de tempo, memória e saída dos workers. Devolver `409 CAPACITY` quando o slot estiver ocupado, `422 LIMIT_EXCEEDED` para orçamento excedido detectado explicitamente e `503 OUTLINE_FAILED` para falha ou timeout na geração. A etapa de impressão continua tendo seu erro próprio.

## OUT-03 · Como gerar a variante

Implementar um gerador compartilhado na camada `product`, executado dentro do worker. Entradas são os bytes do SVG aprovado, a cor validada e os limites efetivos. A saída é um SVG autocontido e editável. Ambos os endpoints chamam o mesmo gerador. A derivação sempre parte do asset aprovado, portanto trocar Branco por Preto resulta em uma única borda.

1. Validar e ler o `viewBox` original `(x, y, w, h)` com `inspect_svg`. Renderizar uma cópia para RGBA com `render_svg`, preservando o XML que será usado na saída, pois `render_svg` altera atributos da raiz. Dimensionar a grade de análise para até 2048 amostras no lado maior do viewport original, com no mínimo duas amostras por espessura proposta em cada eixo. Se o limite não permite amostrar uma composição ou se a arte renderizada é vazia, retornar `OUTLINE_FAILED`.
2. Definir a largura da faixa como `r = 0,02 × min(w, h)` em unidades do SVG. Converter cada amostra de volta às unidades do `viewBox`, incluindo a origem. Acrescentar à grade uma folga externa de `r` mais duas amostras por lado, inclusive em logos que encostam no viewport. Usar alfa acima de zero para detectar a área pintada. Derivar a região externa a partir do alfa composto após opacidade, máscaras, transforms e clips. Preencher os vazados na máscara de cálculo com `scipy.ndimage.binary_fill_holes` e aplicar a distância euclidiana com `distance_transform_edt`, usando a escala de cada eixo. A faixa fica na região externa a até `r` da silhueta preenchida. Componentes separados continuam com bordas próprias, com união onde duas faixas se tocam.
3. Converter a faixa em anéis fechados com `skimage.measure.find_contours` e simplificar com tolerância de até meia amostra. Preservar a hierarquia dos anéis e voltar à geometria sem simplificação se a topologia mudar. Serializar como path preenchido com `fill-rule="evenodd"`, atrás da arte original. A faixa exclui o interior da silhueta para não tingir elementos semitransparentes por baixo. A máscara de análise é intermediária. O SVG resultante contém vetores.
4. Expandir o `viewBox` simetricamente pela folga externa e ajustar os atributos de dimensão da raiz à nova proporção. Preservar o conteúdo original na sua posição, inclusive suas referências internas e o recorte do viewport antigo. Usar um grupo com clip para o viewport original e preservar os atributos de pintura da arte no grupo correspondente. Usar IDs locais únicos e manter a faixa fora do grupo recortado. O SVG final usa uma só raiz `svg`, conforme a restrição de `inspect_svg`. Validar a variante serializada antes de enviá-la ou imprimir.

## Critérios de aceite

| Caso | Evidência esperada |
| --- | --- |
| Escolha por região | Em Playwright, processar dois logos. Selecionar Preto em um e Branco no outro. Alternar entre ambos e confirmar o valor e a prévia de cada um. Voltar para Sem contorno e baixar o SVG original. A escolha não gera POST de novo job. |
| Troca durante carregamento | Atrasar de forma controlada a resposta branca e selecionar preta em seguida. Verificar que a versão branca nunca substitui a preta e que o PNG usa o blob da versão atual. Simular falha do GET e verificar erro, nova tentativa e retorno a Sem contorno. |
| Geometria e transparência | Usar fixtures sintéticas de um logo multicolorido, um anel, uma marca com acento separado, uma arte semitransparente e um logo recortado pela moldura raster. Incluir viewport com origem diferente de zero e tinta junto às bordas. Renderizar original e variante no mesmo sistema de coordenadas e comparar pixels. Verificar faixa externa nas quatro direções, cor pedida, vazados e cantos transparentes, ausência de linhas internas e preservação de cor e alfa da arte a mais de duas amostras da borda. |
| Paridade entre formatos | Para cada cor, verificar SVG individual, PNG em pixels, prévia da folha, PDF vetorial, SVG com tamanho e PNG para impressão. Inspecionar cor e extensão da faixa em renders com alfa e checar nomes, dimensões solicitadas, margem física e DPI. No PDF sintético, verificar que há desenhos vetoriais e que nenhum bitmap foi incorporado. |
| Compatibilidade | GET sem query e com `outline=none` devolvem bytes idênticos ao SVG aprovado. POST legado e com `outline=none` têm o mesmo resultado visual e as mesmas dimensões. O hash publicado, o manifesto, o bundle, o resultado do job e a revisão da seleção continuam correspondendo à arte aprovada após gerar as duas cores. |
| Autorização e limites | Exercitar valor inválido, asset inexistente, workspace alheio, revogação durante renderização, capacidade, timeout e variante que excede o limite de bytes ou de geometria. Confirmar erro público, liberação do slot e disponibilidade posterior do original. |

## Ordem de implementação

1. Implementar e testar a geração vetorial com as fixtures sintéticas. Confirmar a compatibilidade do SVG produzido com `inspect_svg`, resvg e Typst.
2. Integrar os endpoints e os contratos. Cobrir autorização, falhas, compatibilidade e a impressão com o mesmo gerador.
3. Conectar o seletor do editor, o carregamento da prévia e todos os downloads. Executar os cenários de navegador em desktop e a 390 px de largura usando [editor.spec.ts](../frontend/tests/editor.spec.ts).
4. Usar [test_inspection_api.py](../tests/product/test_inspection_api.py) para os testes HTTP. Seguir os [comandos de verificação local](../docs/local-acceptance.md#reproduce-the-local-checks) e registrar no handoff as fixtures verificadas, os formatos inspecionados e os limites encontrados.
