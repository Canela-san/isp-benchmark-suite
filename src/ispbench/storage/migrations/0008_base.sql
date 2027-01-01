-- The data of ISP Bench 0.9, where 1.0 starts. What came before it was brought here by the app of
-- that time; a new database begins with this file and goes through the ones after it.

CREATE TABLE scenario (
    id              TEXT PRIMARY KEY,                   -- UUIDv7
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    description     TEXT NOT NULL DEFAULT '',
    isp_name        TEXT,
    isp_asn         INTEGER,
    access_tech     TEXT,                               -- fiber | cable | dsl | fwa_4g | fwa_5g | satellite | radio | other
    plan_down_mbps  REAL CHECK (plan_down_mbps >= 0),
    plan_up_mbps    REAL CHECK (plan_up_mbps >= 0),
    medium          TEXT NOT NULL,                      -- ethernet | wifi | cellular | other
    wifi_standard   TEXT,                               -- wifi4 | wifi5 | wifi6 | wifi6e | wifi7
    wifi_band_ghz   REAL,                               -- 2.4 | 5 | 6
    router_label    TEXT,
    location_label  TEXT,
    device_label    TEXT,
    color           TEXT,
    tags            TEXT NOT NULL DEFAULT '[]',         -- JSON array of strings
    origin          TEXT NOT NULL DEFAULT 'local',      -- local | imported | legacy
    archived        INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    plan_id         TEXT REFERENCES floor_plan(id) ON DELETE SET NULL,
    starred         INTEGER NOT NULL DEFAULT 0,
    price_month     REAL CHECK (price_month >= 0),
    price_setup     REAL CHECK (price_setup >= 0),
    contract_months INTEGER CHECK (contract_months >= 0),
    needs_json      TEXT NOT NULL DEFAULT '{}'          -- what the home does at the same time
) STRICT;

CREATE TABLE campaign (
    id                  TEXT PRIMARY KEY,
    scenario_id         TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    title               TEXT NOT NULL,
    profile             TEXT NOT NULL,
    runs_per_day        INTEGER NOT NULL CHECK (runs_per_day > 0),
    speed_tests_per_day INTEGER NOT NULL CHECK (speed_tests_per_day >= 0),
    starts_on           TEXT NOT NULL,                  -- local date, YYYY-MM-DD
    days                INTEGER CHECK (days > 0),       -- NULL: no end
    active              INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    times               TEXT NOT NULL DEFAULT '[]',     -- JSON array of local times, "HH:MM"
    every_link          INTEGER NOT NULL DEFAULT 0 CHECK (every_link IN (0, 1)),
    room                TEXT,
    changed_at          TEXT
) STRICT;

CREATE TABLE run (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id),
    campaign_id     TEXT REFERENCES campaign(id) ON DELETE SET NULL,
    title           TEXT,
    notes           TEXT NOT NULL DEFAULT '',
    profile         TEXT NOT NULL,                      -- quick | standard | stability | lan | legacy
    trigger         TEXT NOT NULL,                      -- manual | scheduled | imported
    status          TEXT NOT NULL,                      -- ok | partial | failed | cancelled
    started_at      TEXT NOT NULL,
    ended_at        TEXT,
    local_tz        TEXT NOT NULL,                      -- IANA name, e.g. America/Sao_Paulo
    app_version     TEXT NOT NULL,
    method_version  INTEGER NOT NULL CHECK (method_version >= 0),
    os              TEXT,
    iface_kind      TEXT,
    link_mbps       REAL CHECK (link_mbps >= 0),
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
    flags           TEXT NOT NULL DEFAULT '[]',         -- JSON array, e.g. ["band_mismatch", "vpn"]
    context_json    TEXT NOT NULL DEFAULT '{}',         -- the rest of the context, without personal data
    computer_id     TEXT REFERENCES computer(id),
    adapter_key     TEXT,
    adapter_name    TEXT,
    router_name     TEXT,
    ignored         INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1)),
    deleted_at      TEXT,
    room            TEXT,
    spot_x          REAL,
    spot_y          REAL,
    plan_id         TEXT,
    tags            TEXT NOT NULL DEFAULT '[]',
    starred         INTEGER NOT NULL DEFAULT 0,
    floor           TEXT
) STRICT;

CREATE TABLE run_private (
    run_id          TEXT PRIMARY KEY REFERENCES run(id) ON DELETE CASCADE,
    ssid            TEXT,
    bssid           TEXT,
    gateway_mac     TEXT
) STRICT;

CREATE TABLE target (
    id              TEXT PRIMARY KEY,                   -- "cloudflare"
    label           TEXT NOT NULL,
    host            TEXT NOT NULL,
    probe           TEXT NOT NULL,                      -- icmp | tcp | dns | https
    port            INTEGER,
    region          TEXT,
    builtin         INTEGER NOT NULL DEFAULT 1 CHECK (builtin IN (0, 1)),
    catalog_version INTEGER NOT NULL,
    enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
) STRICT;

CREATE TABLE latency_series (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    target_id       TEXT NOT NULL,
    address         TEXT,                               -- address actually used
    probe           TEXT NOT NULL,
    ip_version      INTEGER NOT NULL CHECK (ip_version IN (4, 6)),
    phase           TEXT NOT NULL,                      -- idle | download | upload | stability
    sent            INTEGER NOT NULL CHECK (sent >= 0),
    received        INTEGER NOT NULL CHECK (received >= 0 AND received <= sent),
    loss_pct        REAL NOT NULL CHECK (loss_pct BETWEEN 0 AND 100),
    rtt_min_ms      REAL,
    rtt_p50_ms      REAL,
    rtt_p95_ms      REAL,
    rtt_p99_ms      REAL,
    rtt_max_ms      REAL,
    rtt_mean_ms     REAL,
    rtt_stdev_ms    REAL,
    jitter_ms       REAL,
    max_loss_burst  INTEGER,
    flags           TEXT NOT NULL DEFAULT '[]',         -- e.g. ["icmp_rate_limit_suspected"]
    samples         BLOB                                -- ispbench.storage.packing
) STRICT;

CREATE TABLE latency_sample (
    series_id       INTEGER NOT NULL REFERENCES latency_series(id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL,
    t_ms            INTEGER NOT NULL,                   -- since the start of the run
    rtt_us          INTEGER,
    PRIMARY KEY (series_id, seq)
) STRICT, WITHOUT ROWID;

CREATE TABLE throughput_test (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,                      -- internet | lan
    provider        TEXT NOT NULL,                      -- cloudflare | ndt7 | librespeed | ookla | lan | iperf3
    direction       TEXT NOT NULL,                      -- download | upload
    server_id       TEXT,
    server_name     TEXT,
    server_location TEXT,
    streams         INTEGER,
    duration_s      REAL,
    bytes           INTEGER,
    mbps_mean       REAL,                               -- whole-test average
    mbps_p50        REAL,
    mbps_p90        REAL,
    status          TEXT NOT NULL,                      -- ok | failed | skipped
    error           TEXT,
    raw_json        TEXT,                               -- provider response, without IP and coordinates
    samples         BLOB                                -- ispbench.storage.packing
) STRICT;

CREATE TABLE throughput_sample (
    test_id         INTEGER NOT NULL REFERENCES throughput_test(id) ON DELETE CASCADE,
    t_ms            INTEGER NOT NULL,
    mbps            REAL NOT NULL,
    PRIMARY KEY (test_id, t_ms)
) STRICT, WITHOUT ROWID;

CREATE TABLE route_trace (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    target_id       TEXT NOT NULL,
    address         TEXT,
    phase           TEXT NOT NULL,
    tool            TEXT NOT NULL,                      -- icmp | mtr | tracepath
    probes_per_hop  INTEGER,
    reached         INTEGER CHECK (reached IN (0, 1))   -- NULL: unknown
) STRICT;

CREATE TABLE route_hop (
    id              INTEGER PRIMARY KEY,
    trace_id        INTEGER NOT NULL REFERENCES route_trace(id) ON DELETE CASCADE,
    hop             INTEGER NOT NULL CHECK (hop >= 1),  -- several rows per hop when paths branch
    address         TEXT,
    hostname        TEXT,
    asn             INTEGER,
    sent            INTEGER,
    received        INTEGER,
    loss_pct        REAL CHECK (loss_pct BETWEEN 0 AND 100),
    rtt_last_ms     REAL,
    rtt_best_ms     REAL,
    rtt_avg_ms      REAL,
    rtt_worst_ms    REAL,
    rtt_stdev_ms    REAL
) STRICT;

CREATE TABLE run_event (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    t_ms            INTEGER NOT NULL,
    kind            TEXT NOT NULL,
    duration_ms     INTEGER,
    detail_json     TEXT NOT NULL DEFAULT '{}'
) STRICT;

CREATE INDEX run_by_scenario ON run (scenario_id, started_at);

CREATE INDEX run_by_campaign ON run (campaign_id) WHERE campaign_id IS NOT NULL;

CREATE INDEX campaign_by_scenario ON campaign (scenario_id);

CREATE INDEX latency_series_by_run ON latency_series (run_id);

CREATE INDEX throughput_test_by_run ON throughput_test (run_id);

CREATE INDEX route_trace_by_run ON route_trace (run_id);

CREATE INDEX route_hop_by_trace ON route_hop (trace_id, hop);

CREATE INDEX run_event_by_run ON run_event (run_id, t_ms);

CREATE TABLE campaign_skip (
    id              INTEGER PRIMARY KEY,
    campaign_id     TEXT NOT NULL REFERENCES campaign(id) ON DELETE CASCADE,
    at              TEXT NOT NULL,
    reason          TEXT NOT NULL                       -- no_network | other_network | other_medium | busy
) STRICT;

CREATE INDEX campaign_skip_by_campaign ON campaign_skip (campaign_id, at);

CREATE INDEX run_by_start ON run (started_at);

CREATE TABLE computer (
    id              TEXT PRIMARY KEY,
    name            TEXT,                               -- what the person calls it
    maker           TEXT,
    model           TEXT,
    form            TEXT,                               -- laptop | desktop | tablet | server
    cpu             TEXT,
    cores           INTEGER CHECK (cores > 0),
    memory_gb       INTEGER CHECK (memory_gb > 0),
    system          TEXT,                               -- as last seen; each run keeps its own
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX run_by_computer ON run (computer_id) WHERE computer_id IS NOT NULL;

CREATE INDEX run_in_trash ON run (deleted_at) WHERE deleted_at IS NOT NULL;

CREATE TABLE floor_plan (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    drawing_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE TABLE run_summary (
    run_id          TEXT PRIMARY KEY REFERENCES run(id) ON DELETE CASCADE,
    formulas        INTEGER NOT NULL,                   -- which formulas made it
    data_json       TEXT NOT NULL
) STRICT;

CREATE TABLE watch_span (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT NOT NULL,
    medium          TEXT                                -- ethernet | wifi | cellular
) STRICT;

CREATE TABLE outage (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,                               -- NULL: still down when last seen
    place           TEXT NOT NULL,                      -- home | isp | unknown
    medium          TEXT
) STRICT;

CREATE TABLE milestone (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT REFERENCES scenario(id) ON DELETE CASCADE,  -- NULL: of every scenario
    at              TEXT NOT NULL,
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX watch_span_by_scenario ON watch_span (scenario_id, started_at);

CREATE INDEX outage_by_scenario ON outage (scenario_id, started_at);

CREATE INDEX milestone_by_scenario ON milestone (scenario_id, at);

CREATE TABLE board (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL CHECK (length(trim(name)) > 0),
    data_json       TEXT NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,         -- order in the list
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE TABLE saved_filter (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL CHECK (length(trim(name)) > 0),
    data_json       TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE TABLE port_drop (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,                               -- NULL: not back when last seen
    before_mbps     REAL NOT NULL CHECK (before_mbps > after_mbps),
    after_mbps      REAL NOT NULL CHECK (after_mbps >= 0)  -- 0: no contact
) STRICT;

CREATE INDEX port_drop_by_scenario ON port_drop (scenario_id, started_at);

CREATE TABLE floor_plan_image (
    plan_id         TEXT NOT NULL REFERENCES floor_plan(id) ON DELETE CASCADE,
    floor           TEXT NOT NULL,
    image           BLOB NOT NULL,                      -- saved again by the app: only pixels
    place_json      TEXT NOT NULL,                      -- where, how big, how faded, locked
    PRIMARY KEY (plan_id, floor)
) STRICT;

CREATE TABLE contact (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    at              TEXT NOT NULL,
    who             TEXT NOT NULL DEFAULT 'isp',        -- isp, ombudsman, regulator, consumer, other
    channel         TEXT NOT NULL DEFAULT 'phone',      -- phone, chat, app, site, visit, other
    protocol        TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    promised_for    TEXT,                               -- the day they said it would be solved
    solved          INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

CREATE INDEX contact_by_scenario ON contact (scenario_id, at);

CREATE TABLE session (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,                      -- game, meeting, other
    title           TEXT NOT NULL DEFAULT '',
    started_at      TEXT NOT NULL,
    ended_at        TEXT,                               -- NULL: going on, or the app was closed
    data_json       TEXT NOT NULL DEFAULT '{}',         -- each stumble, and the numbers of it all
    created_at      TEXT NOT NULL
) STRICT;

CREATE INDEX session_by_scenario ON session (scenario_id, started_at);

CREATE TABLE network_check (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    at              TEXT NOT NULL,
    data_json       TEXT NOT NULL
) STRICT;

CREATE INDEX network_check_by_scenario ON network_check (scenario_id, at);

CREATE INDEX run_on_plan ON run (plan_id) WHERE plan_id IS NOT NULL;
