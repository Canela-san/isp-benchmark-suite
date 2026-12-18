-- Schema version 1 (docs/plano/04-dados.md, 4.4).
--
-- STRICT tables: SQLite refuses text where a number belongs. Times are UTC ISO 8601 with "Z".
-- Missing values are NULL, never 0. Units are in the column names. Closed vocabularies (medium,
-- status...) are validated by the application, so adding a value does not need a table rebuild.
-- This file runs inside a transaction opened by ispbench.storage.migrations.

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
    updated_at      TEXT NOT NULL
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
    updated_at          TEXT NOT NULL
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
    context_json    TEXT NOT NULL DEFAULT '{}'          -- the rest of the context, without personal data
) STRICT;

-- Everything that identifies the person or the place. No export includes this table.
CREATE TABLE run_private (
    run_id          TEXT PRIMARY KEY REFERENCES run(id) ON DELETE CASCADE,
    ssid            TEXT,
    bssid           TEXT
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
    flags           TEXT NOT NULL DEFAULT '[]'          -- e.g. ["icmp_rate_limit_suspected"]
) STRICT;

-- One row per probe. rtt_us NULL = no reply.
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
    raw_json        TEXT                                -- provider response, without IP and coordinates
) STRICT;

-- Throughput every 250 ms, for the curve of the test.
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

-- Timed events: outage, band change, access point change, interface down, warnings.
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
