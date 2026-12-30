# 9. Roteiro

O trabalho está dividido em fases. Cada uma termina em algo que funciona e tem um critério objetivo de "pronto". A ordem ataca primeiro o que é mais arriscado: empacotar Python + Qt para MSIX e `.deb` é testado na Fase 1, com um app vazio, e não descoberto como problema no fim.

```mermaid
flowchart LR
    F0["Fase 0<br/>Higiene"] --> F1["Fase 1<br/>Fundação e<br/>esqueleto empacotado"]
    F1 --> F2["Fase 2<br/>Motor de medição<br/>e linha de comando"]
    F2 --> F3["Fase 3<br/>Análise, comparação<br/>e relatórios"]
    F3 --> F4["Fase 4<br/>App desktop"]
    F4 --> F5["Fase 5<br/>Campanhas e<br/>rede local"]
    F1 -.-> F6["Fase 6<br/>Distribuição"]
    F5 --> F6
    F5 --> V["0.6.0 a 0.9.0<br/>coleta, análise,<br/>decisão, acabamento"]
    V --> F7["Fase 7<br/>Beta e 1.0"]
    F6 --> F7
```

Tamanho relativo de cada fase: **P** (pequena), **M** (média), **G** (grande). Como ordem de grandeza para uma pessoa em tempo parcial: P são dias, M são algumas semanas, G é um mês ou mais.

## Fase 0 — Higiene imediata

**Tamanho:** P

- Fazer uma cópia local de `datasets/` fora do repositório (ela será importada na Fase 1).
- Reescrever o histórico com `git filter-repo` para remover `datasets/` e `relatórios/` de todos os commits, e enviar com *force push*. Ninguém marcou estrela nem fez fork, então o impacto em terceiros é mínimo.
- Corrigir o `.gitignore` para que dados reais nunca mais entrem no Git.
- Criar a tag `legacy-bash` no estado reescrito e mover os scripts para `legacy/`.
- Aviso no README: "em reestruturação; veja o plano em `docs/plano/`".
- Decidir nome e identificador do app (ver [decisões](10-riscos-e-decisoes.md#102-decisões-em-aberto)).

**Pronto quando:** nenhum commit do repositório público contém IP, coordenadas ou nome de máquina, e os dados originais estão guardados fora dele.

**Situação: concluída em dezembro de 2026.** O histórico foi reescrito e os dados originais estão numa cópia local, fora do repositório. O GitHub ainda serve os commits antigos para quem tiver o endereço direto deles, até o suporte do GitHub apagá-los.

## Fase 1 — Fundação e esqueleto empacotado

**Tamanho:** M

- `pyproject.toml`, estrutura `src/`, `uv`, `ruff`, `mypy`, `pytest`, `pre-commit`.
- CI em Ubuntu e Windows.
- Modelos de domínio, esquema SQLite, sistema de migrações com backup, repositórios.
- Importador dos dados antigos com fixtures anonimizadas ([4.8](04-dados.md#48-importação-dos-dados-antigos)).
- **Esqueleto empacotado:** `ispbench --version`, `ispbench doctor` (verifica ICMP sem privilégio, ferramentas de Wi-Fi, pasta de dados) e uma janela PySide6 vazia, gerados como `.deb` e MSIX pelo CI e instalados em Debian/Ubuntu limpos e num Windows limpo. Comparar PyInstaller e `pyside6-deploy`. Testar uma tarefa do Agendador chamando o *alias* do MSIX.
- ADRs 1 a 7 escritos.

**Pronto quando:** CI verde nos dois sistemas; `ispbench import-legacy` importa as 182 medições antigas seguindo as regras do capítulo 4; o esqueleto instala, abre e é executado pelo agendador no Linux e no Windows.

**Situação: concluída em dezembro de 2026.** A CI instala o `.deb` no sistema mais antigo e no mais novo que o app aceita (Ubuntu 22.04 e Debian 13), confere com `ldd` que nada falta, atualiza pelo `apt` e roda o app por um timer do systemd; no Windows, instala o MSIX e o roda pelo Agendador de Tarefas. As 182 medições antigas foram importadas (167 completas, 15 parciais). O `pyside6-deploy` não funciona com o Python 3.15 ([ADR 0009](../adr/0009-pyinstaller.md)).

## Fase 2 — Motor de medição e linha de comando

**Tamanho:** G

- Sondas: ICMP (Linux e Windows), TCP, DNS, HTTPS, rota.
- Contexto: interfaces, gateway, Wi-Fi (Linux e Windows, com a permissão de localização), tráfego de fundo, VPN.
- Conexão por dentro: IPv6, CGNAT e NAT duplo ([11.3](11-expansao.md#conexão-por-dentro)).
- Teste de velocidade: Cloudflare e a interface comum de provedores; NDT7 como opcional.
- Runner: fases, perfis Rápido, Padrão e Estabilidade, trava, eventos de progresso, detecção de quedas, marcas de medição suspeita.
- Linha de comando: `scenario`, `run`, `history`, `export`, `doctor`.
- Rede simulada para os testes de integração.
- Investigar alvos melhores para jogos e fechar o catálogo da metodologia versão 1.

**Pronto quando:** `ispbench run --profile standard` produz medições completas, com a mesma estrutura no Linux e no Windows; nenhum valor ausente vira zero; os testes de integração rodam sem internet.

A partir daqui o projeto já é útil para quem usa terminal. Vale lançar uma `0.x` só com a linha de comando.

**Situação: concluída em dezembro de 2026.** As sondas são de código próprio ([ADR 0010](../adr/0010-icmp-proprio.md)). O catálogo da metodologia versão 1 ganhou os servidores da Steam em São Paulo, que respondem ao ping, como alvo de jogos. A rede simulada (`src/ispbench/simnet.py`) roda medições inteiras nos testes, sem internet, e a CI faz uma medição simulada pela linha de comando no Linux e no Windows. O tipo de NAT (STUN), previsto para a Fase 3, já entrou aqui.

## Fase 3 — Análise, comparação e relatórios

**Tamanho:** M

- Estatística, veredictos por uso, nota de bufferbloat, indicadores no estilo Anatel.
- Veredictos de jogos e de chamadas, com a nota de chamada e o tipo de NAT ([11.5](11-expansao.md#prontidão-para-jogos) e [11.6](11-expansao.md#prontidão-para-chamadas)).
- Comparação com bootstrap, por período do dia, com os veredictos em palavras.
- Exportação `.ispbench`, CSV e JSON (com JSON Schema); importação com as proteções do [capítulo 8](08-engenharia.md#88-segurança).
- Relatório HTML.
- Primeira versão do site, com a página de metodologia.

**Pronto quando:** comparar os cenários importados dos dados antigos dá conclusões corretas (incluindo "poucos dados"); o relatório abre em qualquer navegador; exportar e importar devolve exatamente os mesmos dados.

**Situação: concluída em dezembro de 2026.** Comparar os cenários antigos dá conclusões coerentes, separa o que não foi medido de "poucos dados" e compara período por período quando os horários diferem. O relatório é um arquivo HTML só, sem nada carregado de fora. Exportar e importar um `.ispbench` devolve os mesmos dados, e arquivos adulterados são recusados (testes em `tests/integration/test_exchange.py`). A estatística não usa NumPy ([ADR 0011](../adr/0011-estatistica-sem-numpy.md)), e o site é gerado pelo próprio projeto ([ADR 0012](../adr/0012-site-gerado-pelo-projeto.md)). A fonte Instrument Sans vai embutida no app, no site e no relatório, e o logo, o banner do README e a imagem de prévia ficam em `assets/brand/`, redesenhados por `packaging/brand.py`.

## Fase 4 — App desktop

**Tamanho:** G

- Protótipo visual das telas Início, Medindo e Comparar; fechar tokens, tema e ícone a partir dele.
- Assistente de primeiro uso, Início, Medindo, Resultado, Cenários, Histórico e detalhe, Comparar, Configurações.
- Diagnóstico guiado: o botão **Está lento agora** na tela inicial ([11.3](11-expansao.md#diagnóstico-guiado)).
- Português e inglês; revisão de acessibilidade.

**Pronto quando:** três pessoas que não usam terminal instalam o app, fazem o primeiro teste e criam um segundo cenário sem ajuda.

**Situação: implementada em dezembro de 2026; falta o teste com pessoas.** O app tem o assistente de primeiro uso, as telas Início, Medindo, Resultado, Cenários, Histórico, Comparar e Configurações, e o diagnóstico guiado ([metodologia](../metodologia.md#diagnóstico-guiado)). A interface mede chamando `ispbench run` num processo separado ([ADR 0003](../adr/0003-medicao-em-processo-separado.md)), pode ser fechada no meio de uma medição e cancela sem perder o que já foi medido. Os testes da interface percorrem o assistente, uma medição inteira na rede simulada, o diagnóstico de cada problema simulado e as ações de cada tela. Português e inglês usam um catálogo JSON ([ADR 0013](../adr/0013-traducoes-em-json.md)), e um teste falha se faltar uma tradução. Todo controle tem nome acessível, cada gráfico tem "Ver como tabela" e as telas têm atalhos (Ctrl+1 a Ctrl+5), tudo conferido por testes. Ficam para a Fase 7: o teste com leitor de tela (Orca e Narrador), a conferência com a fonte do sistema em 200% e a animação do número durante o teste. Ainda não houve o teste com as três pessoas.

## Fase 5 — Campanhas e rede local

**Tamanho:** M

- Agendamento (systemd e Agendador de Tarefas), tela de campanhas, mapa de cobertura, estimativa de consumo de dados, notificações.
- Modo parceiro: servidor, descoberta por mDNS, pareamento por código, comparação guiada A/B/A/B com verificação de banda.

**Pronto quando:** uma campanha de 7 dias roda sozinha nos dois sistemas, inclusive com o computador desligado em alguns horários; a comparação guiada Wi-Fi 5 × Wi-Fi 6E funciona do começo ao fim.

**Situação: implementada em dezembro de 2026; falta o uso por uma semana.** As campanhas usam timers do systemd e o Agendador de Tarefas, e a CI cria, dispara e remove uma pelo app instalado nos dois sistemas. O modo parceiro ficou com protocolo próprio e busca por UDP em vez de mDNS ([ADR 0015](../adr/0015-modo-parceiro.md)). Os testes percorrem as rodadas guiadas e uma medição inteira entre dois lados no mesmo computador. Faltam a campanha de 7 dias com o computador desligado em alguns horários e a comparação Wi-Fi 5 × Wi-Fi 6E com dois computadores de verdade. Junto vieram da 1.1 as ferramentas avulsas e o verificador de DNS ([11.9](11-expansao.md#caixa-de-ferramentas)).

## O caminho até a 0.9.0

As fases 0 a 5 puseram o app de pé. Daqui até a 0.9.0, cada versão tem um tema, sai em blocos que funcionam sozinhos e só termina quando o critério de pronto é atingido.

```mermaid
flowchart LR
    V6["0.6.0<br/>Coletar mais<br/>e com precisão"] --> V7["0.7.0<br/>Análise, gráficos<br/>e comparações"]
    V7 --> V8["0.8.0<br/>Decidir entre<br/>operadoras"]
    V8 --> V9["0.9.0<br/>Casa, dia a dia<br/>e acabamento"]
    V9 --> V1["1.0<br/>Beta e Store"]
```

**Por que nesta ordem.** Um gráfico novo funciona com dados antigos, mas o que não foi coletado não se recupera: por isso a coleta vem primeiro. A análise vem logo depois, porque é a parte mais importante do app e tudo o que segue se apoia nela.

**Regras para todas as versões:**

- Fases novas de uma medição entram **depois** das que já existem, para não mudar os números atuais. Se um número gravado mudar, a `method_version` sobe.
- Toda sonda nova diz na [privacidade](../privacidade.md) com quem fala, quanto gasta de internet e como desligar.
- O que depende de uma suposição ("o destino aceita 25 pacotes por segundo") começa por um teste curto. Se não se confirmar, o item muda ou sai, e o motivo fica registrado aqui.
- Banco antigo continua abrindo, com cópia de segurança antes de migrar.

### 0.6.0 — Coletar mais e com precisão

**Tamanho:** G

| Bloco | O que entra |
|---|---|
| **A. Conta certa** | margem de erro por dia, e não por medição; conclusão só com 5 dias ou mais de cada lado; correção para poucos dias ([12.10](12-analise-e-graficos.md#1210-regras-de-precisão)). **É a primeira entrega**, porque as campanhas a cada 30 minutos já estão em uso |
| **B. Campanhas** | de hora em hora e a cada 30 minutos (feito); limite do M-Lab (feito); **editar** uma campanha sem recriar; título que diz a frequência; quanto de internet os testes usaram no mês; **pausar por um tempo**, adiar o teste de velocidade com a rede em uso, horários proibidos e limite mensal ([13.3](13-conforto-e-beleza.md#133-sem-atrapalhar)) |
| **C. Base rápida** | resumo pronto de cada medição, contas fora da tela, sondas compactadas ([12.12](12-analise-e-graficos.md#1212-fluidez)) |
| **D. Vigia de quedas** | uma sonda leve o tempo todo, com o app fechado, que registra cada queda, quanto durou, quanto demorou para voltar e se foi do Wi-Fi ou da operadora; aviso no computador. Opcional, com cerca de 20 MB de internet por dia |
| **E. Microcortes** | 25 pacotes por segundo durante 20 segundos, para o roteador e para a internet ao mesmo tempo: mostra os cortes de 0,1 a 1 segundo que travam chamadas e jogos |
| **F. Serviços de verdade** | tempo para conectar ao YouTube, Netflix, WhatsApp, Instagram, Twitch e Steam, e se a resposta vem de perto ou de longe. A lista é editável e pode ser desligada |
| **G. Wi-Fi e cabo por dentro** | canal, ruído, ocupação do canal, reenvios e velocidade negociada durante o teste; no cabo, erros e queda de velocidade da porta. O que a placa não informa fica vazio, nunca zero |
| **H. Eventos** | anotar "troquei o roteador" numa data, para marcar os gráficos e comparar antes e depois |
| **I. Cabo ou Wi-Fi à vista** | coluna Conexão no Histórico e o seletor **Tudo, Só cabo, Só Wi-Fi** no Início, no Histórico e na comparação de hoje, sem esperar a 0.7.0 ([12.4](12-analise-e-graficos.md#meio-de-conexão-cabo-ou-wi-fi)); teto da porta e marca de quem era o limite, gravados em cada medição |
| **J. Acertos rápidos** | a frase do resultado diz também quanto do plano chegou; um nome só para ping e latência; Apagar fora do destaque; cópia de segurança semanal com volta; o computador não dorme no meio de uma medição ([13.1](13-conforto-e-beleza.md#131-o-que-foi-visto-na-versão-050)) |

**Ordem:** A, I, J e B vêm primeiro, porque melhoram o que já está em uso. Se o resto demorar, eles saem como 0.6.0, e C a H como 0.6.x.

**Pronto quando:** duas operadoras simuladas idênticas são chamadas de diferentes em no máximo 7% dos casos, com 5 e com 48 medições por dia; o vigia passa uma semana ligado com menos de 1% de processador e acha todas as quedas provocadas de 5 segundos ou mais; um banco com um ano de medições abre em menos de 1 segundo; com **Só cabo** ligado, nenhum número vem do Wi-Fi; e uma semana de medições de verdade traz os dados novos.

**Situação: implementada em dezembro de 2026; falta o uso por uma semana.** Os blocos A a J estão no app. Dos critérios de pronto:

- as operadoras idênticas ficaram em no máximo 7% ✔;
- um ano de medições a cada 30 minutos abre em cerca de 1 segundo ✔;
- com **Só cabo** ligado, nenhum número vem do Wi-Fi ✔;
- o vigia usou 0,1% de um núcleo e 39 MB, e achou todas as quedas provocadas de 5 segundos ou mais, com o lado certo, numa rede isolada ✔. A semana inteira ligado ainda não aconteceu;
- os destinos aceitaram 25 pacotes por segundo sem perder nenhum, então os microcortes ficaram como planejado. Para não culpar a operadora por um servidor que recuse pings, um corte só conta quando aparece em dois servidores de empresas diferentes;
- "Antes e depois" de um evento, previsto para a 0.7.0, já entrou na tela Comparar.

**O que foi investigado antes:** o vigia precisa de um programa sempre ligado, o que muda o [ADR 0007](../adr/0007-agendamento-pelo-sistema.md) e pede um ADR próprio; e os destinos da medição precisam aceitar 25 pacotes por segundo sem descartar por limite.

### 0.7.0 — Análise, gráficos e comparações

**Tamanho:** G. É a versão mais importante do roteiro, descrita no [capítulo 12](12-analise-e-graficos.md).

| Bloco | O que entra |
|---|---|
| **A. Motor** | uma análise = filtros, lados, métrica, agrupamento e gráfico; a mesma conta no app, no relatório e na linha de comando |
| **B. Filtros** | **meio de conexão** sempre no topo, com padrão, banda e canal; todos os outros de [12.4](12-analise-e-graficos.md#124-filtros), com contagem, inversão e filtros salvos; **igualar condições**, cabo com cabo |
| **C. Lados** | até 6, criados um a um ou com "separar por"; conclusão contra uma referência |
| **D. Gráficos, primeira leva** | diferença em todas as métricas, curva do dia, linha do tempo com zoom, distribuição, curva de entrega, semana em calor, linha de quedas |
| **E. Gráficos, segunda leva** | calor da diferença, trechos, dispersão, barras por grupo, antes e depois, dentro do teste, calendário, lado a lado |
| **F. Interação** | gráficos ligados, selecionar para filtrar, do ponto à medição, "explicar esta diferença" |
| **G. Personalização** | o painel **Ajustar**, com tudo de [12.8](12-analise-e-graficos.md#128-personalização) |
| **H. Painéis** | os prontos e os da pessoa: salvar, duplicar, reordenar, exportar |
| **I. Levar para fora** | PDF, imagem PNG e SVG, dados da tela, copiar, relatório montado, `ispbench analyze` |
| **J. Dados que já existiam** | histórico longo no Início; IPv4 × IPv6; latência baixando e enviando em separado; pior segundo, constância e aproveitamento do Wi-Fi, também para medições antigas |
| **K. Conforto na análise** | etiquetas e favoritos, desfazer, avisos curtos no lugar de janelas, colunas à escolha, Ctrl+K, transições, dados de exemplo ([cap. 13](13-conforto-e-beleza.md)) |

| **L. Estabilidade e cabo** | uma nota de 0 a 100 para dizer, de forma simples, se dá para contar com a conexão; aviso quando a porta do cabo cai de gigabit para 100 Mbps |

Os blocos A a D são o mínimo para lançar. Se E a K demorarem, saem em versões 0.7.x.

**Pronto quando:** as [verificações de 12.15](12-analise-e-graficos.md#1215-como-saber-que-está-certo) passam, incluindo as metas de velocidade com um ano de dados, e três pessoas que não são técnicas dizem qual de duas operadoras é melhor, e em quê, usando só a tela.

**Situação: implementada em dezembro de 2026; falta o teste com pessoas.** Os blocos A a L estão no app. Dos critérios de pronto:

- operadoras simuladas idênticas saem como diferentes em no máximo 7% das comparações inteiras, com todas as métricas juntas, e uma diferença de verdade é achada em 80% dos casos ou mais ✔;
- filtros sorteados dão o mesmo que uma conta simples feita à parte ✔;
- o app e a linha de comando dão os mesmos números nos dez painéis prontos ✔;
- com **Só cabo**, nenhuma medição por Wi-Fi entra em nenhum painel ✔;
- cada gráfico é desenhado nos dois temas, com muitos dados, com um ponto e sem nenhum, e com um ano de medições a resposta sai dentro da meta ✔. Não há comparação automática com imagens de referência: a letra muda de um sistema para outro, e o teste falharia sem haver defeito;
- três pessoas que não são técnicas usando só a tela: ainda não aconteceu.

O que mudou em relação ao plano: a tela Comparar virou **Análise**, com uma aba para cada tipo de comparação, em vez de uma lista única de lados.

### 0.8.0 — Decidir entre operadoras

**Tamanho:** G

| Bloco | O que entra |
|---|---|
| **A. Comparação guiada** | o app prepara a comparação entre duas operadoras ou duas casas, confere se é justa (mesmo computador, cabo, mesmo teste, mesmos horários) e diz quantos dias faltam para concluir |
| **B. Kit para a outra casa** | um arquivo com o cenário e a campanha prontos para abrir no computador de um amigo; os resultados voltam num arquivo e entram na comparação |
| **C. Placar** | as cinco notas de [12.11](12-analise-e-graficos.md#1211-placar-da-operadora), com a incerteza de cada uma |
| **D. Preço** | mensalidade no cenário, R$ por Mbps entregue no pico e o custo de cada opção em um ano |
| **E. Caminho dos dados** | por quais redes cada operadora passa, se um destino no Brasil dá a volta por fora, quantas vezes a rota mudou e o que isso fez com o ping |
| **F. Velocidade por dentro** | uma conexão × várias; teste longo e raro para ver se a velocidade cai depois do começo, com aviso do gasto |
| **G. Interferência** | DNS que inventa endereços; IPv6 quebrado; portas e tipos de tráfego (como o de jogos e chamadas) bloqueados ou mais lentos |
| **H. Mudança no tempo** | "o ping subiu 6 ms desde o dia 12", com a data provável e a certeza |
| **I. O plano serve?** | pessoas, telas e usos da casa contra o que chega nos horários em que ela usa |
| **J. Reclamação** | diário de contatos com protocolo, relatório no formato para a operadora ou a Anatel e resumo do mês pronto sozinho |
| **K. Próximo passo** | o Início diz o que falta para concluir ("mais 2 dias no cabo"), a frase do dia e sugestões de limpeza; importar arrastando o arquivo ([cap. 13](13-conforto-e-beleza.md)) |

**Pronto quando:** uma comparação real entre duas operadoras, em duas casas, vai do convite ao placar sem usar a linha de comando, e o relatório de reclamação é entendido por quem nunca viu o app.

### 0.9.0 — Casa, dia a dia e acabamento

**Tamanho:** G

| Bloco | O que entra |
|---|---|
| **A. Wi-Fi da casa** | canais em volta, o melhor para cada banda e como trocar; tempo parado ao passar de um ponto do mesh para outro; aparelho preso num ponto distante |
| **B. Mapa** | vários andares, mapa de antes e depois, mapa da diferença entre bandas e velocidade contra o computador parceiro em cada ponto |
| **C. "Vou jogar" e "Vou entrar numa reunião"** | acompanhamento leve durante a sessão e a explicação de cada travada no fim |
| **D. Outros testes** | com e sem VPN, jogos na nuvem, maior pacote que passa (MTU) |
| **E. Avisos e integrações** | queda avisada no celular por um serviço que a pessoa escolhe (ntfy ou e-mail); Home Assistant (MQTT) e Prometheus; desligados por padrão |
| **F. Sem tela** | medir 24 horas num Raspberry Pi (`arm64`), com o mesmo app para ver os resultados |
| **G. Compartilhar** | cartão com o resumo de uma comparação, sem dado pessoal |
| **H. Do seu jeito** | cor de destaque, alto contraste, tema preto, tamanho do texto, densidade, unidades, blocos do Início, menu lateral recolhido, nível simples ou técnico ([13.6](13-conforto-e-beleza.md#136-do-seu-jeito)) |
| **I. Sempre à mão** | ícone perto do relógio, janela pequena, configurações com busca, aviso opcional de versão nova, o que mudou, relatório e terminal em inglês |
| **J. Acabamento** | revisão de todas as telas, textos e traduções; leitor de tela; tempo de abertura; ajuda dentro do app; completações do terminal; capturas e documentação novas; saída da pasta `legacy/` |
| **K. Preparar o Windows** | pacote da Microsoft Store aprovado nos testes dela e instalador assinado |

**Pronto quando:** nada do que foi planejado para a 1.0 está faltando, a lista de defeitos conhecidos não tem nenhum que dê número errado ou perca dados, e o app está pronto para ir às mãos de pessoas de fora.

### Se precisar cortar

Dentro de cada versão, sai primeiro o que está mais para o fim desta lista:

1. Nunca saem: conta certa, base rápida, vigia de quedas, motor de análise, filtros, meio de conexão, igualar condições, primeira leva de gráficos, comparação guiada, cópia de segurança.
2. Podem esperar uma versão: segunda leva de gráficos, painéis próprios, caminho dos dados, diário da reclamação, vários andares, Ctrl+K, etiquetas.
3. Podem ir para depois da 1.0: jogos na nuvem, Prometheus, Raspberry Pi, teste longo de velocidade, kit para a outra casa, janela pequena, cores de destaque.

### Onde cada ideia entrou

| Ideia | Versão |
|---|---|
| Campanhas densas, editar campanha, uso de internet dos testes | 0.6.0 |
| Só cabo ou só Wi-Fi | 0.6.0 nas telas de hoje, completo na 0.7.0 |
| Pausar por um tempo, não medir durante uma chamada, cópia de segurança | 0.6.0 |
| Etiquetas, desfazer, Ctrl+K, colunas à escolha, dados de exemplo, PDF | 0.7.0 |
| Próximo passo, frase do dia, sugestões de limpeza | 0.8.0 |
| Cores, texto, densidade, tema preto, ícone perto do relógio, janela pequena | 0.9.0 |
| Vigia de quedas, tempo para voltar, aviso no computador | 0.6.0 |
| Microcortes até a internet e até o roteador | 0.6.0 |
| Serviços de verdade | 0.6.0 |
| Canal ocupado, ruído, reenvios, saúde do cabo | 0.6.0 |
| Eventos anotados, com antes e depois | 0.6.0 |
| Curva por hora, mais gráficos, filtros, personalização, painéis, exportar imagem | 0.7.0 |
| IPv4 × IPv6, latência por sentido, histórico longo, constância, aproveitamento | 0.7.0 |
| Igualar condições, explicar a diferença | 0.7.0 |
| Comparação guiada, quantos dias faltam, kit para a outra casa | 0.8.0 |
| Placar, preço por Mbps entregue | 0.8.0 |
| Caminho e mudança de rota, uma conexão × várias, interferência | 0.8.0 |
| Detecção de mudança, resumo do mês, reclamação, o plano serve? | 0.8.0 |
| Canais, mesh, andares, antes e depois no mapa | 0.9.0 |
| "Vou jogar", "Vou entrar numa reunião", VPN, jogos na nuvem, MTU | 0.9.0 |
| Aviso no celular, Home Assistant, Raspberry Pi, cartão | 0.9.0 |
| Store, assinatura no Windows | 0.9.0, publicação na 1.0 |
| Teste com pessoas | 0.7.0 (telas de análise) e 1.0 (beta) |
| Comparação pública entre usuários, velocidade por destino | depois da 1.0 |

**Ficou de fora, com motivo:** cruzar quedas com a chuva (exige a localização da pessoa), guardar os nomes das redes vizinhas, medir o tráfego dos outros aparelhos da casa (exige acesso ao roteador) e uma nota única escolhida pelo app.

### O que depende de você

| O quê | Para qual versão |
|---|---|
| Deixar as campanhas rodando, com o cabo ligado sempre que der | 0.6.0 |
| Medir na casa de alguém com outra operadora | 0.8.0 |
| Conta no Partner Center, da Microsoft | 0.9.0 |
| Decidir sobre o certificado que assina o instalador, que costuma ser pago | 0.9.0 |
| Chamar algumas pessoas para testar | 0.7.0 e 1.0 |

## Fase 6 — Distribuição

**Tamanho:** M (parte dela já sai da Fase 1)

- Pacotes finais, AppStream, página de manual, completações.
- Repositório APT assinado e `.deb` de instalação com dois cliques.
- Conta no Partner Center, manifesto MSIX final, WACK no CI, política de privacidade, página da loja, beta por voo de pacote.
- Fluxo de lançamento automático de ponta a ponta.

**Pronto quando:** numa máquina limpa, a instalação por `apt` (com o repositório) e pela Store funciona, e uma versão nova chega sozinha pelos dois canais.

## Fase 7 — Beta e 1.0

**Tamanho:** M

- Beta com amigos e parentes de **operadoras diferentes**, o que também gera as primeiras comparações reais entre operadoras.
- Correções a partir do retorno. Nenhuma função nova.
- Publicação na Microsoft Store.

**Pronto quando:** a lista de verificação de lançamento está completa e a 1.0 está publicada nos dois canais.

## Depois da 1.0

O que era das versões 1.x e veio para antes está no [caminho até a 0.9.0](#o-caminho-até-a-090). Ficam para depois:

| Versão | Tema | O que entra |
|---|---|---|
| 1.1 | Empresas | relatório de SLA, vários pontos de medição, pacote de suporte para o técnico da operadora |
| 1.2 | Rede avançada | dois links com teste de troca, velocidade por destino (depois de um estudo de método) |
| 2.0 | Comunidade | comparação anônima por região, com um desenho de privacidade próprio |

Fora das versões, sem data:

- Debian oficial; PPA para Ubuntu 26.04; Flathub.
- macOS.
- Troca automática de rede Wi-Fi nas comparações A/B (via NetworkManager no Linux).
- Mais provedores de velocidade (LibreSpeed com servidor próprio, Ookla).
