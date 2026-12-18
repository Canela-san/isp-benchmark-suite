<p align="center">
  <img src="src/ispbench/gui/resources/icon.svg" width="96" alt="Ícone do ISP Bench">
</p>

<h1 align="center">ISP Bench</h1>

<p align="center">
  Mede a qualidade da sua internet ao longo do tempo e compara operadoras, planos e meios de conexão.
</p>

<p align="center">
  <a href="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/ci.yml"><img src="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/packages.yml"><img src="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/packages.yml/badge.svg" alt="Pacotes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-blue" alt="Licença MIT"></a>
</p>

> **Em desenvolvimento.** A versão 0.1 é a base do aplicativo: instala, abre, verifica o computador e importa as medições da ferramenta antiga. O teste de internet chega na próxima etapa. O plano completo está em [`docs/plano/`](docs/plano/README.md).

## O que ele faz

- **Cenários com título e descrição.** "Claro 500 Mega · Wi-Fi 6E · Escritório" é um cenário; cada medição pertence a um e pode ter notas próprias. Assim dá para comparar operadoras (Claro × Vivo) e meios (cabo × Wi-Fi 5 × Wi-Fi 6E) sem misturar as duas coisas.
- **Medição honesta** *(próxima etapa)*: latência com a rede parada e durante o download, rajadas de perda, quedas, DNS e velocidade, separando o trecho até o roteador, até a operadora e até a internet. Falha fica registrada como falha, nunca como zero.
- **Comparações com estatística** *(próxima etapa)*: por operadora, meio e horário, com aviso quando ainda há poucos dados.
- **Privacidade:** os dados ficam no seu computador. IP público e coordenadas não são guardados; o nome da rede Wi-Fi nunca é exportado. Sem telemetria.

## Instalar

**Linux (Debian 12 e 13, Ubuntu 22.04, 24.04 e 26.04, Pop!_OS, Mint).** A partir da primeira versão publicada, num terminal:

```bash
sudo wget -qO /usr/share/keyrings/ispbench.gpg https://canela-san.github.io/isp-benchmark-suite/ispbench.gpg
sudo wget -qO /etc/apt/sources.list.d/ispbench.sources https://canela-san.github.io/isp-benchmark-suite/ispbench.sources
sudo apt update
sudo apt install ispbench
```

Depois o ISP Bench aparece no menu de aplicativos, e as versões novas chegam pelo atualizador do sistema.

**Windows 10 e 11:** pela Microsoft Store, quando a primeira versão for publicada.

## Usar pela linha de comando

```bash
ispbench doctor                          # verifica se este computador está pronto para medir
ispbench import-legacy Dataset_*.jsonl   # importa as medições do net_analyzer.sh
ispbench scenario list                   # lista os cenários e quantas medições cada um tem
```

## Desenvolver

Precisa só do [uv](https://docs.astral.sh/uv/); ele baixa o Python 3.15 sozinho.

```bash
git clone https://github.com/Canela-san/isp-benchmark-suite.git
cd isp-benchmark-suite
uv sync --all-extras
uv run ispbench-gui
```

`scripts/check.sh` roda as mesmas verificações da CI. Convenções e como gerar os pacotes estão em [CONTRIBUTING.md](CONTRIBUTING.md).

## Onde está cada coisa

| Pasta | O quê |
|---|---|
| `src/ispbench/` | o aplicativo: domínio, banco, importador, linha de comando e interface |
| `tests/` | testes; os dados de exemplo em `tests/fixtures/` são anonimizados |
| `packaging/` | PyInstaller, `.deb`, repositório APT e MSIX da Microsoft Store |
| `docs/plano/` | avaliação do projeto antigo e plano completo da reestruturação |
| `docs/adr/` | decisões de arquitetura, uma por arquivo |
| `legacy/` | a ferramenta antiga em Bash, até a 1.0 (também na tag [`legacy-bash`](https://github.com/Canela-san/isp-benchmark-suite/tree/legacy-bash)) |

## Licença

[MIT](LICENSE). O pacote leva o Qt (PySide6) sob a LGPL-3.0.
