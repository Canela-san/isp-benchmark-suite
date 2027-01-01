# 6. Aplicativo desktop

## 6.1 Princípios de uso para quem não é técnico

1. **Um botão resolve o caso comum.** "Testar agora" funciona sem configurar nada; o resto é opcional.
2. **Veredicto primeiro, número depois, detalhe por último.** "Bom para jogos" → "ping p95 de 28 ms" → gráfico de cada sonda.
3. **Cada termo técnico tem um "o que é isso?"** ao lado, em uma frase.
4. **O app detecta o que puder** (cabo ou Wi-Fi, banda, operadora) e só pergunta o que não tem como saber (plano contratado, cômodo).
5. **Nenhuma tela exige terminal**, nem para instalar, agendar ou atualizar.
6. **O app avisa quando o dado é fraco** ("só 3 medições, ainda não dá para concluir") em vez de esconder isso.
7. **Toda ação que muda o sistema** (criar agendamento, pedir permissão de localização) explica o motivo antes.

## 6.2 Mapa de navegação

```mermaid
flowchart LR
    A["Assistente de primeiro uso"] --> I["Início"]
    I --> M["Medir"]
    I --> MAPA["Mapa"]
    I --> C["Cenários"]
    I --> X["Análise"]
    I --> H["Histórico"]
    I --> P["Campanhas"]
    I --> L["Rede local"]
    I --> R["Relatórios"]
    I --> S["Configurações"]
    M --> RES["Resultado"]
    H --> D["Detalhe da medição"]
```

Barra lateral fixa com essas seções e, no topo, o **cenário ativo** (as medições manuais vão para ele).

## 6.3 Assistente de primeiro uso

| Passo | Tela | O que acontece |
|---|---|---|
| 1 | Boas-vindas | O que o app faz, em três frases. Escolha de idioma. |
| 2 | Privacidade | O que é coletado, o que nunca é coletado, quem recebe dados (provedor do teste de velocidade). Consentimento opcional para o M-Lab. |
| 3 | Sua conexão | Detecção automática de tudo o que está ligado: "Você está no cabo, a 1.000 Mbps. Você está no Wi-Fi 6 (5 GHz), sinal bom." A operadora e o roteador também se preenchem sozinhos. No Windows, pedido de permissão de localização com a explicação do porquê. |
| 4 | Seu plano | Velocidade contratada de download e upload, com dica de onde achar (fatura, app da operadora). Pode pular. |
| 5 | Primeiro cenário | Título sugerido a partir das respostas ("Claro · Casa") e o cômodo de agora. Vale para todas as conexões e para a casa inteira. |
| 6 | Primeiro teste | Teste rápido com a tela de medição ao vivo, terminando no resultado. |
| 7 | Próximo passo | Sugestão: "Para saber como sua internet se comporta de verdade, meça 5 vezes por dia durante uma semana." Um clique cria a campanha. |

Se existirem dados antigos (`datasets/*.jsonl`), um passo extra oferece a importação.

## 6.4 Telas

Os esboços abaixo mostram conteúdo e hierarquia, não o visual final.

### Início

```text
┌──────────────┬─────────────────────────────────────────────────────────────┐
│ ISP Bench    │  Cenário ativo: Claro 500 Mega · Wi-Fi 6E · Escritório  ▾   │
│              ├─────────────────────────────────────────────────────────────┤
│ Início       │  ╭──────────────────╮   Última medição: hoje, 20:14         │
│ Medir        │  │  TESTAR AGORA    │   Download 486 Mbps (97% do plano)    │
│ Cenários     │  ╰──────────────────╯   Upload 48 Mbps · Ping 14 ms · 0% perda│
│ Análise      │                                                             │
│ Histórico    │  Jogos ● Ótimo   Chamadas ● Bom   4K ● Ótimo   Trabalho ● Bom │
│ Campanhas    │                                                             │
│ Rede local   │  Últimos 7 dias                                             │
│ Relatórios   │  [download e ping por dia, com faixa de variação]           │
│              │                                                             │
│ Configurações│  Campanha "Semana Claro": 23 de 35 medições  ▓▓▓▓▓▓▓░░░     │
│              │  Próxima medição: hoje, 22:40                               │
└──────────────┴─────────────────────────────────────────────────────────────┘
```

Com mais de uma conexão ligada, uma linha abaixo do botão diz por onde o teste vai medir: todas, uma depois da outra, ou só uma. Quando o cenário já foi medido por mais de uma, blocos lado a lado mostram a velocidade e o ping de cada, e o que vem abaixo (veredictos, avisos, gráficos) é da conexão escolhida ali.

Cada número diz também se ele é o de sempre: uma faixa pequena mostra entre que valores ficam as medições parecidas (mesma conexão, mesmo cenário) e onde a de agora caiu. Depois de algumas horas fora, um cartão conta o que houve nesse tempo: quantas medições, quedas e o que mudou.

A linha **Onde** diz em que cômodo o computador está; o app lembra do último. Com mais de um cômodo medido, "Por cômodo" mostra cada um em blocos, do mais rápido ao mais lento, com "Casa toda" na frente.

### Mapa

Duas partes na mesma tela, trocadas no topo ([ADR 0018](../adr/0018-comodos-e-mapa-da-casa.md) e [ADR 0021](../adr/0021-planta-estruturada.md)). O detalhe está no [capítulo 14](14-planta-e-mapa.md).

- **Planta.** Um editor de planta baixa: ferramentas à esquerda, propriedades à direita, réguas em volta e zoom no cursor. Medidas de qualquer tamanho, ao milímetro, digitadas ao desenhar ou depois. Portas, janelas, cotas, móveis, aparelhos, andares e uma imagem ao fundo. Cada mudança é gravada na hora, com desfazer sem limite curto.
- **Mapa.** Clicar onde o computador está e em **Medir aqui**, ou seguir o passeio de **Medir a casa toda**. As cores mostram um número ou onde dá para chamada, 4K, jogo e trabalho. O painel diz o pior lugar, quanto falta medir, o que mudou desde uma data e como ficaria com o roteador em outro lugar.
- **Mostrar** escolhe o que aparece: Limpo, Essencial, Tudo ou cada coisa por si. A tecla `L` esconde os textos.

O teclado também serve: as setas andam pela planta, Enter mede, e as paredes aparecem numa tabela que se edita. O desenho sai como imagem, SVG ou PDF em escala.

### Medindo

Num teste por várias conexões, a primeira linha mostra qual está sendo medida ("✓ Cabo ● Wi-Fi, conexão 2 de 2").

```text
  Medindo: Claro 500 Mega · Wi-Fi 6E · Escritório                 [Cancelar]

  ✓ Preparação   ✓ Latência   ● Download   ○ Upload   ○ DNS   ○ Rota

  ┌────────────────────────────────────────────────────────────────────┐
  │   412 Mbps                        [curva da vazão em tempo real]    │
  │   Ping durante o download: 31 ms  (sem carga: 14 ms)                │
  └────────────────────────────────────────────────────────────────────┘

  Wi-Fi 6E · 6 GHz · canal 37 · 160 MHz · sinal −54 dBm (bom)
  Dica: durante o teste, evite usar a internet em outros aparelhos.
```

### Resultado

Num teste por várias conexões, começa por elas lado a lado e por uma frase ("Mais rápida nesta coleta: Cabo, com 498 Mbps. Wi-Fi 6 (5 GHz) ficou em 63% disso."). O resto é da conexão escolhida.

Abre com uma frase de resumo ("Sua conexão está boa para tudo, exceto jogos à noite"), seguida de:

- cartões de download, upload, ping, jitter, perda e bufferbloat (nota A–F), cada um com "o que é isso?";
- veredicto por uso (jogos, chamadas de vídeo, streaming 4K, navegação, trabalho remoto) e o critério que pesou;
- onde está o gargalo, usando os trechos da [metodologia](03-metodologia.md#31-separar-os-trechos-da-conexão): "a latência já sobe entre o computador e o roteador: o problema parece ser o Wi-Fi";
- avisos da medição (outros programas usando a rede, VPN, banda diferente da do cenário);
- campo para título e notas da medição.

**Anterior** e **Próxima** (ou as setas do teclado) andam pela lista de onde se veio, com os filtros dela. Em **Mais**, o resultado vira texto ou imagem para mandar a alguém; nem um nem outro leva o nome da casa ou do cômodo.

### Cenários

Lista em cartões (título, descrição, ícone do meio, cor, número de medições, última medição) e o editor:

```text
  Novo cenário                                         [Preencher sozinho]
  Título *       [Claro · Casa                                      ]  ← sugerido
  Descrição      [Roteador novo da operadora, notebook na mesa       ]
  Operadora      [Claro            ▾]   detectada automaticamente
  Plano          Download [500] Mbps   Upload [50] Mbps   (?) onde achar
  Tecnologia     ( ) Fibra  (•) Cabo coaxial  ( ) DSL  ( ) Rádio  ( ) 4G/5G  ( ) Satélite
  Conexão        (•) Todas  ( ) Só cabo  ( ) Só Wi-Fi  ( ) Só celular
  Wi-Fi          Padrão [Wi-Fi 6E ▾]   Banda [6 GHz ▾]   ← só para "Só Wi-Fi"
  Roteador       [TP-Link Archer AXE75             ]
  Lugar          [Casa                             ]   ← o cômodo fica em cada medição
  Computador     [Notebook do trabalho             ]
  Cor            ● ● ● ● ● ●
```

Ações: duplicar (para criar "o mesmo, mas em 5 GHz"), arquivar, exportar.

### Análise

```text
  Comparar   [Claro · Cabo ×]  [Claro · Wi-Fi 6E ×]  [+ adicionar]     Agrupar por: [Cenário ▾]

                        Claro · Cabo     Claro · Wi-Fi 6E   Conclusão
  Download (mediana)    498 Mbps         471 Mbps           sem diferença relevante
  Ping p95              18 ms            29 ms              cabo melhor (11 ms a menos)
  Jitter                1,2 ms           4,8 ms             cabo melhor
  Bufferbloat           A                B                  —
  Medições              24               22                 confiança boa

  Em resumo: para jogos, o cabo é melhor (latência mais estável). Para streaming, tanto faz.

  [Distribuição do ping]  [Velocidade por horário]  [Quedas]  [Rotas]
```

O esboço acima é o da primeira versão. A tela que a substituiu, com filtros, até 6 lados e a galeria de gráficos, está no [capítulo 12](12-analise-e-graficos.md).

Os gráficos mostram a quantidade de medições, faixas de confiança e horários sem dados como lacunas, nunca como linhas ligando pontos distantes. Se os cenários foram medidos em horários diferentes, aparece um aviso.

### Histórico

Tabela com busca e filtros (cenário, período, cômodo, computador, placa de rede, conexão, rede, situação). Uma caixa em cada linha marca medições para dizer o cômodo, mover, desconsiderar ou apagar; o que foi apagado espera 30 dias na lixeira. O detalhe de uma medição mostra:

- linha do tempo da latência por alvo, com quedas e eventos marcados;
- curva do teste de velocidade;
- rota salto a salto, explicando que perda em salto intermediário costuma ser limitação do equipamento;
- contexto (Wi-Fi, interface, servidor do teste);
- título e notas, editáveis.

### Campanhas

- Modelos prontos: "Uma semana, 5 vezes por dia", "Um mês, 3 vezes por dia", "Só horário de pico".
- Estimativa de consumo de dados antes de confirmar, com opção de limitar o teste de velocidade.
- **Mapa de cobertura** (dias × horas) mostrando o que já foi medido e onde faltam dados.
- Próximas medições, pausar, retomar e encerrar.

### Rede local

Assistente do modo parceiro:

1. No computador ligado por cabo: "Ser o servidor de teste" (ou `ispbench serve`).
2. No computador com Wi-Fi: o app encontra o parceiro ("PC da sala, via cabo").
3. Comparação guiada A/B/A/B: "Rodada 3 de 10: conecte-se à rede *Casa-6G* e clique em Continuar". O app só segue quando detecta a banda certa.

### Relatórios

Modelos:

- **Para a operadora:** indicadores no estilo da Anatel, lista de medições com data e hora, quedas registradas e os avisos de que não é medição oficial.
- **Comparação:** dois a quatro cenários lado a lado com a conclusão.
- **Resumo do período:** como foi a conexão no mês.

Saída em HTML autocontido (um arquivo só, com gráficos embutidos), que abre em qualquer navegador e pode ser impresso em PDF. Na 0.7.0, o app gera o PDF sozinho ([12.14](12-analise-e-graficos.md#1214-levar-para-fora)).

### Configurações

| Seção | Conteúdo |
|---|---|
| Geral | idioma, tema (sistema, claro, escuro), pasta dos dados |
| Medição | provedor do teste de velocidade, alvos (ligar, desligar, adicionar), limites dos veredictos |
| Privacidade | o que é coletado, consentimentos, "apagar todos os meus dados" |
| Agendamentos | o que está registrado no sistema, com botão para remover |
| Backup e importação | backup completo, importar `.ispbench`, importar dados antigos |
| Sobre | versões (app, banco, metodologia), licenças de terceiros, "copiar diagnóstico" |

## 6.5 Linguagem e ajuda

| Termo | Explicação na interface |
|---|---|
| Ping (latência) | Tempo que um sinal leva para ir e voltar. Quanto menor, melhor. |
| Jitter | O quanto esse tempo varia. Atrapalha chamadas de vídeo e jogos. |
| Perda de pacotes | Dados que se perdem no caminho e precisam ser reenviados. |
| Bufferbloat | Quanto a internet demora mais para responder quando alguém está baixando ou enviando algo. |
| Mbps × MB/s | O plano é em megabits (Mbps). Programas de download mostram megabytes (MB/s). 1 MB/s = 8 Mbps. |

Números no formato do idioma (486,2 Mbps em português), horários relativos quando ajudam ("há 2 horas") e mensagens de erro que dizem o que fazer ("Sem conexão com a internet. Verifique o cabo ou o Wi-Fi e tente de novo.").

## 6.6 Identidade visual

- **Tokens de design** num único módulo (`gui/theme.py`), do qual saem os temas claro e escuro, a folha de estilo e a paleta do Qt: cores, espaçamentos (múltiplos de 4 px), raios de borda, escala tipográfica (12, 14, 16, 20, 28, 40).
- **Fonte Instrument Sans** (licença OFL), a da identidade visual, embutida, com **algarismos tabulares** nos números que mudam ao vivo, para os dígitos não "dançarem" durante o teste.
- **Ícones Lucide** (licença ISC), em SVG, recoloridos pelo tema.
- **Cores:** base neutra e uma cor de destaque da marca. Cores dos cenários de uma paleta segura para daltônicos (Okabe–Ito). Ótimo, bom, regular e ruim sempre com ícone e texto além da cor.
- **Tema escuro** acompanha o sistema, com opção manual.
- **Movimento discreto** (contagem do número durante o teste, transições curtas), desligado quando o sistema pede menos animação.
- **Ícone do app** desenhado em SVG, exportado em todos os tamanhos que Linux e Windows pedem.
- **Gráficos** com o mesmo estilo em toda parte: eixos com unidade, número de medições visível, sem enfeites, lacunas onde não há dados.

Antes de implementar as telas, vale fazer um protótipo visual das três principais (Início, Medindo, Comparar) para fechar a identidade.

O que ainda falta de movimento, conforto e personalização está no [capítulo 13](13-conforto-e-beleza.md).

## 6.7 Acessibilidade

- Tudo alcançável pelo teclado, com foco visível.
- Nomes acessíveis em todos os controles. Cada gráfico tem o botão "ver como tabela".
- Contraste mínimo WCAG AA nos dois temas.
- Layout que aguenta fonte do sistema em 200%.
- Estado nunca indicado só por cor.
- Teste com leitor de tela: Orca no Linux, Narrador no Windows.

## 6.8 Idiomas

Português do Brasil (padrão) e inglês desde a 1.0. Os textos ficam num catálogo JSON por idioma, com o texto em português como chave, e servem à interface e à análise ([ADR 0013](../adr/0013-traducoes-em-json.md)). O relatório e a linha de comando seguem em português por enquanto. Mais tarde, tradução colaborativa pelo Weblate, que é gratuito para projetos de código aberto e lê JSON.

## 6.9 Integração com o sistema

| | Linux | Windows |
|---|---|---|
| Menu de aplicativos | arquivo `.desktop` | menu Iniciar (pelo pacote MSIX) |
| Loja do sistema | metadados AppStream: o app aparece no GNOME Software, KDE Discover e COSMIC Store com descrição e capturas | página na Microsoft Store |
| Notificações | D-Bus (`org.freedesktop.Notifications`) | notificações do Windows |
| Instância única | abrir o app de novo traz a janela existente para frente | idem |
| Agendamento | timers do systemd do usuário | Agendador de Tarefas |

A instância única usa um socket TCP local (`gui/single_instance.py`) em vez do `QLocalServer`: o módulo de rede do Qt fica fora do pacote, porque depende do Kerberos, que não existe em todas as distribuições.

## 6.10 Linha de comando

A mesma funcionalidade, para quem prefere terminal, scripts e servidores sem tela. Instalada junto com o app.

| Comando | O que faz |
|---|---|
| `ispbench doctor` | verifica se tudo está pronto: ICMP sem privilégio, ferramentas de Wi-Fi, pasta de dados, permissão de localização no Windows |
| `ispbench scenario list / add / edit / archive` | gerencia cenários |
| `ispbench run [--scenario ID] [--profile quick\|standard\|stability\|sweep\|lan] [--room NOME]` | faz uma medição; `--progress json` emite os eventos que a interface lê |
| `ispbench history [--scenario ID] [--since 7d]` | lista medições |
| `ispbench room list / set` | os cômodos medidos, e em qual foi cada medição |
| `ispbench compare ID_A ID_B` | comparação em texto, com os mesmos veredictos da interface |
| `ispbench campaign add / list / pause / remove` | campanhas e seus agendamentos no sistema |
| `ispbench serve` | servidor de teste da rede local (modo parceiro) |
| `ispbench export / import` | `.ispbench`, CSV, JSON |
| `ispbench report SCENARIO [--template operadora\|comparacao\|periodo]` | gera o relatório HTML |
