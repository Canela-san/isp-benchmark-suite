# 8. Qualidade de engenharia

O que separa um projeto "que funciona na minha máquina" de um projeto que outras pessoas usam e ajudam a manter.

## 8.1 Convenções

| Assunto | Convenção |
|---|---|
| Código, nomes de variáveis, tabelas e campos | inglês (abre o projeto para contribuidores e combina com as bibliotecas) |
| Interface, documentação de usuário, mensagens de commit, issues | português do Brasil, com tradução para inglês na interface e no README |
| Commits | [Conventional Commits](https://www.conventionalcommits.org/pt-br/) com prefixo em inglês e texto em português: `feat(probes): sonda TCP para alvos que bloqueiam ping`, `fix(storage): migração 0003 perdia notas` |
| Branches | `main` protegido; trabalho em ramos `feat/...`, `fix/...`; *pull request* com CI verde; *squash merge* |
| Estilo Python | `ruff format`; tipagem em todo o código; `dataclasses` imutáveis no domínio |
| Arquivos e pastas | sem acentos e sem espaços |
| Dados de teste | só anonimizados, em `tests/fixtures/` |

## 8.2 Ferramentas

| Ferramenta | Papel |
|---|---|
| `uv` | ambiente, dependências e lockfile (`uv.lock`) |
| `ruff` | lint e formatação |
| `mypy` (modo estrito no núcleo) | checagem de tipos |
| `pytest`, `pytest-qt`, `hypothesis`, `pytest-cov` | testes |
| `pre-commit` | roda ruff, mypy e `typos` antes de cada commit |
| `typos` | erros de digitação no código e na documentação |
| `pip-audit` | vulnerabilidades conhecidas nas dependências |
| MkDocs Material | site da documentação |

## 8.3 Testes

| Camada | O que cobre | Como |
|---|---|---|
| **Unidade** | estatística (percentis, jitter, margem de erro), veredictos, leitura da saída do `iw`, estruturas do Windows, migrações, importador antigo, exportação e importação | valores conhecidos calculados à mão; testes de propriedade com `hypothesis` (ex.: perda sempre entre 0 e 100, p50 ≤ p95); para migrações, um banco criado em cada versão antiga é migrado e comparado |
| **Integração** | uma medição inteira, do runner ao banco | **rede simulada**: adaptadores falsos com latência, perda e quedas configuráveis e semente fixa, para o resultado ser sempre o mesmo |
| **Contrato** | Cloudflare, NDT7 e outros provedores reais | só no job noturno, para que um PR nunca falhe por causa da internet |
| **Interface** | cada tela abre, os fluxos principais funcionam, os *view-models* reagem aos eventos | `pytest-qt` com `QT_QPA_PLATFORM=offscreen`; o mesmo job gera as **capturas de tela** da documentação e da Store, que nunca ficam desatualizadas |
| **Pacotes** | instalar e abrir em sistemas limpos | ver [distribuição](07-distribuicao.md#75-fluxo-de-lançamento) |
| **Manual, antes de cada lançamento** | Wi-Fi real no Linux e no Windows, instalação pela Store, campanha de um dia | lista de verificação em `docs/desenvolvimento/lancamento.md` |

Metas de cobertura: 90% no núcleo (`domain`, `analysis`, `storage`, `runner`) e 70% no total. Cobertura de interface não é meta.

## 8.4 Integração contínua (GitHub Actions)

| Workflow | Quando | O que faz |
|---|---|---|
| `ci.yml` | todo push e PR | ruff, mypy para Linux e Windows, `typos`; testes em Ubuntu e Windows com Python 3.15; cobertura |
| `packages.yml` | push no `main` que mexe no app, e tags `v*` | `.deb` e MSIX construídos e instalados de verdade; rascunho de release na tag |
| `apt.yml` | release publicada | monta, assina e publica o repositório APT; instala por ele em contêineres limpos |
| `nightly.yml` | todo dia | testes de contrato com provedores reais; `pip-audit` |
| `docs.yml` | push no `main` (a partir da Fase 6) | publica o site no GitHub Pages, junto com o repositório APT |

Actions fixadas por hash de commit, e Dependabot (ou Renovate) atualizando Actions e dependências.

## 8.5 Versões e CHANGELOG

- **SemVer:** `MAJOR.MINOR.PATCH`. Antes da 1.0, versões `0.x` podem quebrar compatibilidade.
- **release-please** lê os Conventional Commits, abre um PR de lançamento com o CHANGELOG pronto e cria a tag quando esse PR é aceito.
- As versões do banco, do formato de exportação e da metodologia são independentes da versão do app ([4.9](04-dados.md#49-as-quatro-versões-do-projeto)).
- O estado atual do repositório recebe a tag `legacy-bash` antes da reestruturação, para servir de referência.

## 8.6 Documentação

**Site (MkDocs Material, em português e inglês, no GitHub Pages):**

| Seção | Conteúdo |
|---|---|
| Início | o que é, capturas, botões de instalação |
| Guia do usuário | instalar, primeiro teste, cenários, campanhas, comparar, rede local, relatórios, perguntas frequentes |
| Entendendo os resultados | glossário em linguagem simples, como ler cada gráfico |
| Metodologia | o [capítulo 3](03-metodologia.md) deste plano, mantido atualizado e com a versão da metodologia |
| Dados | dicionário de dados, JSON Schema, exemplos de consultas SQL |
| Linha de comando | referência gerada automaticamente a partir do Typer |
| Privacidade | a política exigida pela Store |
| Desenvolvimento | arquitetura, como contribuir, como lançar, ADRs |

**ADRs (registros de decisão de arquitetura)** em `docs/adr/`, um arquivo por decisão importante, com contexto, decisão, alternativas e consequências. Os primeiros saem direto deste plano:

1. Python + PySide6 (Qt Widgets)
2. SQLite como armazenamento único, fora do repositório
3. Medição sempre num processo separado da interface
4. Cloudflare como provedor padrão de velocidade
5. Repositório APT próprio na 1.0, Debian oficial depois
6. MSIX na Microsoft Store
7. Agendamento pelo sistema operacional, sem processo residente

**README novo:** logo e uma frase; captura ou GIF do app; selos (CI, versão, licença); "Instalar" com o selo da Microsoft Store e o `apt` em destaque; o que ele mede; privacidade em três linhas; links para o site. Versão em inglês em `README.en.md`.

## 8.7 Arquivos de comunidade

- `CONTRIBUTING.md`: preparar o ambiente com `uv`, rodar os testes, padrão de commits, como propor um alvo novo.
- `CODE_OF_CONDUCT.md`: Contributor Covenant em português.
- `SECURITY.md`: relato privado de vulnerabilidades pelo GitHub.
- Modelos de issue: bug (com o "copiar diagnóstico" do app), sugestão, novo alvo de teste.
- Modelo de PR com lista de verificação (testes, documentação, CHANGELOG).
- Rótulos organizados (`area/gui`, `area/probes`, `bom-primeiro-issue`) e GitHub Discussions para dúvidas de usuários.

## 8.8 Segurança

| Risco | Cuidado |
|---|---|
| Comandos do sistema | `subprocess` sempre com lista de argumentos, nunca `shell=True`; endereços de alvos do usuário validados |
| Modo servidor na rede local | só escuta quando o usuário ativa e só em redes privadas; pareamento com código de 6 dígitos mostrado na tela, para ninguém num Wi-Fi público usar o seu computador; desliga sozinho ao fim do teste |
| Arquivo `.ispbench` recebido de outra pessoa | é um banco SQLite, e um SQLite malicioso é um vetor de ataque conhecido. Abrir uma cópia somente leitura, com `PRAGMA trusted_schema=OFF` e o modo defensivo do SQLite (`SQLITE_DBCONFIG_DEFENSIVE`, disponível no Python 3.12+), validar o esquema e o tamanho antes de juntar ao banco principal |
| Cadeia de dependências | `uv.lock` com hashes, `pip-audit` noturno, Actions fixadas por hash, SBOM e checksums em cada lançamento |
| Chaves de publicação | chave GPG do repositório APT e credenciais da Store em *secrets* de um *environment* protegido, acessível só ao workflow de lançamento |

## 8.9 Privacidade e LGPD

- O app processa tudo no computador do usuário. O projeto não recebe dados de ninguém: não há servidor próprio nem telemetria.
- Os provedores do teste de velocidade veem o IP do usuário, como em qualquer teste de internet. A política de privacidade diz quais são e linka as políticas deles.
- O M-Lab publica os resultados com o IP: só é usado com consentimento explícito, que pode ser retirado.
- Botão "apagar todos os meus dados" nas configurações.
- Antes de qualquer exportação, o app mostra o que vai no arquivo.
