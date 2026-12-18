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

## Fase 1 — Fundação e esqueleto empacotado

**Tamanho:** M

- `pyproject.toml`, estrutura `src/`, `uv`, `ruff`, `mypy`, `pytest`, `pre-commit`.
- CI em Ubuntu e Windows.
- Modelos de domínio, esquema SQLite, sistema de migrações com backup, repositórios.
- Importador dos dados antigos com fixtures anonimizadas ([4.8](04-dados.md#48-importação-dos-dados-antigos)).
- **Esqueleto empacotado:** `ispbench --version`, `ispbench doctor` (verifica ICMP sem privilégio, ferramentas de Wi-Fi, pasta de dados) e uma janela PySide6 vazia, gerados como `.deb` e MSIX pelo CI e instalados em Debian/Ubuntu limpos e num Windows limpo. Comparar PyInstaller e `pyside6-deploy`. Testar uma tarefa do Agendador chamando o *alias* do MSIX.
- ADRs 1 a 7 escritos.

**Pronto quando:** CI verde nos dois sistemas; `ispbench import-legacy` importa os 17 registros seguindo as regras do capítulo 4; o esqueleto instala, abre e é executado pelo agendador no Linux e no Windows.

## Fase 2 — Motor de medição e linha de comando

**Tamanho:** G

- Sondas: ICMP (Linux e Windows), TCP, DNS, HTTPS, rota.
- Contexto: interfaces, gateway, Wi-Fi (Linux e Windows, com a permissão de localização), tráfego de fundo, VPN.
- Teste de velocidade: Cloudflare e a interface comum de provedores; NDT7 como opcional.
- Runner: fases, perfis Rápido, Padrão e Estabilidade, trava, eventos de progresso, detecção de quedas, marcas de medição suspeita.
- Linha de comando: `scenario`, `run`, `history`, `export`, `doctor`.
- Rede simulada para os testes de integração.
- Investigar alvos melhores para jogos e fechar o catálogo da metodologia versão 1.

**Pronto quando:** `ispbench run --profile standard` produz medições completas, com a mesma estrutura no Linux e no Windows; nenhum valor ausente vira zero; os testes de integração rodam sem internet.

A partir daqui o projeto já é útil para quem usa terminal. Vale lançar uma `0.x` só com a linha de comando.

## Fase 3 — Análise, comparação e relatórios

**Tamanho:** M

- Estatística, veredictos por uso, nota de bufferbloat, indicadores no estilo Anatel.
- Comparação com bootstrap, por período do dia, com os veredictos em palavras.
- Exportação `.ispbench`, CSV e JSON (com JSON Schema); importação com as proteções do [capítulo 8](08-engenharia.md#88-segurança).
- Relatório HTML.
- Primeira versão do site, com a página de metodologia.

**Pronto quando:** comparar os cenários importados dos dados antigos dá conclusões corretas (incluindo "poucos dados"); o relatório abre em qualquer navegador; exportar e importar devolve exatamente os mesmos dados.

## Fase 4 — App desktop

**Tamanho:** G

- Protótipo visual das telas Início, Medindo e Comparar; fechar tokens, tema e ícone a partir dele.
- Assistente de primeiro uso, Início, Medindo, Resultado, Cenários, Histórico e detalhe, Comparar, Configurações.
- Português e inglês; revisão de acessibilidade.

**Pronto quando:** três pessoas que não usam terminal instalam o app, fazem o primeiro teste e criam um segundo cenário sem ajuda.

## Fase 5 — Campanhas e rede local

**Tamanho:** M

- Agendamento (systemd e Agendador de Tarefas), tela de campanhas, mapa de cobertura, estimativa de consumo de dados, notificações.
- Modo parceiro: servidor, descoberta por mDNS, pareamento por código, comparação guiada A/B/A/B com verificação de banda.

**Pronto quando:** uma campanha de 7 dias roda sozinha nos dois sistemas, inclusive com o computador desligado em alguns horários; a comparação guiada Wi-Fi 5 × Wi-Fi 6E funciona do começo ao fim.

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
2. Alvo na Europa e medição dupla IPv4/IPv6
3. Relatório "resumo do período"
4. Comparação "agrupar por dimensão" (fica só cenário contra cenário)
5. Perfil Estabilidade (o Padrão em campanha cobre a maior parte)

O que **não** sai: cenários com título e descrição, contexto do Wi-Fi, falha registrada como falha, comparação com aviso de poucos dados, modo parceiro, privacidade.

## Depois da 1.0

- Debian oficial; PPA para Ubuntu 26.04; Flathub.
- `arm64` e modo sem tela para um Raspberry Pi medir 24 horas por dia.
- PDF nativo.
- macOS.
- Troca automática de rede Wi-Fi nas comparações A/B (via NetworkManager no Linux).
- Mais provedores de velocidade (LibreSpeed com servidor próprio, Ookla).
- Comparação comunitária opcional entre operadoras por região, anônima e agregada. Precisa de um desenho de privacidade próprio antes de qualquer código.
