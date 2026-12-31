# 3. Metodologia de medição

Este é o coração do projeto. Um app bonito com medição errada é pior que um script feio com medição certa, então a metodologia vem antes do código e vira uma página pública da documentação.

## 3.1 Separar os trechos da conexão

Quando "a internet está ruim", o problema pode estar em três lugares diferentes. Medir cada trecho separadamente é o que permite dizer onde ele está.

```mermaid
flowchart LR
    PC["Seu computador"] -- "trecho 1<br/>Wi-Fi ou cabo" --> R["Roteador<br/>(gateway)"]
    R -- "trecho 2<br/>acesso: fibra, coaxial, rádio..." --> OP["Rede da operadora<br/>(1º salto público)"]
    OP -- "trecho 3<br/>backbone e interconexão" --> NET["Internet<br/>DNS, nuvem, jogos"]
```

| Sintoma | Onde está o problema |
|---|---|
| Latência ou perda alta já até o roteador | Wi-Fi (sinal, interferência, banda) ou cabo |
| Roteador bom, primeiro salto da operadora ruim | Acesso da operadora (última milha) |
| Até a operadora bom, destinos externos ruins | Backbone ou interconexão da operadora |
| Só um destino ruim | Rota para aquele destino (ou o destino limita ping) |

O script atual não mede o roteador diretamente; só aparece como salto 1 do MTR, com 99,9% de perda falsa.

## 3.2 Fases de uma medição

Uma medição segue sempre a mesma sequência, para que medições diferentes sejam comparáveis:

| # | Fase | Duração (perfil Padrão) | O que faz |
|---|---|---|---|
| 0 | Preparação | ~5 s | Pega a trava (só uma medição por vez), lê o contexto (interface, Wi-Fi, VPN), zera os contadores de tráfego, descobre o roteador e o 1º salto da operadora |
| 1 | Latência ociosa | 3 min | Sondas a 1 por segundo para todos os alvos, com início escalonado para não disparar tudo junto |
| 2 | Download | ~15 s | Teste de vazão com **latência sob carga** medida ao mesmo tempo (roteador e um alvo externo, 5 por segundo) |
| 3 | Upload | ~15 s | Idem, no sentido de envio |
| 4 | DNS | ~10 s | Tempo de resposta do DNS do sistema (normalmente o da operadora) e de um DNS público |
| 5 | Rota | ~20 s | Retrato do caminho (traceroute com 3 sondas por salto) para três alvos |
| 6 | Encerramento | ~2 s | Lê o contexto de novo (mudou de banda? de roteador? caiu?), calcula o tráfego de fundo, grava tudo numa transação |

A fase 2 e a fase 3 respondem a uma pergunta que o projeto atual não faz: **a conexão continua boa enquanto alguém está baixando ou enviando algo?** Latência que dispara sob carga (bufferbloat) é a causa mais comum de "o jogo trava quando alguém assiste vídeo".

## 3.3 Perfis

| Perfil | Duração | Fases | Para quê |
|---|---|---|---|
| **Rápido** | ~1 min | 0, 1 (10 s), 2, 3, 6 | "Testar agora" da tela inicial |
| **Padrão** | ~5 min | todas | Unidade das campanhas agendadas |
| **Estabilidade** | 15–60 min | todas, com a fase 1 longa; velocidade no início e no fim; rota no início e no fim | Achar quedas e picos (substitui o uso atual de 20–30 min) |
| **Rede local** | ~2 min | 0, latência até o roteador e o parceiro, vazão na rede local nos dois sentidos, 6 | Comparar Wi-Fi sem a operadora no caminho (ver 3.7) |

A **varredura** (`sweep`, ~20 s) veio depois, para o [mapa da casa](06-aplicativo.md#mapa): 5 s de latência e 5 s de velocidade em cada sentido, com o sinal lido o tempo todo.

## 3.4 Sondas

Todas as sondas são implementadas em Python, dentro do projeto, sem chamar `ping` ou `mtr` e ler texto. Isso garante o mesmo resultado no Linux e no Windows e guarda cada pacote individualmente.

| Sonda | Mede | Linux | Windows | Precisa de administrador? |
|---|---|---|---|---|
| **ICMP (ping)** | latência e perda clássicas | socket ICMP sem privilégio (`icmplib`); depende de `net.ipv4.ping_group_range`, liberado por padrão no Debian 13 e pelo `.deb` do app no Ubuntu ([ADR 0010](../adr/0010-icmp-proprio.md)) | API `IcmpSendEcho2` do sistema, via `ctypes` | não |
| **TCP connect** | tempo para abrir uma conexão (≈ 1 ida e volta); funciona com destinos que bloqueiam ping | `asyncio` | `asyncio` | não |
| **DNS** | tempo de resposta do resolvedor | `dnspython` | `dnspython` | não |
| **HTTPS** | tempo até o primeiro byte, incluindo TLS | `httpx` | `httpx` | não |
| **Rota** | caminho e latência por salto | ICMP com TTL; alternativa: `mtr-tiny` do sistema, se a versão sem privilégio não funcionar | `IcmpSendEcho2` com TTL | não |

Regras comuns: relógio monotônico (`time.perf_counter_ns`) para medir tempo, relógio UTC só para carimbar a hora; tempo limite de 2 s por sonda (passou disso, conta como perda); no máximo 1 sonda por segundo por alvo nas fases ociosas, para não provocar limitação nos destinos.

## 3.5 Catálogo de alvos

O catálogo vira um arquivo versionado dentro do pacote (`targets.toml`), e o usuário pode acrescentar alvos próprios (o servidor da empresa, um servidor de jogo específico).

| ID | Nome na interface | Categoria | Sonda | Observação |
|---|---|---|---|---|
| `gateway` | Seu roteador | local | ICMP | descoberto automaticamente; mede o trecho 1 |
| `isp-edge` | Rede da operadora | acesso | ICMP | 1º salto público depois do roteador, descoberto pela rota; perda aqui não conta como perda real (equipamento costuma limitar ICMP) |
| `cloudflare` | Cloudflare (1.1.1.1) | referência | ICMP + TCP 443 | anycast, servidor no Brasil |
| `google` | Google (8.8.8.8) | referência | ICMP + TCP 443 | anycast |
| `quad9` | Quad9 (9.9.9.9) | referência | ICMP | anycast |
| `nicbr` | NIC.br | nacional | TCP 443 | o ICMP é limitado no destino (ver avaliação, C5), então passa a ser medido por TCP |
| `aws-sa` | Data center em São Paulo (AWS) | nuvem nacional | TCP 443 + ICMP | também é a referência de "jogos em SP" |
| `aws-us` | EUA, Virgínia (AWS) | internacional | TCP 443 + ICMP | qualidade da saída internacional |
| `eu` | Europa, Frankfurt | internacional | TCP 443 | opcional |

**Jogos.** Os IPs da Riot e da Valve não respondem a ping, e servidores de jogo em geral não aceitam conexões TCP de fora. A decisão inicial é mostrar a categoria "Jogos" como **estimativa para servidores em São Paulo**, a partir dos data centers de SP, com esse rótulo explícito. Na fase 2 do roteiro, investigar alvos melhores (a Valve publica a lista de relays da rede Steam, inclusive de São Paulo).

**IPv6.** Se a conexão tiver IPv6, os alvos de referência são medidos nas duas versões, e cada série registra qual foi usada. Muitas operadoras brasileiras entregam IPv6 com rota e qualidade diferentes do IPv4.

## 3.6 Teste de velocidade

O teste de velocidade passa a ser um componente com vários provedores possíveis, todos com o mesmo formato de resultado.

| Provedor | Prós | Contras | Papel |
|---|---|---|---|
| **Cloudflare** (`speed.cloudflare.com`) | servidores no Brasil; o destino é sempre o ponto da Cloudflare mais próximo, então não muda a cada execução; informa operadora e ASN | os endpoints não têm documentação oficial e podem mudar | **padrão** |
| **M-Lab NDT7** | protocolo aberto e documentado, usado em pesquisa | o M-Lab publica os resultados com o IP do usuário; não há cliente Python oficial (o protocolo é simples de implementar) | opcional, só com consentimento explícito |
| **LibreSpeed** | código aberto; dá para hospedar um servidor próprio | poucos servidores públicos no Brasil | opcional |
| **Ookla (CLI oficial)** | é a referência que as operadoras reconhecem | a licença não permite redistribuir | opcional: usado se o usuário instalar por conta própria |
| **Rede local** (modo parceiro) | mede o Wi-Fi sem a operadora | precisa de um segundo computador no cabo | comparação de Wi-Fi |
| **iperf3** | padrão de mercado para rede local | exige um servidor iperf3 | avançado |
| `speedtest-cli` | — | parado desde 2021, impreciso em conexões rápidas | **sai do projeto** |

Regras do teste:

- Duração fixa por sentido (10–15 s), vários fluxos em paralelo (4 a 8), descartando os primeiros 2 s de aquecimento.
- Vazão registrada em intervalos de 250 ms; o resultado é a mediana e o p90 desses intervalos, mais o total de bytes.
- Servidor sempre registrado. Dentro de um cenário, o app usa o mesmo provedor e avisa se o servidor mudou.
- **Consumo de dados.** Quinze segundos de download numa conexão de 500 Mbps transferem quase 1 GB. Uma campanha de 5 medições por dia durante 7 dias passa de 30 GB. O app mostra essa estimativa ao criar a campanha e permite limitar o teste de velocidade a algumas medições por dia. Isso importa para quem usa internet 4G/5G residencial ou via satélite, que costumam ter franquia.

## 3.7 Comparar Wi-Fi do jeito certo

Testar Wi-Fi pela internet tem um teto: o plano. Se o plano é de 500 Mbps e o Wi-Fi 6E entrega 1,2 Gbps dentro de casa, o teste pela internet mostra ~500 nos dois casos e conclui que "empatou". Os seus dados atuais têm o problema oposto: o Wi-Fi ficou abaixo do plano, mas sem dados de sinal e banda não dá para saber por quê.

**Modo parceiro (recomendado).** Um segundo computador, ligado ao roteador por cabo, roda o app em modo "Servidor de teste local" (ou `ispbench serve`, sem tela). O app no computador com Wi-Fi encontra o parceiro sozinho na rede (mDNS) e mede vazão nos dois sentidos, latência e jitter só pelo Wi-Fi.

**Protocolo da comparação guiada:**

1. Mesmo computador, mesmo lugar (o app pede uma foto ou uma descrição do ponto, ex.: "mesa do escritório").
2. Rodadas intercaladas, A, B, A, B..., e não todas de A e depois todas de B. Assim o horário afeta as duas configurações por igual.
3. Pelo menos 5 rodadas de cada.
4. Em cada rodada o app grava sinal (dBm), canal, largura de canal e taxa negociada, e **confere se a conexão está mesmo na banda que o cenário diz**. Se o cenário é "Wi-Fi 6E, 6 GHz" e o computador está conectado em 5 GHz, a medição é marcada e o usuário é avisado.

**Sem parceiro:** o app usa o teste pela internet e mostra a taxa negociada e a latência até o roteador, com o aviso explícito sobre o teto do plano.

## 3.8 Contexto coletado automaticamente

| Dado | Linux | Windows | Sai na exportação? |
|---|---|---|---|
| Tipo de conexão (cabo, Wi-Fi, celular, VPN) | `/sys/class/net`, NetworkManager | `GetAdaptersAddresses` | sim |
| Velocidade do link no cabo | `/sys/class/net/*/speed` | contadores do adaptador | sim |
| Wi-Fi: frequência, banda, canal, largura | `iw dev <if> link` / `info` | `WlanQueryInterface` | sim |
| Wi-Fi: padrão (4, 5, 6, 6E, 7) | tipo de MCS informado pelo `iw` + banda | `dot11PhyType` | sim |
| Wi-Fi: sinal (dBm), taxa de envio e recepção | `iw dev <if> station dump` | `WlanQueryInterface` | sim |
| Nome da rede (SSID) e do ponto de acesso (BSSID) | NetworkManager / `iw` | WlanAPI | **não**, fica só no computador |
| Operadora e ASN | resposta do provedor de velocidade | idem | sim |
| IP público | — | — | **nunca é gravado** |
| Tráfego de fundo (outros programas) | contadores da interface | contadores da interface | sim |
| VPN ativa | rota padrão por `tun`/`wg` | adaptador virtual | sim |
| Economia de energia do Wi-Fi; bateria ou tomada | `iw ... power_save`, `psutil` | `psutil` | sim |
| Sistema, versão do app e da metodologia | | | sim |

Como identificar o padrão do Wi-Fi:

| O `iw` / o Windows informa | Padrão |
|---|---|
| HT (802.11n) | Wi-Fi 4 |
| VHT (802.11ac) | Wi-Fi 5 |
| HE (802.11ax) em 2,4 ou 5 GHz | Wi-Fi 6 |
| HE em 6 GHz (5925–7125 MHz) | Wi-Fi 6E |
| EHT (802.11be) | Wi-Fi 7 |

**Atenção no Windows 11 24H2 em diante:** o sistema só entrega SSID, BSSID e dados do sinal para apps com permissão de **Localização**, inclusive para o `netsh`. O app explica isso no assistente, pede a permissão e, se o usuário recusar, oferece preencher banda e padrão à mão.

## 3.9 Métricas

| Métrica | Definição | Unidade |
|---|---|---|
| Download / upload | mediana da vazão nos intervalos de 250 ms após o aquecimento; também o p90 | Mbps (10⁶ bit/s) |
| % do plano | download ÷ velocidade contratada no cenário | % |
| Latência | tempo de ida e volta por alvo: mínimo, mediana (p50), p95, p99 | ms |
| Jitter | média da diferença absoluta entre tempos consecutivos recebidos (variação de atraso entre pacotes, no espírito da RFC 3550) | ms |
| Perda | sondas sem resposta em 2 s ÷ sondas enviadas | % |
| Rajada de perda | maior sequência de perdas consecutivas | sondas |
| Queda | todos os alvos de referência sem resposta por 5 s ou mais | início e duração |
| Disponibilidade | tempo sem queda ÷ tempo medido | % |
| Latência sob carga | p50 e p95 durante download e durante upload | ms |
| Bufferbloat | latência sob carga (p50) − latência ociosa (p50), com nota de A a F | ms |
| DNS | tempo de resposta do DNS do sistema e de um DNS público | ms |
| Tráfego de fundo | bytes na interface que não vieram do teste, por segundo | Mbps |

Notas iniciais de bufferbloat (a calibrar): **A** < 5 ms, **B** < 30 ms, **C** < 60 ms, **D** < 200 ms, **F** ≥ 200 ms.

O `mdev` do ping, que o README atual chama de jitter, é o desvio padrão da latência. As duas coisas são diferentes, e o app mostra as duas com nomes certos.

## 3.10 Falhas, limitações e medições suspeitas

- **Todo resultado tem um estado:** ok, parcial, falhou ou pulado, com código e mensagem do erro.
- **Sonda perdida = "sem resposta"**, nunca 0 ms. Estatísticas são calculadas só sobre as respostas; se não houve nenhuma, ficam vazias.
- **Suspeita de limitação de ICMP:** perda alta no ping de um alvo, enquanto o TCP para o mesmo alvo e os outros alvos estão limpos. A série é marcada, sai dos veredictos de perda e a interface explica o motivo.
- **Perda em salto intermediário da rota** só é mostrada como problema se continuar até o destino final (é a leitura correta de um MTR).
- **Tráfego de fundo acima de 10% da vazão medida** (ou acima de 5 Mbps nas fases ociosas): a medição recebe o aviso "outros programas usaram a rede".
- **Mudou durante a medição** (ponto de acesso, banda, interface, VPN): a medição é marcada e o evento fica registrado.

## 3.11 Desenho de amostragem

- **Campanhas** distribuem as medições em quatro períodos (madrugada, manhã, tarde, noite) com mais peso no horário de pico (19h–23h), ou o dia inteiro, de hora em hora ou a cada 30 min. Cada uma começa até 15 min depois da hora, por sorteio, para não medir sempre no mesmo minuto.
- Se o computador estava desligado na hora marcada, uma medição roda quando ele voltar, no lugar da última que passou.
- Com o M-Lab, no máximo 4 testes de velocidade automáticos por dia, como pede a [política de uso](https://www.measurementlab.net/aup/) dele.
- **Mínimo para veredicto:** 10 medições, com pelo menos 2 em cada período. No gráfico por hora do dia, horas com menos de 3 medições aparecem apagadas.
- **Mapa de cobertura** (dia × hora) mostra onde faltam dados.
- **Uma medição por vez** no computador. Se duas campanhas coincidirem, a segunda espera na fila.

## 3.12 Comparação estatística

- **A unidade de comparação é o dia, não a medição nem o pacote.** Medições do mesmo dia se parecem, e pacotes da mesma medição mais ainda; contar cada um como independente dá uma falsa sensação de certeza. Até a 0.5.0 a unidade era a medição, e com 48 por dia a margem ficava estreita demais ([12.10](12-analise-e-graficos.md#1210-regras-de-precisão)). Na rede local, com os lados alternados na mesma hora, a unidade continua sendo a medição.
- Para cada métrica, o valor de um lado é a média das medianas diárias, e a diferença entre os lados tem **intervalo de confiança de 95% pelo teste t de Welch**.
- Quando os cenários foram medidos em horários diferentes, a comparação é feita por período e o app avisa ("A foi medido mais de madrugada, B mais à noite").
- Veredicto em palavras:
  - **"A é melhor"**: o intervalo não inclui zero e a diferença passa do limiar prático (por exemplo, 5 ms de latência ou 10% de velocidade);
  - **"Sem diferença relevante"**: o intervalo inteiro fica dentro do limiar;
  - **"Inconclusivo"**: nenhum dos dois;
  - **"Poucos dados"**: medições em menos de 5 dias em algum dos lados.

## 3.13 Veredictos por uso

Limites iniciais, documentados e ajustáveis nas configurações. Cada veredicto diz qual critério falhou ("Regular para jogos: 2,1% de perda à noite").

| Uso | Bom quando |
|---|---|
| Navegação | download p10 ≥ 10 Mbps, latência p95 ≤ 100 ms, perda < 1% |
| Streaming 4K | download p10 ≥ 25 Mbps |
| Chamadas de vídeo | upload p10 ≥ 3 Mbps, latência p95 ≤ 150 ms, jitter ≤ 30 ms, perda < 2%, bufferbloat até C |
| Jogos online | latência p95 até SP ≤ 50 ms, jitter ≤ 10 ms, perda < 0,5%, bufferbloat até B |
| Trabalho remoto e envio de arquivos | upload p50 ≥ 20 Mbps |

Níveis: Ótimo, Bom, Regular, Ruim.

## 3.14 Referência da Anatel

Segundo a [página de indicadores de banda larga fixa da Anatel](https://www.gov.br/anatel/pt-br/dados/qualidade/qualidade-dos-servicos/indicadores-de-qualidade-do-servico-de-banda-larga-fixa-scm), a velocidade instantânea deve atingir pelo menos 40% da contratada em 95% das medições feitas entre 10h e 22h, e a média mensal deve atingir 80%. O app calcula esses dois indicadores sobre as suas medições, com dois avisos fixos na tela:

- não é uma medição oficial (a oficial é feita por entidade credenciada pela Anatel);
- serve como registro para conversar com a operadora ou abrir reclamação.

**Conferido em 31/12/2026:** esses percentuais são da Resolução 574/2011, que o site da Anatel marca como revogada pela 717/2019. A 717 não traz percentual no texto. O app mantém os dois números como referência conhecida e diz isso no relatório.

## 3.15 Versão da metodologia

Cada medição grava um `method_version` (número inteiro). Ele sobe quando muda algo que altera os valores gravados: sondas, alvos de referência, durações, fórmulas. Os limites dos veredictos (3.13) são aplicados na hora de mostrar, não na hora de gravar, então mudá-los não exige nova versão. Ao comparar medições de versões diferentes, o app avisa.
