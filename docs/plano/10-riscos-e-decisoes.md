# 10. Riscos e decisões em aberto

## 10.1 Riscos

| # | Risco | Chance | Impacto | Como reduzir |
|---|---|---|---|---|
| R1 | Os endpoints de velocidade da Cloudflare mudarem ou passarem a limitar o uso | média | alto | provedores atrás de uma interface comum; NDT7 como alternativa pronta; teste de contrato noturno avisa no mesmo dia |
| R2 | Empacotar Python + Qt em MSIX esbarrar em algo (alias de execução, Agendador de Tarefas, certificação) | média | alto | esqueleto empacotado na Fase 1, antes de existir código de verdade |
| R3 | Escopo grande para uma pessoa | alta | alto | fases com critério de pronto, lista de cortes, lançar `0.x` de linha de comando cedo |
| R4 | Medições contaminadas por outros aparelhos da casa | alta | médio | o app mede o tráfego do próprio computador e marca a medição; muitas medições em horários distribuídos; explicar o limite na documentação |
| R5 | Python não conseguir saturar uma rede local acima de 1 Gbps (Wi-Fi 6E/7) | média | médio | vários fluxos em threads; medir o limite no início da Fase 5; iperf3 como alternativa |
| R6 | Windows só entregar dados do Wi-Fi com permissão de localização | certa | médio | explicação no assistente; preenchimento manual de banda e padrão se o usuário recusar |
| R7 | Traceroute sem privilégio não funcionar com `icmplib` no Linux | média | baixo | usar `mtr-tiny` ou `tracepath` do sistema (dependência recomendada no `.deb`) |
| R8 | ICMP sem privilégio desligado em alguma distribuição (`ping_group_range`) | baixa | médio | `ispbench doctor` detecta e explica; sondas TCP como alternativa |
| R9 | Reprovação na certificação da Store | média | médio | WACK no CI; voo de pacote antes do lançamento público; política de privacidade desde o início |
| R10 | Pacote grande (100–150 MB com o Qt) | certa | baixo | excluir módulos do Qt que não são usados (WebEngine, 3D, multimídia); comparar com `pyside6-deploy` |
| R11 | Limites dos veredictos parecerem arbitrários | média | médio | documentados com fonte (ex.: ITU-T G.114 para voz), ajustáveis nas configurações, calibrados com os dados do beta |
| R12 | Regra da Anatel mudar | baixa | baixo | conferir o regulamento antes de cada lançamento; percentuais num arquivo de configuração, não no código |
| R13 | As ferramentas novas tirarem o foco da 1.0 | alta | alto | cada versão até a 0.9.0 tem um tema, blocos que funcionam sozinhos e uma lista do que sai primeiro ([cap. 9](09-roteiro.md#se-precisar-cortar)); a 1.0 não ganha função nova |
| R14 | O diagnóstico guiado culpar o trecho errado | média | alto | árvore de decisão versionada e testada na rede simulada; "provavelmente" quando a evidência é fraca; os números que levaram à conclusão sempre visíveis |
| R15 | O vigia de quedas gastar bateria, processador ou internet demais | média | médio | opcional; meta de menos de 1% de processador e cerca de 20 MB por dia; resumo por minuto em vez de cada sonda; para na bateria, se a pessoa quiser |
| R16 | Muitos filtros e gráficos assustarem quem não é técnico | alta | alto | dois níveis de tela: painel pronto primeiro, ajustes escondidos; teste com pessoas antes de lançar a 0.7.0 |
| R17 | Destinos descartarem a sonda rápida de microcortes, e o app acusar a operadora | média | alto | estudo curto antes; comparar com um segundo destino e com o roteador; na dúvida, o número fica vazio |
| R18 | A pessoa fatiar os dados até achar uma diferença que não existe | alta | alto | margem por dia, ajuste pelo número de métricas, filtros escritos no gráfico e no relatório ([12.10](12-analise-e-graficos.md#1210-regras-de-precisão)) |
| R19 | O app ficar lento com meses de campanhas densas | certa sem a base rápida | alto | resumo pronto por medição, contas fora da tela e metas testadas na CI ([12.12](12-analise-e-graficos.md#1212-fluidez)) |
| R20 | O editor de planta crescer até virar um programa de arquitetura | alta | alto | etapas que funcionam sozinhas, um mínimo para lançar e uma lista do que não entra ([14.16](14-planta-e-mapa.md#1416-ordem-de-entrega), [14.18](14-planta-e-mapa.md#1418-o-que-fica-de-fora)) |
| R21 | Muitas ferramentas assustarem quem só quer rabiscar a casa | média | alto | rabiscar continua funcionando como hoje; propriedades só aparecem quando algo é selecionado; padrões que servem para quase todo mundo |
| R22 | A conversão das plantas antigas mudar o desenho ou tirar um ponto do lugar | baixa | alto | cópia de segurança antes, testes com plantas de cada versão, comparação do desenho antes e depois |
| R23 | O peso dos materiais dar uma cor convincente e errada | média | alto | estudo com medições de verdade antes; o número medido sempre à vista; onde falta medir, a cor some |

## 10.2 Decisões em aberto

Estas dependem de você. As recomendações já estão refletidas no resto do plano; se a sua resposta for outra, os capítulos indicados mudam.

**Situação em dezembro de 2026:** D1 foi feita na Fase 0 (o histórico foi reescrito e os dados guardados fora do repositório). D2 a D7 e D9 seguiram a recomendação, e as que viraram código estão nos [ADRs](../adr/README.md). Só a **D8** continua em aberto.

| # | Decisão | Recomendação | Por que importa | Afeta |
|---|---|---|---|---|
| D1 | Reescrever o histórico do Git para tirar IP, coordenadas e nome da máquina | **sim, antes de tudo** | é o único jeito de tirar esses dados do GitHub; exige *force push*. O repositório tem 0 forks e 0 estrelas, então só quem clonou mantém uma cópia. | Fase 0 |
| D2 | Nome do app e identificador | projeto continua "ISP Benchmark Suite"; app "ISP Bench"; comando e pacote `ispbench`; ID `io.github.canela_san.ISPBench` | o nome aparece na Store, no `apt` e no menu do sistema; trocar depois é caro (reserva de nome na Store, nome de pacote) | capítulos 6 e 7 |
| D3 | Python + PySide6 com Qt Widgets | sim | define todo o resto da arquitetura e do empacotamento | capítulos 5 e 7 |
| D4 | Licença | manter MIT | compatível com PySide6 (LGPL), com a Store e com o Debian | — |
| D5 | Idioma do código e dos commits | código em inglês; interface, documentação e commits em português | atrair contribuidores sem afastar o público brasileiro | capítulo 8 |
| D6 | Provedor padrão de velocidade | Cloudflare; M-Lab só com consentimento | precisão, servidor estável entre medições e privacidade | capítulo 3 |
| D7 | Sistemas suportados na 1.0 | Debian 12/13, Ubuntu 24.04/26.04, Windows 10 22H2/11 | define a matriz de build e de testes | capítulo 7 |
| D8 | Plano contratado nos testes de abril | **preciso que você informe** | sem ele os cenários importados não calculam "% do plano" | capítulo 4 |
| D9 | Ordem das versões | coleta (0.6.0) → análise (0.7.0) → casa (0.8.0) → decisão e acabamento (0.9.0) → 1.0. A casa trocou de lugar com a decisão em 30/12/2026, depois do uso de verdade | define o que chega primeiro; pode mudar com o retorno de quem usa | capítulos 9, 11, 12 e 14 |

## 10.3 O que fica a critério de quem implementar

Decisões pequenas que não mudam o que será construído e podem ser tomadas durante o trabalho, registrando num ADR quando fizer sentido:

- ~~PyInstaller ou `pyside6-deploy`/Nuitka~~: PyInstaller ([ADR 0009](../adr/0009-pyinstaller.md)).
- ~~`aptly` ou `reprepro` para o repositório APT~~: `apt-ftparchive`, que já vem no Debian ([ADR 0005](../adr/0005-repositorio-apt-proprio.md)).
- Nomes exatos de classes, módulos e comandos da linha de comando.
- Paleta exata e ícone, a partir do protótipo visual da Fase 4.
- Duração exata de cada fase da medição, desde que documentada e acompanhada de `method_version`.
