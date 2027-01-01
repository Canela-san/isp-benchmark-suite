# 5. Arquitetura do software

## 5.1 Linguagem e interface: Python + PySide6 (Qt 6)

Python é uma boa escolha: você já conhece, tem bibliotecas boas para rede e estatística e está em todo Linux. A decisão difícil é a biblioteca de interface, porque ela define como o app vai parecer e, principalmente, como vai ser empacotado para `apt` e Microsoft Store.

| Opção | A favor | Contra | Decisão |
|---|---|---|---|
| **Python + PySide6 (Qt 6)** | biblioteca oficial do Qt, madura; mesmo visual no Linux e no Windows com tema próprio; boa acessibilidade; licença LGPL, que combina com a MIT do projeto; está no Debian 13 e no Ubuntu 26.04 | pacote fica grande (~100 MB com o Qt embutido); o Ubuntu 24.04 não tem PySide6 no repositório | **escolhida** |
| Python + PyQt6 | mesma API do Qt; existe no Ubuntu 24.04 | licença GPL: o app distribuído teria que ser GPL | descartada pela licença |
| Python + Flet (Flutter) | visual moderno com pouco código | empacotar para `apt` é difícil (motor Flutter embutido); menos maduro no desktop | descartada |
| Python + GTK4/libadwaita | o mais bonito e nativo no GNOME | Windows e Microsoft Store dão muito trabalho | descartada |
| Tauri (Rust + web) ou Electron | interfaces web bonitas; o Tauri gera `.deb` e `.msi` | duas linguagens; o motor de medição ficaria em outra linguagem ou num processo Python separado; Electron pesa e consome memória | descartada; seria o caminho se um dia o projeto sair do Python |

Dentro do Qt, a escolha é **Qt Widgets com tema próprio (QSS)**. A alternativa seria QML (Qt Quick), que dá animações mais ricas mas é mais difícil de aprender e depurar em Python. O plano previa os gráficos com `pyqtgraph`, mas ele depende do NumPy, que ficou de fora ([ADR 0011](../adr/0011-estatistica-sem-numpy.md)). Os gráficos do app são desenhados com o `QPainter` do próprio Qt (`src/ispbench/gui/charts.py`).

Versão: **Python 3.15**, a mesma no desenvolvimento, na CI e dentro dos pacotes. Como o `.deb` e o MSIX levam o próprio Python, não há motivo para suportar versões antigas ([ADR 0008](../adr/0008-python-recente.md)).

## 5.2 Camadas

```mermaid
flowchart TB
    subgraph UI["Interfaces"]
        GUI["App desktop (PySide6)"]
        CLI["Linha de comando (ispbench)"]
    end
    subgraph APP["Serviços de aplicação"]
        SVC["cenários · medições · campanhas · comparações · relatórios · importar/exportar"]
    end
    subgraph CORE["Núcleo, sem Qt"]
        RUN["runner: perfis e fases"]
        PRB["probes: ICMP · TCP · DNS · HTTPS · rota"]
        THR["throughput: Cloudflare · NDT7 · rede local · ..."]
        NET["netinfo: interface · Wi-Fi · gateway"]
        ANA["analysis: estatística · veredictos"]
        STO["storage: SQLite · migrações"]
    end
    subgraph OS["Adaptadores de sistema"]
        LNX["Linux: sockets ICMP · iw · NetworkManager · systemd"]
        WIN["Windows: IcmpSendEcho2 · WlanAPI · Agendador de Tarefas"]
    end
    GUI --> SVC
    CLI --> SVC
    SVC --> RUN
    SVC --> ANA
    SVC --> STO
    RUN --> PRB
    RUN --> THR
    RUN --> NET
    PRB --> LNX
    PRB --> WIN
    NET --> LNX
    NET --> WIN
```

Regras da arquitetura:

1. **O núcleo não importa Qt.** Ele é testado sem tela e usado igualmente pela linha de comando, pela interface e por servidores sem monitor (um Raspberry Pi medindo 24 horas por dia, por exemplo).
2. **A interface nunca mede.** Para medir, ela inicia um processo `ispbench run --scenario <id> --profile standard --progress json` e lê os eventos de progresso, um JSON por linha. Agendamentos usam o mesmo comando. Assim existe um único caminho de medição, a interface continua leve durante o teste e um erro na medição não derruba a janela.
3. **Só o processo de medição grava medições.** A interface lê. O SQLite em modo WAL permite ler enquanto outro processo escreve.
4. **Uma medição por vez:** arquivo de trava com PID e horário, e detecção de trava abandonada (processo que morreu). Quem mede conta cada passo em `run.live`, ao lado da trava, e o app acompanha até as medições que não começou ([ADR 0026](../adr/0026-acompanhar-qualquer-medicao.md)).
5. **Assíncrono por dentro:** cada fase é uma corrotina `asyncio`; as sondas são disparadas em horários exatos do relógio do loop.
6. **Diferenças entre sistemas ficam isoladas** em adaptadores com a mesma interface (`typing.Protocol`): `IcmpBackend`, `WifiInfoProvider`, `SchedulerBackend`. Cada um tem implementação Linux, Windows e uma falsa, usada nos testes.
7. **Erros viram dados:** exceções de domínio (`ProbeTimeout`, `ProviderUnavailable`) são convertidas em estado e mensagem no resultado, nunca em zero.

Exemplo dos eventos de progresso:

```json
{"event": "phase_started", "phase": "download", "t_ms": 65012}
{"event": "throughput", "direction": "download", "mbps": 412.5, "t_ms": 67250}
{"event": "latency", "target": "gateway", "rtt_ms": 3.2, "t_ms": 67300}
{"event": "finished", "run_id": "0193f1c2-...", "status": "ok"}
```

## 5.3 Agendamento

Sem processo residente: quando não há medição, nada do app fica rodando. Quem acorda o app é o agendador do próprio sistema.

| Sistema | Como | Detalhes |
|---|---|---|
| Linux | timer do systemd do usuário (`~/.config/systemd/user/ispbench-campaign-<id>.timer`) | `OnCalendar` com os horários, `RandomizedDelaySec=15min` para o sorteio, `Persistent=true` para rodar o que foi perdido com o computador desligado. Medir sem ninguém logado exige `loginctl enable-linger`, uma opção avançada, com explicação e consentimento. |
| Windows | tarefa no Agendador de Tarefas criada via COM | executa `ispbench.exe run --campaign <id>` pelo *alias* de execução do pacote MSIX; "executar assim que possível se um horário foi perdido" ligado |

O app cria, mostra e remove esses agendamentos sozinho. O usuário nunca edita crontab nem abre o Agendador de Tarefas. Ao terminar uma medição agendada, uma notificação nativa avisa (se o usuário quiser) e alerta quedas detectadas.

## 5.4 Estrutura do repositório

```text
isp-benchmark-suite/
├── pyproject.toml              # metadados, dependências, ferramentas (PEP 621)
├── uv.lock
├── README.md                   # pt-BR, com capturas de tela
├── README.en.md
├── CHANGELOG.md
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── SECURITY.md
├── PRIVACY.md                  # política de privacidade (exigida pela Microsoft Store)
├── LICENSE
├── src/ispbench/
│   ├── __main__.py
│   ├── domain/                 # Scenario, Run, Target, resultados, enums, unidades
│   ├── probes/                 # icmp_linux.py, icmp_windows.py, tcp.py, dns.py, https.py, route.py
│   ├── throughput/             # cloudflare.py, ndt7.py, librespeed.py, ookla.py, lan.py, iperf3.py
│   ├── netinfo/                # interfaces, gateway, wifi_linux.py, wifi_windows.py, asn.py
│   ├── runner/                 # perfis, fases, trava, eventos de progresso
│   ├── storage/                # conexão, migrations/0001_init.sql..., repositórios, import/export
│   ├── analysis/               # stats.py, verdicts.py, compare.py, anatel.py
│   ├── reports/                # templates Jinja2, gráficos estáticos
│   ├── scheduling/             # systemd.py, windows_tasks.py
│   ├── legacy/                 # importador dos .jsonl antigos
│   ├── cli/                    # comandos Typer
│   ├── gui/                    # app.py, theme/, views/, viewmodels/, widgets/, resources/
│   ├── i18n.py                 # tr(), trn() e N_(); catálogos em data/locale/ (ADR 0013)
│   └── data/                   # targets.toml, thresholds.toml
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── gui/
│   └── fixtures/               # dados antigos anonimizados, respostas gravadas dos provedores
├── docs/                       # site MkDocs: usuário, metodologia, dados, desenvolvimento, adr/, plano/
├── packaging/
│   ├── build.sh                # PyInstaller e a conferência do app empacotado
│   ├── icons.py                # PNG e ICO gerados do ícone SVG
│   ├── pyinstaller/            # ispbench.spec, entry.py, trim.py
│   ├── linux/                  # deb.py, apt_repo.py, testes em contêiner e do agendador, chave pública
│   └── windows/                # msix.py, test_msix.ps1, STORE.md
└── .github/
    ├── workflows/              # ci.yml, packages.yml, apt.yml (docs.yml depois)
    ├── ISSUE_TEMPLATE/
    └── PULL_REQUEST_TEMPLATE.md
```

Sem acentos em nomes de pastas e arquivos. Código e identificadores em inglês; textos da interface, documentação e mensagens de commit em português (ver [engenharia](08-engenharia.md)).

## 5.5 Dependências

Poucas, e todas disponíveis no Debian 13. Isso mantém aberta a porta para o app entrar no Debian oficial (ver [distribuição](07-distribuicao.md)).

| Pacote | Uso |
|---|---|
| `PySide6` | interface |
| `pyqtgraph` | gráficos interativos |
| `numpy` | estatística e bootstrap |
| `httpx` | HTTP (Cloudflare, LibreSpeed, sonda HTTPS) |
| `websockets` | NDT7 |
| `dnspython` | sonda de DNS |
| `icmplib` | ICMP sem privilégio no Linux |
| `psutil` | contadores de tráfego, interfaces, bateria |
| `platformdirs` | pastas de dados e configuração de cada sistema |
| `typer` | linha de comando |
| `jinja2` | relatório HTML |
| `matplotlib` | gráficos estáticos do relatório |
| `zeroconf` | achar o parceiro na rede local |
| `filelock` | trava de medição |

Saem `pandas` e `seaborn`: pesados e desnecessários para o volume de dados do app. Também fica de fora `pydantic`: `dataclasses` com validação simples bastam e o app abre mais rápido. Conferir as versões mínimas de cada pacote no Debian 13 no início da Fase 1.

## 5.6 Configuração e diagnóstico

Configuração em `config.toml`, legível e editável, sempre alterada pela tela de configurações:

```toml
[general]
language = "pt_BR"
theme = "system"          # system | light | dark

[throughput]
provider = "cloudflare"
ndt7_consent = false      # o M-Lab publica o IP do usuário

[export]
trim_route_hops = 2
```

Logs com `logging` da biblioteca padrão, em arquivo rotativo (5 × 1 MB) na pasta de logs. O botão **"Copiar diagnóstico"** junta versões, sistema e as últimas linhas do log, já sem IP e SSID, pronto para colar num relato de bug.
