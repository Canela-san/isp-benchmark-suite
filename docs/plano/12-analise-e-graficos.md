# 12. Análise, gráficos e comparações

Medir é a metade do trabalho. A outra metade é olhar os dados de qualquer ângulo, sem esforço, e sair com uma conclusão que se sustenta. Este capítulo descreve a área de análise do app: o que ela responde, os filtros, os gráficos, o que dá para personalizar, as regras que mantêm a conta certa e o que a mantém rápida. As versões em que cada parte sai estão no [roteiro](09-roteiro.md#o-caminho-até-a-090).

Três exigências valem para tudo aqui, nesta ordem:

1. **Preciso.** Nenhum gráfico ou frase sugere mais do que os dados sustentam.
2. **Fluido.** Trocar um filtro responde na hora, mesmo com um ano de medições.
3. **Bonito.** Limpo, legível e com a mesma cara em todas as telas.

## 12.1 O que precisa responder

| Pergunta | Onde |
|---|---|
| E se eu olhar só o que foi medido no cabo? | [Meio de conexão](#meio-de-conexão-cabo-ou-wi-fi), sempre à vista |
| Qual das duas operadoras é melhor, e em quê? | [Diferença em todas as métricas](#127-galeria-de-gráficos), [placar](#1211-placar-da-operadora) |
| Em que horário cada uma piora? | Curva do dia, semana em calor |
| Qual cai mais, e por quanto tempo? | Linha de quedas |
| Recebo o que pago? Em quantos por cento do tempo? | Curva de entrega |
| O problema é o Wi-Fi ou a operadora? | Trechos da conexão, dispersão de sinal × velocidade |
| Trocar o roteador adiantou? | Antes e depois |
| Qual cômodo, banda ou placa é melhor? | Barras por grupo, gráficos lado a lado |
| Piorou nos últimos meses? | Linha do tempo, detecção de mudança |

## 12.2 Ponto de partida

O que a versão 0.5.0 tem, conferido no código e medido em dezembro de 2026:

- A tela Comparar aceita **dois lados** e tem **dois gráficos** (download e ping), sem filtro de período nem de horário.
- O Início desenha só o **download dos últimos 7 dias** e a semana hora a hora.
- Ao comparar cenários, cada conexão já vira um lado ("Operadora A · Cabo"), então cabo e Wi-Fi não se misturam. Ao comparar **cômodos, computadores ou redes, eles se misturam** numa mediana só, sem aviso.
- Filtrar pelo meio só é possível no Histórico, dentro de **Mais filtros**, e um tipo exato por vez ("Wi-Fi 6E (6 GHz)"). Não há "qualquer Wi-Fi", e a tabela não diz se cada medição foi por cabo ou Wi-Fi.
- O app calcula e não mostra em nenhuma tela: IPv4 × IPv6, latência baixando e enviando em separado e o p90 da velocidade.
- Os gráficos não têm zoom, não se ligam uns aos outros e não podem ser salvos como imagem.
- **Tudo é lido e calculado no mesmo processo que desenha a tela.** Com 1.500 medições (um mês, uma a cada 30 minutos), a primeira abertura para por 1,25 s. Com 6.000 (quatro meses), por 5 s, e cada atualização da tela leva 0,9 s.
- **A margem de erro trata cada medição como independente**, e medições do mesmo dia se parecem. Num teste com duas operadoras simuladas idênticas, uma semana de medições a cada 30 minutos e dias que variam 15% entre si, a comparação apontou uma "melhor" em 11 de 40 vezes. Com dias que variam 8%, em nenhuma de 40. A correção está em [12.10](#1210-regras-de-precisão) e é a primeira entrega do roteiro.

## 12.3 O modelo: uma análise

Toda tela de dados do app passa a ser uma **análise**, que se descreve com seis escolhas:

```text
  medições  →  filtros  →  lados  →  métrica  →  agrupamento  →  gráfico
  (todas)      (quais)     (quem)    (o quê)     (por hora…)     (como)
```

Isso traz três ganhos. A tela Comparar, o Início, o relatório e a linha de comando usam a mesma conta, então nunca discordam. Qualquer combinação que faça sentido funciona, sem uma tela nova para cada pergunta. E uma análise é um texto pequeno (JSON), então dá para **salvar, duplicar, exportar e abrir em outro computador**.

Um **painel** é um conjunto de análises na mesma página, com os mesmos filtros e lados. O app traz painéis prontos, e a pessoa monta os seus.

**As quatro comparações ficam separadas,** cada uma numa aba, porque não são a mesma pergunta: operadoras se comparam pelo mesmo meio, cabo e Wi-Fi na mesma operadora, e cômodos só no Wi-Fi da mesma casa. Numa lista só, era fácil comparar o cabo de uma com o Wi-Fi da outra. Todas começam pelos **quatro gráficos principais**: latência, download e upload ao longo do dia, com uma ou várias linhas, e a [estabilidade](../metodologia.md#estabilidade).

| Aba | O que mostra depois dos quatro |
|---|---|
| Uma conexão | linha do tempo, semana em calor, curva de entrega, usos, quedas |
| Operadoras | diferença em todas as métricas, curva de entrega, distribuição, usos, quedas |
| Cabo e Wi-Fi | diferença, trechos da conexão, distribuição, sinal × velocidade |
| Cômodos | barras por cômodo, sinal × velocidade, diferença |

| Outros painéis prontos | O que mostra |
|---|---|
| Minha semana | curva do dia, semana em calor, quedas, piores momentos |
| Antes e depois | o período antes e depois de um evento anotado |
| Jogos e chamadas | latência p95, jitter, microcortes e perda por horário |
| Reclamação | entrega do plano, indicadores no estilo da Anatel, quedas |

## 12.4 Filtros

Os filtros ficam numa barra no topo e valem para o painel inteiro. Cada filtro ativo vira uma etiqueta que se tira com um clique, e a barra sempre diz **quantas medições sobraram** ("312 de 480"). Cada opção mostra quantas medições ela tem, e as que ficariam vazias aparecem apagadas.

| Grupo | Filtros |
|---|---|
| **Quando** | últimas 24 h, 7, 30 e 90 dias, este mês, mês passado, tudo, intervalo livre; faixa de horas; dias da semana; dia útil, fim de semana ou feriado; antes ou depois de um evento |
| **Quem** | cenário, operadora, plano contratado, tecnologia (fibra, cabo, rádio…), campanha |
| **Onde** | lugar, cômodo, ponto do mapa |
| **Por onde** | [meio de conexão](#meio-de-conexão-cabo-ou-wi-fi) (cabo, Wi-Fi, celular), padrão, banda, canal, faixa de sinal, velocidade da porta ou negociada, roteador, rede |
| **Com o quê** | computador, placa de rede, sistema, tomada ou bateria, com ou sem VPN |
| **Como** | perfil do teste, teste de velocidade (Cloudflare ou M-Lab), manual ou agendada, versão da metodologia |
| **Qualidade** | só medições limpas; com ou sem uma observação ("processador no limite", "outro programa usando a rede"); completas ou parciais |
| **Valor** | faixa de qualquer métrica ("só com download abaixo de 100 Mbps") |
| **Texto** | título, notas, nome e [etiquetas](13-conforto-e-beleza.md#134-organizar) |

- Vários valores do mesmo filtro somam ("sala **ou** quarto"); filtros diferentes se cruzam ("quarto **e** 5 GHz"). Qualquer um pode ser invertido ("todos **menos** o quarto").
- **Selecionar no gráfico também filtra:** arrastar sobre um trecho do tempo ou clicar numa barra oferece "ver só isto" e "tirar isto".
- Filtros podem ser salvos com um nome e usados no Histórico, na análise, no relatório e na linha de comando.

### Meio de conexão: cabo ou Wi-Fi

É o filtro que mais muda a conclusão, porque o Wi-Fi põe o seu próprio limite e a sua própria variação em cima do que a operadora entrega. Por isso ele não fica escondido em **+ filtro**: é um seletor fixo no topo, igual em todas as telas de dados.

```text
  Conexão   [ Tudo ]  [■ Só cabo · 156]  [ Só Wi-Fi · 324 ]  [ Wi-Fi: 5 GHz ▾ ]
```

- **Vale em toda parte:** Início, Histórico, análise, placar, relatório, imagem salva e linha de comando (`--connection cabo`). O app lembra da escolha de cada cenário.
- **Dois níveis:** cabo ou Wi-Fi com um clique; padrão, banda e canal para quem quiser detalhar.
- **O app sugere o cabo** no painel Operadora × operadora quando os dois lados têm pelo menos 5 dias medidos por ele, e explica o motivo.
- **Nunca mistura calado.** Se um lado foi medido no cabo e o outro no Wi-Fi, um aviso aparece antes da conclusão, com o botão **Usar só cabo**.
- **Diz o que falta.** "Você tem 324 medições por Wi-Fi e nenhuma por cabo. Ligue o cabo: as próximas da campanha já contam." Com o cabo e o Wi-Fi ligados juntos, a campanha pode medir pelos dois, com a opção **Medir por todas**, que já existe.

Quem só tem Wi-Fi também precisa de uma resposta. Para esses casos:

- **O que ainda vale.** O app separa as métricas em "vale também no Wi-Fi" (quedas da operadora, DNS, rota, a diferença entre horários) e "o Wi-Fi interfere" (velocidade, jitter, perda, microcortes), e marca as segundas no gráfico.
- **Latência sem a casa.** Uma métrica nova desconta, em cada medição, o tempo até o roteador. É uma aproximação, e o app diz isso.
- **Quem era o limite.** Cada teste de velocidade ganha uma marca: "o limite provável foi o Wi-Fi", quando o resultado encosta no que aquele sinal costuma entregar. Dá para filtrar por ela.

O cabo também tem limite. Uma porta de 1 Gbps entrega no máximo cerca de 940 Mbps de dados, e uma porta ou cabo que negociou 100 Mbps não passa de 94. O app mostra esse **teto da porta** no gráfico e não cobra da operadora o que a porta não deixa passar: num plano de 1.000 Mbps, 940 já é o máximo possível de medir.

### Igualar condições

Um botão próprio, porque é o que torna a comparação justa. Ele deixa nos dois lados só o que é comparável e diz o que foi tirado:

- só os horários em que os dois lados têm medições, com o mesmo peso para cada hora;
- os mesmos dias da semana;
- a mesma faixa de sinal, quando for Wi-Fi;
- o mesmo meio de conexão (cabo com cabo), o mesmo teste de velocidade e o mesmo computador.

## 12.5 Métricas

Todas ficam num catálogo único, com nome, unidade, sentido (maior ou menor é melhor), a diferença que dá para notar e uma explicação curta. Um seletor com busca agrupa as métricas por assunto.

| Assunto | Métricas |
|---|---|
| **Velocidade** | download, upload, % do plano, p10 e p90, **pior segundo**, **constância** (p10 ÷ mediana dentro do teste), uma conexão × várias |
| **Resposta** | latência, p95, jitter, latência baixando, latência enviando, bufferbloat, IPv4 e IPv6 |
| **Falhas** | perda, maior sequência perdida, **microcortes**, quedas por semana, tempo fora do ar, disponibilidade, tempo para voltar |
| **Trechos** | até o roteador, dentro da operadora, da operadora ao destino, **latência sem a casa** |
| **Destinos** | jogos, São Paulo, EUA, Europa, **cada serviço** (vídeo, redes sociais, mensagens, lojas de jogos) |
| **DNS e sites** | DNS em uso, DNS público, sites menos visitados, abrir uma página |
| **Uso** | nota de chamada, veredicto de cada uso |
| **Wi-Fi e cabo** | sinal, **ruído**, **ocupação do canal**, redes no canal, velocidade negociada, **aproveitamento** (velocidade real ÷ negociada), **teto da porta**, **quem era o limite**, reenvios, erros do cabo |
| **Custo** | **R$ por Mbps entregue** no horário de pico |

Em negrito, o que é novo. O pior segundo, a constância e o aproveitamento saem de dados que as medições já guardam, então valem também para as antigas.

## 12.6 Lados

- **Até 6 lados** num gráfico. Cada um é um filtro com nome e cor: um cenário, um cômodo, uma banda, um mês, ou qualquer combinação ("operadora A, à noite, no cabo").
- **Criar vários de uma vez:** "separar por" cômodo, operadora, conexão, computador, mês ou dia da semana.
- A conclusão compara cada lado com **uma referência** escolhida, em vez de todos contra todos: com 6 lados seriam 15 comparações, e alguma pareceria diferente só por sorte.
- Um lado tem a mesma cor em todos os gráficos, e a cor não muda quando um filtro esconde os outros.
- Mais de 6 grupos viram gráficos lado a lado, nunca cores repetidas.

## 12.7 Galeria de gráficos

Cada gráfico existe porque responde a uma pergunta. O app sugere os que combinam com a escolha feita e explica em uma frase como ler.

| Gráfico | Responde | Detalhes |
|---|---|---|
| **Diferença em todas as métricas** | em que cada lado é melhor? | uma linha por métrica com a diferença e a margem de erro, na escala "do que dá para notar". É o resumo da comparação |
| **Ao longo do dia** | em que horário piora? | 24 horas, mediana e faixa de cada lado; horas com poucos dados ficam apagadas |
| **Linha do tempo** | como foi ao longo dos dias? | cada medição, a mediana do dia e os eventos anotados; zoom de meses a minutos |
| **Curva de entrega** | em quantos % das vezes chega a X? | "em 90% das medições, pelo menos 412 Mbps", com o plano marcado |
| **Distribuição** | é constante ou varia muito? | cada medição é um ponto, com a caixa dos 50% centrais |
| **Semana em calor** | que dia e hora evitar? | hora × dia da semana, com qualquer métrica |
| **Calor da diferença** | quando A ganha de B? | o mesmo mapa com A − B: uma cor para cada lado, neutro no empate |
| **Linha de quedas** | quando caiu, e por quanto tempo? | uma faixa por dia; quedas da operadora e do Wi-Fi com formas diferentes |
| **Trechos da conexão** | onde está a demora? | computador → roteador → operadora → destino, um lado sob o outro |
| **Dispersão** | uma coisa explica a outra? | duas métricas quaisquer, como sinal × download, com a cor do lado |
| **Barras por grupo** | qual cômodo, banda ou mês é melhor? | mediana e margem de erro de cada grupo, em ordem |
| **Antes e depois** | a troca adiantou? | os dois períodos em volta de um evento, com a conclusão |
| **Dentro do teste** | a velocidade se mantém? | as curvas segundo a segundo de vários testes sobrepostas |
| **Calendário** | que dias foram ruins? | um quadrado por dia, mês a mês |
| **Caminho** | por onde os dados passam? | as redes do trajeto de cada lado, e quando a rota mudou |
| **Lado a lado** | e em cada cômodo? | o mesmo gráfico repetido por grupo, com a mesma escala |

O [mapa da casa](06-aplicativo.md#mapa) entra na mesma família: ganha o mapa da diferença entre dois lados ou dois períodos.

## 12.8 Personalização

O padrão de cada gráfico já é bom. Um painel lateral, **Ajustar**, abre o resto sem encher a tela:

| O que | Opções |
|---|---|
| **Resumo** | mediana (padrão), média, p10, p90, p95, melhor, pior |
| **Agrupar por** | medição, hora, período do dia, dia, semana, mês, dia da semana, ou qualquer filtro de 12.4 |
| **Mostrar** | pontos, linha, faixa dos 50% centrais, margem de erro, número de medições |
| **Eixo** | a partir do zero, ajustado aos dados, escala logarítmica, limites digitados |
| **Linhas de referência** | plano contratado, 80% e 40% do plano, limite de cada uso, um valor qualquer |
| **Suavizar** | desligado (padrão) ou mediana móvel, sempre escrita na legenda |
| **Lados** | nome, cor, ordem, esconder |
| **Unidade** | Mbps ou MB/s |
| **Texto** | título, subtítulo e uma nota sobre o gráfico |
| **Tamanho** | um, dois ou três gráficos por linha; arrastar para mudar a ordem |

As cores vêm de uma paleta segura para daltônicos, conferida por cálculo nos dois temas. Quem quiser outra cor pode escolher, e o app avisa quando duas ficam parecidas demais.

Um eixo cortado (que não começa do zero) aparece marcado no próprio gráfico, inclusive na imagem salva. **Não haverá gráfico com dois eixos verticais:** a escolha das escalas muda a conclusão de quem lê. Duas métricas ficam em dois gráficos alinhados ou na dispersão.

## 12.9 Interação

- **Zoom e arrastar** no tempo, com a roda do mouse, o teclado e um botão para voltar.
- **Gráficos ligados:** passar o mouse às 21h na curva do dia destaca 21h em todos os outros.
- **Do gráfico à medição:** clicar num ponto abre a medição. Selecionar vários permite ver a lista, desconsiderar, mover ou anotar, com desfazer.
- **Eventos anotados:** "troquei o roteador", "a operadora mexeu na rua". Aparecem como marcas em todas as linhas do tempo e geram o antes e depois com um clique.
- **Explicar esta diferença:** o app compara as condições dos dois lados (sinal, horário, cômodo, computador, teste usado) e mostra quais mudaram junto com o resultado. Ele diz "mudou junto", nunca "causou".
- **Tabela de cada gráfico**, com os mesmos números, para copiar ou ler com leitor de tela.
- Tudo funciona pelo teclado.

## 12.10 Regras de precisão

1. **O dia é a unidade da margem de erro.** Cada lado vale a média das medianas diárias, e o intervalo vem de quanto os dias variam (teste t de Welch), e não mais de um sorteio de medições soltas. Sem pelo menos 5 dias de cada lado, a conclusão diz que ainda é cedo, por mais medições que existam. **Feito na 0.6.0**, depois de comparar cinco jeitos em dezenas de situações simuladas: sortear dias inteiros errava em torno de 10% com 7 dias; o teste t ficou entre 0 e 7% e achou mais diferenças de verdade.
2. **Comparar a mesma hora.** Quando há dados, a diferença é calculada hora a hora e só depois resumida. Isso tira o efeito do horário da conta.
3. **Falha não some.** Um teste que falhou não vira zero nem desaparece: conta na disponibilidade, e o gráfico mostra quantos foram.
4. **Lacuna é lacuna.** Nenhuma linha liga dois pontos separados por horas sem medição.
5. **O número de medições está sempre à vista,** e grupos com poucos dados ficam apagados.
6. **Muitas perguntas, mais cuidado.** Quem olha 20 métricas acha uma "diferente" por acaso. A tela de diferenças ajusta a margem pelo número de métricas mostradas e diz isso.
7. **Filtrar deixa rastro.** O gráfico, a imagem e o relatório dizem quais filtros estavam ligados e quantas medições ficaram de fora.
8. **Cada testador e cada meio por si.** Velocidades da Cloudflare e do M-Lab não se misturam numa mediana, e cabo e Wi-Fi só se misturam se a pessoa pedir.
9. **Correlação não é causa,** e a tela de dispersão diz isso.
10. **O mesmo dado dá sempre o mesmo resultado:** a conta não usa sorteio.

**Quantas medições faltam.** Quando a conclusão é "inconclusivo", o app estima quantos dias ainda são necessários e em que horários, a partir da variação já vista.

## 12.11 Placar da operadora

Cinco notas de 0 a 10, uma para cada pergunta, com uma barra que mostra a incerteza:

| Nota | De onde vem |
|---|---|
| **Entrega** | % do plano no horário de pico e em 90% do tempo |
| **Constância** | variação entre horários e dentro de cada teste |
| **Resposta** | latência, p95 e latência com a rede ocupada |
| **Quedas** | disponibilidade, número de quedas, tempo para voltar |
| **Chamadas e jogos** | jitter, microcortes, perda, nota de chamada |

Clicar numa nota abre os números que a formaram. As regras ficam num arquivo de limites, com a fonte de cada um. Uma nota geral existe só se a pessoa disser **o que importa mais para ela**; o app não escolhe os pesos em segredo. Sem dados suficientes, a nota fica em branco.

## 12.12 Fluidez

### Metas

| Situação | 0.5.0 | Meta |
|---|---|---|
| Abrir a análise com um mês, uma medição a cada 30 min (1.500) | 1,25 s | menos de 0,3 s |
| Abrir com um ano (17.500) | não medido; na mesma proporção, uns 15 s | menos de 1 s |
| Trocar um filtro ou uma métrica, com um ano | não se aplica | menos de 0,15 s |
| Mover o mouse e arrastar | — | 60 quadros por segundo |
| Tela sem responder | até 5 s com quatro meses | nunca mais de 0,05 s |
| Disco por medição completa | cerca de 70 KB | menos de 20 KB |

As metas viram testes automáticos com um banco de um ano gerado na hora. Uma mudança que as estoure não entra.

### Como

- **Resumo pronto de cada medição.** Uma tabela com uma linha por medição e todas as métricas, gravada quando a medição termina. Num protótipo, ler as 17.500 linhas de um ano levou 0,2 s, e montar a curva do dia de dois lados, 0,01 s. A tabela é um cálculo, não um dado original: o app a refaz quando uma fórmula muda.
- **Trabalho fora da tela.** Leitura e contas rodam em outra linha de execução, com a sua própria conexão ao banco. O resultado de uma escolha que já mudou é descartado.
- **Margem de erro sem sorteio.** Com o dia como unidade, o intervalo sai de uma conta direta e aparece junto com o valor.
- **Só o que cabe na tela.** Com mais pontos do que pixels, o gráfico desenha o mínimo e o máximo de cada coluna, para nenhum pico sumir.
- **Camadas guardadas.** Mover o mouse redesenha só o destaque, e não o gráfico.
- **Sondas compactadas.** As sondas de uma série viram um bloco comprimido. Com uma medição real de 2.956 sondas, o bloco ficou em 9 KB.
- **Transições curtas** (até 0,2 s) quando um filtro muda, para o olho acompanhar. Desligadas quando o sistema pede menos movimento.

A estatística continua em Python puro ([ADR 0011](../adr/0011-estatistica-sem-numpy.md)). Se as metas não forem atingidas assim, a decisão é reaberta com os números na mão.

## 12.13 Desenho das telas

```text
  Análise        [Operadora × operadora ▾]           [Salvar]  [Exportar]  [Ajustar]

  Conexão  [ Tudo ] [■ Só cabo ] [ Só Wi-Fi ]
  Últimos 30 dias ×   Só medições limpas ×   [+ filtro]              312 de 480 medições
  ■ Operadora A (156)   ■ Operadora B (156)   [+ lado]          [✓ Igualar condições]

  ╭─ Em resumo ─────────────────────────────────────────────────────────────────────╮
  │  B responde mais rápido (6 a 9 ms a menos) e cai menos. Na velocidade, empate.   │
  │  Confiança boa: 14 dias de cada lado, nos mesmos horários.                       │
  ╰──────────────────────────────────────────────────────────────────────────────────╯
  ╭─ Diferença em todas as métricas ─────────╮  ╭─ Curva do dia: latência ───────────╮
  │                A melhor ◂ │ ▸ B melhor    │  │                          ╭──╮       │
  │  Download            ──●──│               │  │  A  ────────────────────╯  ╰──     │
  │  Latência                 │     ──●──     │  │  B  ───────────────────────────    │
  │  Quedas                   │   ───●───     │  │  0h      6h      12h     18h   24h │
  ╰───────────────────────────────────────────╯  ╰─────────────────────────────────────╯
```

- **Primeiro a conclusão em palavras,** depois o gráfico que a sustenta, depois o resto.
- **Dois níveis.** Quem abre pela primeira vez vê um painel pronto e quatro escolhas: painel, período, lados e meio de conexão. **Ajustar** e **+ filtro** abrem o resto.
- **Pouca tinta:** eixos discretos, nomes escritos ao lado das linhas, nenhuma moldura sem função.
- **Vazio que ajuda:** sem dados, o gráfico diz o que medir para ele aparecer, com o botão para isso.
- Tema claro e escuro, português e inglês, janela mínima de 980 × 640 e leitor de tela, com os mesmos testes das outras telas.

## 12.14 Levar para fora

- **PDF** do painel ou do relatório, feito pelo próprio app, sem passar pelo navegador.
- **Imagem** (PNG e SVG) de um gráfico ou do painel, clara ou escura, com título, legenda, filtros e número de medições na própria imagem.
- **Dados** exatamente do que está na tela, em CSV ou JSON, por medição ou já resumidos.
- **Copiar** o gráfico ou a tabela para colar num documento.
- **Relatório montado:** escolher quais análises entram, em que ordem, com os comentários da pessoa.
- **Cartão para compartilhar:** o resumo de uma comparação numa imagem pequena, sem dado pessoal.
- **Linha de comando:** `ispbench analyze PAINEL --filter … --out painel.html`, com os mesmos números do app.

## 12.15 Como saber que está certo

- **Operadoras idênticas simuladas:** a comparação aponta diferença em no máximo 7% dos casos, com 5 e com 48 medições por dia, e com dias que variam pouco e muito.
- **Diferenças conhecidas simuladas:** com duas semanas de dados, uma diferença do dobro do que dá para notar é achada em pelo menos 80% dos casos.
- **Mesmos números em toda parte:** app, relatório e linha de comando são comparados num teste.
- **Cabo e Wi-Fi separados:** com "Só cabo" ligado, nenhuma medição por Wi-Fi entra em número, gráfico, placar, imagem ou relatório.
- **Filtros conferidos por força bruta:** combinações sorteadas de filtros dão o mesmo resultado que uma conta simples feita à parte.
- **Imagens de referência** de cada gráfico nos dois temas, com dados vazios, um ponto, lacunas e um ano inteiro.
- **Metas de velocidade** ([12.12](#1212-fluidez)) na CI.
- **Gente de verdade:** três pessoas que não são técnicas respondem às perguntas de [12.1](#121-o-que-precisa-responder) usando só a tela.
