# 4. Modelo de dados e formatos

## 4.1 Princípios

1. **Um lugar só para os dados:** um banco SQLite por usuário. Relatórios, gráficos e arquivos exportados são gerados a partir dele e nunca guardados como fonte.
2. **Dados fora do repositório**, na pasta de dados do usuário de cada sistema. O repositório só tem dados de exemplo, anonimizados, para testes.
3. **Bruto e resumo juntos:** cada sonda individual é guardada (para recalcular qualquer métrica no futuro) e cada série tem um resumo pronto (para a interface ser rápida).
4. **Ausência é `NULL`, nunca 0.**
5. **Unidade no nome do campo:** `_ms`, `_us`, `_mbps`, `_dbm`, `_mhz`. Mbps é sempre 10⁶ bit/s.
6. **Horário em UTC** (ISO 8601, com `Z`) e o fuso local guardado à parte (`America/Sao_Paulo`). A tela mostra no horário local.
7. **IDs globais (UUIDv7).** Ordenam por tempo e não colidem quando dados de duas pessoas são juntados numa comparação.
8. **Esquema versionado** com migrações automáticas e backup antes de migrar.
9. **Dados pessoais isolados numa tabela própria**, que nenhuma exportação inclui.

## 4.2 Onde os dados ficam

| Sistema | Banco | Configuração | Logs |
|---|---|---|---|
| Linux | `~/.local/share/ispbench/ispbench.db` | `~/.config/ispbench/config.toml` | `~/.local/state/ispbench/log/` |
| Windows (MSIX) | `%LOCALAPPDATA%\Packages\<id do app>\LocalCache\Local\ispbench\` | mesma pasta | mesma pasta |

Os caminhos vêm da biblioteca `platformdirs`. No Windows, **desinstalar um app MSIX apaga essa pasta**. Por isso o app tem "Fazer backup", que guarda tudo num arquivo `.ispbackup` ([4.10](#410-o-backup-completo-ispbackup)), e pode deixar a cópia da semana também em outra pasta.

## 4.3 Diagrama

```mermaid
erDiagram
    SCENARIO ||--o{ RUN : "tem"
    SCENARIO ||--o{ CAMPAIGN : "agenda"
    FLOOR_PLAN |o--o{ SCENARIO : "é a casa de"
    COMPUTER |o--o{ RUN : "mede"
    CAMPAIGN |o--o{ RUN : "gera"
    RUN ||--o| RUN_PRIVATE : "dados pessoais"
    RUN ||--o{ LATENCY_SERIES : ""
    LATENCY_SERIES ||--o{ LATENCY_SAMPLE : ""
    RUN ||--o{ THROUGHPUT_TEST : ""
    THROUGHPUT_TEST ||--o{ THROUGHPUT_SAMPLE : ""
    RUN ||--o{ ROUTE_TRACE : ""
    ROUTE_TRACE ||--o{ ROUTE_HOP : ""
    RUN ||--o{ RUN_EVENT : ""
    TARGET ||--o{ LATENCY_SERIES : ""
    TARGET ||--o{ ROUTE_TRACE : ""
```

## 4.4 Tabelas principais

Tabelas `STRICT` do SQLite (o banco recusa um texto onde deveria haver número). Configuração em toda conexão: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`.

```sql
-- O que está sendo avaliado. Título e descrição são obrigatórios na interface.
CREATE TABLE scenario (
    id              TEXT PRIMARY KEY,           -- UUIDv7
    title           TEXT NOT NULL,              -- "Claro · Casa"
    description     TEXT NOT NULL DEFAULT '',
    isp_name        TEXT,                       -- "Claro"
    isp_asn         INTEGER,                    -- preenchido automaticamente
    access_tech     TEXT,                       -- fiber | cable | dsl | fwa_4g | fwa_5g | satellite | radio | other
    plan_down_mbps  REAL,
    plan_up_mbps    REAL,
    medium          TEXT NOT NULL,              -- any (todas) | ethernet | wifi | cellular | other
    wifi_standard   TEXT,                       -- wifi4 | wifi5 | wifi6 | wifi6e | wifi7
    wifi_band_ghz   REAL,                       -- 2.4 | 5 | 6
    router_label    TEXT,                       -- "TP-Link Archer AX55"
    location_label  TEXT,                       -- "Casa"; o cômodo fica em cada medição
    device_label    TEXT,                       -- "Notebook do trabalho"
    color           TEXT,                       -- cor fixa do cenário nos gráficos
    tags            TEXT NOT NULL DEFAULT '[]', -- JSON
    origin          TEXT NOT NULL DEFAULT 'local', -- local | imported | legacy
    archived        INTEGER NOT NULL DEFAULT 0,
    plan_id         TEXT REFERENCES floor_plan(id) ON DELETE SET NULL, -- versão 4
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

-- Versão 4: a planta rabiscada de uma casa. Dois cenários da mesma casa podem dividir uma.
CREATE TABLE floor_plan (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,              -- "Casa"
    drawing_json    TEXT NOT NULL,              -- a estrutura da casa, em milímetros (cap. 14.14)
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

-- Versão 7: a planta do imóvel, ou uma foto dela, ao fundo do desenho. Nenhuma exportação lê esta tabela.
CREATE TABLE floor_plan_image (
    plan_id         TEXT NOT NULL REFERENCES floor_plan(id) ON DELETE CASCADE,
    floor           TEXT NOT NULL,
    image           BLOB NOT NULL,              -- regravada pelo app: só os pixels
    place_json      TEXT NOT NULL,              -- lugar, tamanho, transparência, travada
    PRIMARY KEY (plan_id, floor)
) STRICT;

-- Uma execução de testes. Guarda o que foi OBSERVADO, que pode diferir do cenário.
CREATE TABLE run (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id),
    campaign_id     TEXT REFERENCES campaign(id),
    title           TEXT,                       -- opcional: "depois de trocar o canal"
    notes           TEXT NOT NULL DEFAULT '',
    profile         TEXT NOT NULL,              -- quick | standard | stability | sweep | lan | legacy
    trigger         TEXT NOT NULL,              -- manual | scheduled | imported
    status          TEXT NOT NULL,              -- ok | partial | failed | cancelled
    started_at      TEXT NOT NULL,              -- UTC
    ended_at        TEXT,
    local_tz        TEXT NOT NULL,
    app_version     TEXT NOT NULL,
    method_version  INTEGER NOT NULL,
    os              TEXT,
    iface_kind      TEXT,                       -- ethernet | wifi | cellular | vpn | other
    link_mbps       REAL,
    wifi_standard   TEXT,
    wifi_freq_mhz   INTEGER,
    wifi_channel    INTEGER,
    wifi_width_mhz  INTEGER,
    wifi_rssi_dbm   REAL,
    wifi_tx_mbps    REAL,
    wifi_rx_mbps    REAL,
    isp_asn         INTEGER,
    isp_name_seen   TEXT,
    background_mbps REAL,
    computer_id     TEXT REFERENCES computer(id), -- versão 3, como os próximos
    adapter_key     TEXT,                       -- o modelo da placa: pci:8086:51f0
    adapter_name    TEXT,                       -- "Intel Wi-Fi 6E AX211"
    router_name     TEXT,                       -- fabricante e modelo, como o roteador diz
    ignored         INTEGER NOT NULL DEFAULT 0, -- fora das médias, dos veredictos e das comparações
    deleted_at      TEXT,                       -- na lixeira desde então
    room            TEXT,                       -- versão 4: "Quarto", como a pessoa chama
    spot_x          REAL,                       -- versão 4: onde na planta, em metros
    spot_y          REAL,
    plan_id         TEXT,                       -- de qual planta; fica mesmo se ela for apagada
    floor           TEXT,                       -- versão 7: de qual andar; vazio é o primeiro
    flags           TEXT NOT NULL DEFAULT '[]', -- ["band_mismatch","vpn","background_traffic",...]
    context_json    TEXT NOT NULL DEFAULT '{}'  -- resto do contexto, sem dados pessoais
) STRICT;

-- Tudo que identifica a pessoa ou o lugar. Nenhuma exportação inclui esta tabela.
CREATE TABLE run_private (
    run_id          TEXT PRIMARY KEY REFERENCES run(id) ON DELETE CASCADE,
    ssid            TEXT,
    bssid           TEXT,
    gateway_mac     TEXT                        -- versão 3: distingue um roteador trocado
) STRICT;

-- Versão 3: quem mediu. O id é um resumo com chave do identificador do sistema: reconhece o mesmo
-- computador e não pode ser desfeito.
CREATE TABLE computer (
    id              TEXT PRIMARY KEY,
    name            TEXT,                       -- como a pessoa o chama
    maker           TEXT,
    model           TEXT,
    form            TEXT,                       -- laptop | desktop | tablet | server
    cpu             TEXT,
    cores           INTEGER,
    memory_gb       INTEGER,
    system          TEXT,                       -- o último visto; cada medição guarda o seu
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE TABLE latency_series (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    target_id       TEXT NOT NULL,              -- "cloudflare"
    address         TEXT,                       -- endereço efetivamente usado
    probe           TEXT NOT NULL,              -- icmp | tcp | dns | https
    ip_version      INTEGER NOT NULL,           -- 4 | 6
    phase           TEXT NOT NULL,              -- idle | download | upload | stability
    sent            INTEGER NOT NULL,
    received        INTEGER NOT NULL,
    loss_pct        REAL NOT NULL,
    rtt_min_ms      REAL,
    rtt_p50_ms      REAL,
    rtt_p95_ms      REAL,
    rtt_p99_ms      REAL,
    rtt_max_ms      REAL,
    rtt_mean_ms     REAL,
    rtt_stdev_ms    REAL,
    jitter_ms       REAL,
    max_loss_burst  INTEGER,
    flags           TEXT NOT NULL DEFAULT '[]'  -- ["icmp_rate_limit_suspected"]
) STRICT;

-- Cada sonda. rtt_us NULL = sem resposta.
CREATE TABLE latency_sample (
    series_id       INTEGER NOT NULL REFERENCES latency_series(id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL,
    t_ms            INTEGER NOT NULL,           -- desde o início da medição
    rtt_us          INTEGER,
    PRIMARY KEY (series_id, seq)
) STRICT, WITHOUT ROWID;

CREATE TABLE throughput_test (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,              -- internet | lan
    provider        TEXT NOT NULL,              -- cloudflare | ndt7 | librespeed | ookla | lan | iperf3
    direction       TEXT NOT NULL,              -- download | upload
    server_id       TEXT,
    server_name     TEXT,
    server_location TEXT,
    streams         INTEGER,
    duration_s      REAL,
    bytes           INTEGER,
    mbps_mean       REAL,                       -- média do teste inteiro
    mbps_p50        REAL,
    mbps_p90        REAL,
    status          TEXT NOT NULL,
    error           TEXT,
    raw_json        TEXT                        -- resposta do provedor, já sem IP e coordenadas
) STRICT;
```

Demais tabelas, no mesmo estilo:

| Tabela | Conteúdo |
|---|---|
| `throughput_sample` | vazão a cada 250 ms (`test_id`, `t_ms`, `mbps`), para a curva do teste |
| `route_trace` | um retrato da rota: alvo, fase (início/fim), se chegou ao destino |
| `route_hop` | um salto: número, endereço, nome, ASN, enviados, recebidos, melhor/mediana/pior |
| `run_event` | eventos com tempo: queda, microcorte, troca de banda, troca de ponto de acesso, interface caiu, avisos |
| `run_summary` | os números de cada medição, prontos para as listas e os gráficos. É só um atalho: pode ser apagada e refeita a partir do resto |
| `watch_span` | por quanto tempo o vigia esteve olhando, por qual conexão |
| `outage` | cada queda que o vigia viu: começo, fim, de que lado foi |
| `port_drop` | cada vez que a porta do cabo baixou de velocidade: começo, fim, antes e depois (versão 6) |
| `board` | os painéis que a pessoa montou na Análise, como texto (versão 6) |
| `saved_filter` | filtros com nome, para a Análise, o Histórico e a linha de comando (versão 6) |
| `milestone` | eventos que a pessoa anotou: data, título, nota, de um cenário ou de todos |
| `contact` | cada contato com a operadora ou com quem a fiscaliza: data, canal, protocolo, prazo prometido, se resolveu (versão 8) |
| `session` | cada jogo ou reunião acompanhado: começo, fim, as travadas e os números (versão 8) |
| `network_check` | o que a verificação do caminho achou: DNS, IPv6, portas (versão 8) |
| `campaign` | agendamento: cenário, perfil, horários, dias, testes de velocidade por dia, ativo |
| `campaign_skip` | horários que chegaram e não foram medidos, com o motivo (outra rede, sem rede, outro meio, computador ocupado) |
| `target` | catálogo de alvos (embutidos e do usuário), com a versão do catálogo |

**Sondas compactadas.** Desde a versão 5 do banco, as sondas de cada série ficam num bloco só, compactado, em vez de uma linha por sonda. Ocupam cerca de um décimo do que ocupavam. Uma opção de retenção ("apagar sondas individuais com mais de N meses, mantendo os resumos") fica disponível, desligada por padrão.

**Etiquetas e favoritos.** Desde a versão 6, `run` tem `tags` (lista em JSON) e `starred`, e `scenario` tem `starred`.

**Preço e uso da casa.** Desde a versão 8, `scenario` tem `price_month`, `price_setup`, `contract_months` e `needs_json` (quem mora na casa e o que usa). Só servem para as contas da tela Operadoras.

**Lixeira.** Apagar uma medição preenche `deleted_at`; toda consulta comum deixa de fora o que está na lixeira. Depois de 30 dias, o app apaga de vez ao abrir. Importar um arquivo com uma medição que está na lixeira não a traz de volta.

**Contexto da medição.** O que serve para filtrar tem coluna (`computer_id`, `adapter_key`, `adapter_name`, `router_name`). O resto vai em `context_json`: `computer` (sistema, energia, uso do processador), `adapter` (driver, firmware, MTU, erros), `router`, `around` (redes em volta) e `dns` (quem responde). A decisão está no [ADR 0016](../adr/0016-condicoes-da-medicao.md).

## 4.5 Dimensões de comparação

A tela de comparação funciona de dois jeitos:

- **Lado contra lado:** dois cenários ("Claro" × "Vivo") ou duas conexões do mesmo ("Claro · Cabo" × "Claro · Wi-Fi 6E"). A conexão é a observada em cada medição, e as medições feitas em sequência num mesmo teste levam o mesmo código em `context_json` (`collection`).
- **Agrupar por dimensão**, juntando medições de vários cenários: por operadora, tecnologia de acesso, meio, padrão de Wi-Fi, banda, roteador, cômodo, computador, período do dia, dia útil × fim de semana, IPv4 × IPv6.

Já estão no app, na tela Análise: todas estas e outras, entre filtros e "separar por" (`src/ispbench/explore/fields.py`).

As dimensões vêm do cenário (o que você declarou) ou da medição (o que foi observado). Quando as duas divergem, como no caso de um cenário "6 GHz" com medição em 5 GHz, vale o observado, e a medição recebe a marca `band_mismatch`.

## 4.6 Formatos de exportação

| Formato | Para quê | Conteúdo |
|---|---|---|
| **`.ispbench`** | mandar para outra pessoa comparar, levar para outro computador | um arquivo SQLite com o mesmo esquema, só com os cenários escolhidos, sem `run_private`, mais uma tabela `export_meta` (versão do formato, data, versão do app, nível de anonimização). Importar duas vezes não duplica nada (os IDs são globais). |
| **CSV** | Excel, Google Planilhas | uma linha por medição com as métricas principais. Opção "Excel em português" (separador `;`, vírgula decimal, UTF-8 com BOM) ou formato internacional. Opcional: CSV das sondas brutas. |
| **JSON** | integração com outras ferramentas | um documento por medição, descrito por um JSON Schema publicado na documentação (`schemas/run.v1.json`) |
| **Relatório HTML** | ler, imprimir, anexar numa reclamação | gerado a partir dos dados; ver o [capítulo do app](06-aplicativo.md#relatórios) |

Antes de exportar, o app mostra o que vai no arquivo: cenários, quantas medições, se títulos e notas vão junto. As rotas saem por padrão sem os dois primeiros saltos públicos, que podem indicar a região do usuário.

Exemplo de medição em JSON, encurtado:

```json
{
  "format_version": 1,
  "run": {
    "id": "0193f1c2-7b4e-7c1a-9d2e-5a8f3e1b2c4d",
    "scenario": { "id": "0193f1b0-...", "title": "Claro · Wi-Fi 6E · Escritório",
                  "isp_name": "Claro", "medium": "wifi", "wifi_standard": "wifi6e",
                  "plan_down_mbps": 500, "plan_up_mbps": 50 },
    "profile": "standard", "status": "ok",
    "started_at": "2026-12-17T22:14:05Z", "local_tz": "America/Sao_Paulo",
    "app_version": "1.0.0", "method_version": 1,
    "observed": { "iface_kind": "wifi", "wifi_standard": "wifi6e", "wifi_freq_mhz": 6135,
                  "wifi_width_mhz": 160, "wifi_rssi_dbm": -54, "wifi_tx_mbps": 1729 },
    "throughput": [
      { "provider": "cloudflare", "direction": "download", "mbps_p50": 486.2, "mbps_p90": 502.9,
        "server_location": "GRU" }
    ],
    "latency": [
      { "target_id": "gateway", "probe": "icmp", "phase": "idle", "sent": 60, "received": 60,
        "loss_pct": 0.0, "rtt_p50_ms": 2.1, "rtt_p95_ms": 4.8, "jitter_ms": 0.9 },
      { "target_id": "cloudflare", "probe": "icmp", "phase": "download", "sent": 75, "received": 75,
        "loss_pct": 0.0, "rtt_p50_ms": 31.4, "rtt_p95_ms": 58.0, "jitter_ms": 6.2 }
    ],
    "flags": []
  }
}
```

## 4.7 Privacidade campo a campo

| Dado | Guardado no computador | Exportado |
|---|---|---|
| IP público | não | não |
| Latitude e longitude | não | não |
| Nome do computador na rede, número de série, MAC da placa | não | não |
| Identificador do sistema | não: só um resumo com chave, que não pode ser desfeito | o resumo |
| Modelo do computador, da placa e do roteador | sim | sim |
| Nome que a pessoa deu ao computador | sim | sim, junto com os títulos e as notas (opção) |
| Cômodo da medição, ponto na planta e planta da casa | sim | sim, junto com os títulos e as notas (opção) |
| Imagem ao fundo da planta | sim, sem os dados escondidos da foto | nunca |
| Redes Wi-Fi em volta | só quantas são e quantas dividem o canal | sim |
| SSID, BSSID e MAC do roteador | sim, em `run_private` | não |
| Operadora e ASN | sim | sim |
| Rota (saltos) | sim | sim, sem os dois primeiros saltos públicos (opção) |
| Títulos, descrições e notas | sim | sim, com aviso antes de exportar |
| Resposta bruta do provedor de velocidade | sim, sem IP e coordenadas | sim |

## 4.8 Importação dos dados antigos

Um comando (`ispbench import-legacy ARQUIVOS.jsonl`) e uma tela no app importam as medições da ferramenta antiga: 182 em 9 arquivos na máquina de medição. A tela mostra o que vai ser criado e deixa você corrigir títulos e campos antes de confirmar.

**Cada arquivo `Dataset_<rótulo>.jsonl` vira um cenário.** O título sugerido é o rótulo com espaços no lugar de `_` e `-`. Os campos são preenchidos só quando o dado não deixa dúvida:

| De onde | Campo do cenário |
|---|---|
| `speedtest.client.isp` mais frequente no arquivo ("Claro NET") | operadora |
| nome da interface: `wl…` é Wi-Fi, `en…` e `eth…` são cabo | meio |
| palavra `2G` ou `5G` no rótulo, com interface Wi-Fi | banda de 2,4 ou 5 GHz |
| palavra `wifi6` ou `wifi6e` no rótulo | padrão do Wi-Fi |
| palavra `coaxial` ou `fibra` no rótulo | tecnologia de acesso |

O que não dá para deduzir fica vazio: um rótulo como `6G` pode ser a banda de 6 GHz ou o nome de um plano, então a banda fica para você preencher.


- **Horário:** o horário local vira UTC usando `America/Sao_Paulo`. Os próprios dados confirmam o fuso: a execução das `18-10-11` locais tem o speedtest carimbado `21:10:12Z`.
- **Operadora dos cenários de Wi-Fi:** vem do `speedtest.client.isp` ("Claro NET").
- **Speedtest `{}`** vira um teste de vazão com estado `failed`, e não 0 Mbps.
- **Speedtest bem-sucedido:** o número do `speedtest-cli` é uma média do teste inteiro, então vai para `mbps_mean`; `mbps_p50` e `mbps_p90` ficam vazios. O provedor é `ookla`, cujos servidores o `speedtest-cli` usa.
- **Alvo gravado como `null`** não vira série; a medição fica `partial` e o alvo é anotado no contexto.
- **Velocidade do link 0** fica vazia (desconhecida).
- **Riot e Valve** viram séries com `received = 0`, estatísticas vazias e a marca `icmp_unreachable`.
- **NIC.br** recebe a marca `icmp_rate_limit_suspected`.
- **MTR** vira `route_trace` + `route_hop`.
- **Ping:** só os resumos existem (não há sondas individuais). O `mdev` do `ping` é o desvio padrão, então vai para `rtt_stdev_ms`; o jitter fica vazio, porque o `mdev` não é jitter.
- **Descartados:** IP, coordenadas, nome da máquina, a nota da operadora no Ookla e a distância até o servidor (que, junto com a posição do servidor, aponta onde você estava).
- **Importar de novo não duplica:** os IDs dos cenários e das medições importadas são derivados do rótulo e do horário de cada registro.
- **Marcação:** `profile = legacy`, `trigger = imported`, `origin = legacy`, `method_version = 0`. Ao comparar dados antigos com novos, o app avisa que a forma de medir era outra.
- Os MasterLogs `.md` não são importados: eram derivados dos mesmos dados.

## 4.9 As quatro versões do projeto

| Versão | Onde aparece | Quando muda |
|---|---|---|
| **App** (SemVer, ex.: 1.4.2) | pacote, tela "Sobre" | a cada lançamento |
| **Esquema do banco** (`PRAGMA user_version`) | banco | ao criar ou alterar tabelas; a migração é automática e faz backup antes |
| **Formato de exportação** (`format_version`) | `.ispbench`, JSON | quando o arquivo exportado muda de forma incompatível |
| **Metodologia** (`method_version`) | cada medição | quando a forma de medir muda (ver [3.15](03-metodologia.md#315-versão-da-metodologia)) |

Manter as quatro separadas permite, por exemplo, lançar uma versão nova do app sem invalidar a comparação com medições antigas.

## 4.10 O backup completo (`.ispbackup`)

O `.ispbench` é para mandar a alguém e deixa de fora o que é particular. O `.ispbackup` é para a própria pessoa e leva tudo: o banco inteiro (com a imagem ao fundo da planta, os painéis, os filtros, os contatos, os preços, as sessões e o nome da rede) e as configurações do app.

**Formato.** Dois quadros no padrão zstd:

1. Um quadro que o zstd pula, com uma linha de JSON: data, versão do app, versão do esquema, quantos cenários, medições e plantas há dentro, e as configurações. Serve para listar as cópias sem abrir cada uma. O app não acredita nesses números: ao abrir, conta de novo.
2. O banco SQLite, copiado com `VACUUM INTO` e comprimido.

`zstd -d` abre o arquivo em qualquer computador, e o resultado é um banco SQLite comum. Os dados não dependem de o app existir.

| Banco | Tamanho | No `.ispbackup` | Tempo para comprimir |
|---|---|---|---|
| 1.008 medições | 4,9 MB | 1,1 MB | 0,2 s |
| 6.048 medições | 30,3 MB | 2,7 MB | 0,9 s |

**Conferido antes de ficar pronto.** O arquivo é aberto de novo e verificado antes de ganhar o nome definitivo. Uma queda de energia no meio não estraga o backup anterior.

**Três caminhos de volta.** Juntar traz o que falta e não muda o que já está ali. Trocar tudo deixa o app como no dia do backup. Trazer só a planta serve para quem apagou os dados e quer o desenho da casa de volta. Os três fazem antes uma cópia do que há, então dá para desfazer.

**Um arquivo de fora não é confiável.** Ele é aberto numa pasta temporária, com limite de tamanho (poucos bytes podem virar gigabytes), em modo defensivo, e só com as tabelas e colunas que o app cria. As linhas são copiadas para um banco novo, feito pelo app, cujas regras recusam o que não cabe, e lidas pelas classes do domínio. Só esse banco novo chega perto dos dados da pessoa.

**As cópias automáticas** usam o mesmo formato, e as que versões anteriores fizeram são comprimidas na primeira vez que o app abre, depois de conferidas byte a byte. A cópia da semana pode ir também para um pendrive ou uma pasta de nuvem escolhida pela pessoa.
