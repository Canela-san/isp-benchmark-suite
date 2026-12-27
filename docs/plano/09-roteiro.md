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
    F6 --> F7["Fase 7<br/>Polimento e 1.0"]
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

## Fase 6 — Distribuição

**Tamanho:** M (parte dela já sai da Fase 1)

- Pacotes finais, AppStream, página de manual, completações.
- Repositório APT assinado e `.deb` de instalação com dois cliques.
- Conta no Partner Center, manifesto MSIX final, WACK no CI, política de privacidade, página da loja, beta por voo de pacote.
- Fluxo de lançamento automático de ponta a ponta.

**Pronto quando:** numa máquina limpa, a instalação por `apt` (com o repositório) e pela Store funciona, e uma versão nova chega sozinha pelos dois canais.

## Fase 7 — Polimento e 1.0

**Tamanho:** M

- Beta com amigos e parentes de **operadoras diferentes**, o que também gera as primeiras comparações reais entre operadoras.
- Correções a partir do retorno; documentação completa com capturas; README novo.
- Revisão das traduções, tempo de abertura do app, teste final com leitor de tela.
- Remover a pasta `legacy/`.

**Pronto quando:** a lista de verificação de lançamento está completa e a 1.0 está publicada nos dois canais.

## Se precisar cortar escopo da 1.0

Em ordem, do primeiro a sair para o último:

1. NDT7 e iperf3 (Cloudflare e o modo parceiro bastam)
2. Tipo de NAT e nota de chamada (vão para a 1.1)
3. Alvo na Europa e medição dupla IPv4/IPv6
4. Relatório "resumo do período"
5. Comparação "agrupar por dimensão" (fica só cenário contra cenário)
6. Perfil Estabilidade (o Padrão em campanha cobre a maior parte)

O que **não** sai: cenários com título e descrição, contexto do Wi-Fi, falha registrada como falha, comparação com aviso de poucos dados, modo parceiro, diagnóstico guiado, privacidade.

## Depois da 1.0

As versões 1.x trazem as ferramentas novas do [capítulo 11](11-expansao.md#1113-prioridade-e-versões), uma por tema. Cada uma tem o mesmo rito das fases: critério de pronto, testes na rede simulada e metodologia documentada antes de lançar.

| Versão | Tema | O que entra |
|---|---|---|
| 1.1 | Ferramentas | MTU, modo sessão, resumo do mês, horário nobre (a caixa de ferramentas, o verificador e o aviso de DNS já saíram) |
| 1.2 | Casa | canais e vizinhança (o mapa da casa já saiu), roaming e mesh, planejador de plano, cartão para compartilhar |
| 1.3 | Consumidor e empresas | diário da reclamação, relatório para reclamação, relatório de SLA, vários pontos de medição, pacote de suporte |
| 1.4 | Integrações | Prometheus e MQTT, avisos de queda, modo sem tela e `arm64` (Raspberry Pi), teste com e sem VPN, jogos na nuvem |
| 2.0 | Rede e comunidade | dois links, velocidade por destino, comparação comunitária anônima |

Fora das versões, sem data:

- Debian oficial; PPA para Ubuntu 26.04; Flathub.
- PDF nativo.
- macOS.
- Troca automática de rede Wi-Fi nas comparações A/B (via NetworkManager no Linux).
- Mais provedores de velocidade (LibreSpeed com servidor próprio, Ookla).
