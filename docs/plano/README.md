# Plano de reestruturação do ISP Benchmark Suite

> 17/12/2026 · proposta para revisão

## Resumo

Hoje o projeto é um script Bash que roda `ping`, `mtr` e `speedtest-cli` e acumula os resultados em arquivos JSONL e Markdown, mais um script Python que gera três gráficos. A ideia é boa e os alvos foram escolhidos com critério. O formato dos dados, porém, não consegue responder às perguntas que o projeto quer responder:

- **"A operadora A é melhor que a B?" e "o Wi-Fi 6E é melhor que o Wi-Fi 5?" caem no mesmo campo** (`isp`), sem título, sem descrição e sem nenhum dado do Wi-Fi: a velocidade do link é 0 em todas as 120 medições por Wi-Fi.
- **Dois dos oito alvos nunca responderam** (100% de perda em 182 de 182 execuções), e um terceiro mostra perda que vem de limitação de ping no destino, não da sua rede.
- **O servidor do speedtest muda a cada execução:** 69 servidores diferentes em 170 testes bem-sucedidos.
- **O repositório é público e os datasets incluem o seu IP público, coordenadas aproximadas e o nome da máquina.**

A proposta é refazer o projeto como um aplicativo desktop em **Python com PySide6 (Qt 6)**, apoiado numa biblioteca de medição própria que roda igual no Linux e no Windows. Os dados vão para um banco **SQLite** organizado em **cenários com título e descrição**. A metodologia fica documentada e versionada, e a distribuição sai por **repositório APT** e **Microsoft Store**.

## Decisões principais

| Tema | Decisão | Detalhes |
|---|---|---|
| Linguagem e interface | Python 3.15 com PySide6 (Qt Widgets) e gráficos `pyqtgraph` | [cap. 5](05-arquitetura.md) |
| Estrutura | biblioteca `ispbench` + linha de comando + app desktop sobre o mesmo núcleo; a medição roda sempre num processo separado | [cap. 5](05-arquitetura.md) |
| Medição | sondas próprias em Python (ICMP, TCP, DNS, HTTPS, rota), sem ler texto de `ping`/`mtr`; latência sob carga; três trechos da conexão medidos separadamente | [cap. 3](03-metodologia.md) |
| Velocidade | Cloudflare por padrão; M-Lab opcional com consentimento; modo parceiro na rede local para comparar Wi-Fi; `speedtest-cli` sai | [cap. 3](03-metodologia.md#36-teste-de-velocidade) |
| Dados | SQLite fora do repositório, esquema versionado, cada sonda guardada, falha nunca vira zero | [cap. 4](04-dados.md) |
| Organização | **Cenário** (título, descrição, operadora, plano, meio, Wi-Fi, roteador, casa) → **Medição** (o que foi observado, com notas próprias) | [cap. 2](02-produto.md#24-conceitos) |
| Privacidade | IP público e coordenadas nunca gravados; SSID e BSSID nunca exportados; sem telemetria | [cap. 4](04-dados.md#47-privacidade-campo-a-campo) |
| Linux | `.deb` com Qt embutido num repositório APT próprio e assinado na 1.0; Debian oficial como objetivo seguinte | [cap. 7](07-distribuicao.md) |
| Windows | MSIX na Microsoft Store (conta individual gratuita; a Store assina e atualiza) | [cap. 7](07-distribuicao.md#74-windows-microsoft-store) |
| Agendamento | timers do systemd e Agendador de Tarefas, criados pelo app; nada fica rodando sem medição | [cap. 5](05-arquitetura.md#53-agendamento) |
| Análise | filtros, até 6 lados, galeria de gráficos personalizáveis, margem de erro por dia; a mesma conta no app, no relatório e no terminal | [cap. 12](12-analise-e-graficos.md) |
| Uso no dia a dia | menos cliques, nada perdido, campanhas que não atrapalham, aparência do jeito da pessoa | [cap. 13](13-conforto-e-beleza.md) |
| Planta e mapa | editor de planta baixa com medidas ao milímetro, zoom, edição e tela limpa; mapa que diz onde o Wi-Fi serve e o que mudar | [cap. 14](14-planta-e-mapa.md) |
| Crescimento | 0.6.0 coleta, 0.7.0 análise, 0.8.0 casa, 0.9.0 decisão entre operadoras e acabamento; depois a 1.0 | [cap. 9](09-roteiro.md#o-caminho-até-a-090) e [cap. 11](11-expansao.md) |

## Capítulos

1. [Avaliação do estado atual](01-avaliacao.md): o que está bom, o que está errado, com evidências dos seus próprios dados
2. [Visão do produto](02-produto.md): para quem, quais perguntas responde, conceitos, princípios, escopo
3. [Metodologia de medição](03-metodologia.md): o que medir, como, e como comparar com honestidade
4. [Modelo de dados e formatos](04-dados.md): banco, exportação, privacidade, importação dos dados antigos
5. [Arquitetura do software](05-arquitetura.md): tecnologias, camadas, estrutura de pastas, dependências
6. [Aplicativo desktop](06-aplicativo.md): telas, assistente, identidade visual, acessibilidade
7. [Empacotamento e distribuição](07-distribuicao.md): `apt`, Microsoft Store, fluxo de lançamento
8. [Qualidade de engenharia](08-engenharia.md): convenções, testes, CI, documentação, segurança
9. [Roteiro](09-roteiro.md): fases, critérios de pronto, o que cortar se precisar
10. [Riscos e decisões em aberto](10-riscos-e-decisoes.md): o que pode dar errado e o que depende de você
11. [Expansão](11-expansao.md): ferramentas novas para gamers, trabalho remoto, famílias, consumidores, técnicos e empresas, e em que versão cada uma entra
12. [Análise, gráficos e comparações](12-analise-e-graficos.md): filtros, gráficos, personalização, regras de precisão e metas de velocidade
13. [Conforto e beleza](13-conforto-e-beleza.md): o que muda no uso do dia a dia, no visual e na personalização, a partir de uma revisão tela por tela
14. [Planta e mapa da casa](14-planta-e-mapa.md): o editor de planta baixa, a tela sem excesso de texto e o mapa que ajuda a decidir

## Por onde começar a leitura

- **Visão geral rápida:** este resumo, o [capítulo 1](01-avaliacao.md) e o [roteiro](09-roteiro.md).
- **O que vem agora:** o [caminho até a 0.9.0](09-roteiro.md#o-caminho-até-a-090) e a [planta e o mapa da casa](14-planta-e-mapa.md).
- **Para decidir:** [decisões em aberto](10-riscos-e-decisoes.md#102-decisões-em-aberto).
- **A parte mais importante tecnicamente:** a [metodologia](03-metodologia.md). Um app bonito que mede errado não serve para comparar nada.
