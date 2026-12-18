# Novidades

Todas as mudanças relevantes, da mais nova para a mais antiga. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [0.1.0] - 2026-12-18

A base do aplicativo: instala, abre, verifica o computador e importa as medições da ferramenta antiga. O teste de internet chega na próxima versão.

### Adicionado

- Base do novo ISP Bench em Python 3.15, com PySide6 6.12.
- Banco SQLite com o esquema completo da versão 1 (cenários, medições, latência, velocidade, rotas, eventos, campanhas e alvos), migrações automáticas e backup antes de migrar.
- `ispbench import-legacy`: importa as medições do `net_analyzer.sh` sem IP, coordenadas, nome da máquina nem distância até o servidor. Falhas continuam falhas: alvo sem resposta não vira 0 ms e speedtest vazio não vira 0 Mbps. Importar de novo só acrescenta as medições novas.
- `ispbench doctor`: verifica pasta de dados, SQLite, ping sem administrador, ferramentas de Wi-Fi e de rota, agendador e a forma de instalação.
- `ispbench scenario list`.
- Janela do aplicativo com tema claro e escuro, mostrando a verificação do computador.
- Pacote `.deb` para Debian 12 e 13 e Ubuntu 22.04, 24.04 e 26.04, com repositório APT assinado, e MSIX da Microsoft Store com a linha de comando pelo *alias* `ispbench.exe`, construídos e testados pela CI.

### Mudado

- A ferramenta antiga (`net_analyzer.sh` e `analise_redes.py`) foi para `legacy/`; o estado dela está na tag `legacy-bash`.

### Removido

- Os dados de medição (`datasets/` e `relatórios/`) saíram de todo o histórico do Git, porque tinham IP público, coordenadas e o nome da máquina.

[Não lançado]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v0.1.0
