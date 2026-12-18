# 1. Avaliação do estado atual

Esta avaliação cobre o código (`net_analyzer.sh`, `analise_redes.py`), os dados (`datasets/`, `relatórios/`), a documentação e o histórico do Git até o commit `7643be4`. Os números citados vêm dos 17 registros que estão hoje nos quatro arquivos `.jsonl`.

> **Dados mais novos, que estavam só na máquina de medição.** Depois desta avaliação apareceram mais 165 medições ainda sem commit, num total de 182 em 9 arquivos e com outras duas redes. Elas confirmam tudo o que está abaixo: Riot e Valve com 100% de perda em 182 de 182 execuções; velocidade do link 0 em todas as 120 medições por Wi-Fi; 69 servidores de speedtest diferentes em 170 testes que deram certo, e 12 falhas gravadas como `{}`; perda do NIC.br entre 0,6% e 68%. E há um problema novo: alguns alvos foram gravados como `null`, sem nenhum dado. Esses arquivos também saíram do repositório e estão no backup local.

## 1.1 O que está bom e deve ser mantido

- **A escolha dos alvos tem critério.** DNS anycast como referência, NIC.br para o tráfego nacional, servidores de jogos, nuvem em São Paulo e nos EUA. A seção "Metodologia de Teste de Alvos" do README é a melhor parte do projeto e vira base da documentação de metodologia.
- **Série temporal com uma linha por execução (JSONL).** A ideia de acumular sem reescrever arquivos está certa; o que muda é onde e como isso é guardado.
- **Detecção do link físico.** Avisar quando um cabo negocia 100 Mbps em vez de 1 Gbps é um diagnóstico útil de verdade, e continua no projeto novo.
- **Cuidados que mostram boa intenção:** `trap` para limpar temporários, pings em paralelo, `cd "$(dirname "$0")"` para funcionar no cron, PEP 723 com `uv` no script de análise.
- **Licença MIT e README com seções.** O projeto já nasceu pensando em ser público.

## 1.2 Problemas críticos

São os que invalidam dados ou expõem você. Corrigir antes de qualquer outra coisa.

### C1. Dados pessoais num repositório público

O repositório no GitHub é **público**, e o `.gitignore` tem as linhas que protegeriam os dados comentadas (`# Dataset_*.jsonl`). Por isso os 17 registros guardam, dentro de `speedtest.client`:

- o IP público da sua conexão;
- latitude e longitude aproximadas (geolocalização por IP, em nível de cidade);
- a operadora e a nota dela no Ookla.

O `mtr` ainda grava o nome da máquina, no campo `src`. Apagar os arquivos num commit novo não resolve: eles continuam no histórico. A correção completa exige reescrever o histórico (ver [Fase 0 do roteiro](09-roteiro.md#fase-0--higiene-imediata)).

### C2. Os dados não separam o que você quer comparar

Você quer comparar duas coisas diferentes: **operadoras** (Claro × Vivo) e **meios de conexão** (Wi-Fi 5 × Wi-Fi 6E × cabo). Hoje existe um único campo, `isp`, e ele recebe as duas coisas:

| Valor gravado em `isp` | O que ele realmente representa |
|---|---|
| `Claro_<cidade>_Coaxial` | operadora + cidade + tecnologia de acesso |
| `2G` | Wi-Fi na banda de 2,4 GHz (e a operadora também é a Claro) |
| `5G` | Wi-Fi na banda de 5 GHz, mas o nome confunde com 5G de celular |
| `wifi6` | padrão Wi-Fi 6, banda desconhecida |

Não há título, descrição, plano contratado, roteador, local da casa nem qualquer outro contexto. O gráfico chama tudo de "Provedora", então o cabo da Claro aparece como se fosse uma operadora concorrente do "2G".

### C3. Faltam justamente os dados do Wi-Fi

`/sys/class/net/<interface>/speed` não informa velocidade para placas Wi-Fi. Resultado: **`link_speed_mbps` é 0 em todas as 13 execuções por Wi-Fi.** Banda, canal, largura de canal, padrão (Wi-Fi 4/5/6/6E/7), intensidade do sinal e taxa negociada não são coletados.

Isso tem consequência prática nos dados que você já tem: o "wifi6" mediu entre 21 e 91 Mbps de download, abaixo do "5G" (73 a 182 Mbps). Não dá para saber se foi distância, canal, banda, horário ou servidor do speedtest. Com o cabo, a mesma conexão entregou 312 a 387 Mbps, então a operadora não era o gargalo; algo no Wi-Fi era, e os dados não dizem o quê.

### C4. Dois alvos nunca funcionaram

`Riot_Games_BR` (104.160.152.3) e `Valve_CS2_BR` (103.10.104.1) tiveram **100% de perda em 17 de 17 execuções**. Esses IPs não respondem a ICMP (ping). A métrica de "rota gamer" nunca mediu nada, e ainda assim o script grava `avg: 0` e o `analise_redes.py` carrega esse zero como se fosse latência real (`Ping_Riot_ms`).

### C5. Perda de pacotes que não é perda

O NIC.br (200.160.2.3) mostrou entre **3,4% e 53,5% de perda**, enquanto todos os outros alvos ficaram entre 0% e 1,2% nas mesmas execuções. O padrão é o de um destino que limita respostas ICMP, e não de uma rede perdendo pacotes. O mesmo vale para o salto 1 do MTR (`_gateway` com 99,9% de perda enquanto os saltos seguintes têm 0%): roteadores dão pouca prioridade a mensagens de "TTL expirado". O relatório apresenta esses números como perda real, sem nenhum aviso.

### C6. Speedtest pouco confiável

- **O servidor muda a cada execução:** 13 servidores diferentes em 15 testes que deram certo (Fox Net, Elevar, Amorim, Cabonnet, Netware...). Parte da variação entre execuções vem do servidor sorteado, não da sua conexão.
- **`speedtest-cli` está parado desde 2021** (versão 2.1.3), é de thread única em Python e subestima conexões rápidas. Ele também usa a infraestrutura da Ookla sem ser um cliente oficial.
- **Falhas viram zero.** Duas execuções falharam e gravaram `"speedtest": {}`; a análise transforma isso em 0 Mbps.

## 1.3 Problemas no `net_analyzer.sh`

| Linha | Problema | Consequência |
|---|---|---|
| 4 | `rm -f './relatórios/tmp_*'` entre aspas: o `*` não é expandido | a limpeza dessa pasta nunca funcionou |
| 4, 82–187 | temporários com nome fixo (`tmp_ping_Google_DNS.txt`) na pasta do script e nenhuma trava | uma execução do cron que coincida com uma manual sobrescreve os arquivos da outra e as duas medições se contaminam |
| 9 | data local sem fuso (`2026-04-23_18-10-11`) | ambíguo para quem mede em outro fuso; o speedtest grava UTC, o script grava horário local, e nada diz isso |
| 12 | interface = primeira rota `default` | com VPN, Docker ou duas interfaces, escolhe a errada |
| 13–24 | velocidade do link só via `/sys` | Wi-Fi sempre 0 (ver C3) |
| 48–60 | `sudo apt-get install` no meio da medição | trava no cron esperando senha; só funciona em Debian/Ubuntu; instala coisas no sistema sem perguntar |
| 101–109 | `ping` e `mtr` rodando ao mesmo tempo, 1 por segundo, para os mesmos hosts | dobra o ICMP enviado e piora o rate limit dos destinos (C5) |
| 107 | MTR com 1800 ciclos por alvo | mede a rota 1800 vezes; a rota muda raramente e isso repete o que o ping já mede |
| 135–145 | estatísticas extraídas do texto do `ping` com `grep`/`awk` | depende do formato de saída e do idioma; quando falha, grava `0` em vez de "sem dado" |
| 26–27 | um arquivo por nome digitado | um erro de digitação cria um dataset novo; espaços ou acentos no nome viram nomes de arquivo |
| 66–168 | o relatório Markdown é a fonte, não um derivado | 806 linhas depois de 6 execuções, cresce sem limite e duplica os dados do JSONL |
| 29–46 | `declare -A` itera em ordem aleatória | a ordem das seções muda a cada relatório |
| — | só Linux (`ip`, `/sys`, `apt`, saída do `ping` do iputils) | impossível levar para Windows sem reescrever |

## 1.4 Problemas no `analise_redes.py`

| Linha | Problema |
|---|---|
| 20 | `glob('./datasets/...')` relativo: só funciona rodando da raiz do projeto |
| 38–46 | ausência de dado vira `0`; só usa Google DNS (latência e perda) e Riot (que é sempre 0) |
| 62 | filtra download 0 só para o primeiro gráfico; os outros usam as execuções que falharam |
| 75 | `errorbar=None` esconde a variação; o leitor vê uma barra e acha que é um número firme, quando são 3 a 6 execuções |
| 84 | boxplot de médias por execução: a variação dentro de cada execução (o jitter real) não aparece |
| 90 | gráfico "Lag por Horário do Dia" com 3 a 6 pontos por grupo: a curva sugere uma tendência que os dados não sustentam |
| 99 | `dpi=600` numa figura de 20×6 polegadas gera uma imagem de 12000×3600 pixels |
| 103 | `plt.show()` bloqueia e falha em máquina sem tela |
| — | `pandas` + `seaborn` para 17 linhas; sem funções, sem parâmetros, sem testes |

## 1.5 Repositório e documentação

- **README em português de Portugal** ("ficheiros", "monitorização", "deteta", "efémero") num projeto escrito em português do Brasil.
- O README promete coisas que o código não faz: "jitter" (o script só tem o `mdev` do ping, que é desvio padrão) e "execução segura em paralelo" (não há trava).
- Pasta com acento (`relatórios/`) causa problema em ZIP, Windows e algumas ferramentas.
- Instalação recomendada com `curl ... | sh`.
- Commits repetidos ("Adicionado dados em Json acumulativo" quatro vezes, "script principal" duas) e dados misturados com código no mesmo commit.
- Sem versão, tags, CHANGELOG, testes, CI, lint ou modelo de issue.

## 1.6 Conclusão: reescrever, aproveitando as ideias

Remendar o Bash não leva aonde você quer chegar. Ele não roda no Windows, o parsing de texto é frágil e uma interface gráfica precisa de uma biblioteca por baixo. A proposta é reescrever em Python e levar junto o que tem valor:

| Leva para o projeto novo | Fica no histórico |
|---|---|
| Critérios de escolha dos alvos e o texto de metodologia do README | `net_analyzer.sh` e `analise_redes.py` (vão para `legacy/` e depois saem) |
| Detecção de link físico, agora também para Wi-Fi | MasterLogs em Markdown (relatórios passam a ser gerados sob demanda) |
| As medições antigas, importadas para o formato novo e sem dados pessoais | Os arquivos `.jsonl` (depois de importados) |
| Ideia de medir em horários distribuídos (o crontab do README) | Instalação de dependências com `sudo` dentro do script |
