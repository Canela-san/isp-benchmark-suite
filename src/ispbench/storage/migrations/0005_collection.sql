-- Schema version 5: ready-made summaries, compact samples, outages seen by the watch, and events
-- the person writes down (docs/plano/04-dados.md, 4.4; docs/adr/0019).

-- The numbers of each run, computed once: lists, charts and comparisons read only this. It is a
-- calculation, not data: rows of an older formula are made again, and nothing is lost without them.
CREATE TABLE run_summary (
    run_id          TEXT PRIMARY KEY REFERENCES run(id) ON DELETE CASCADE,
    formulas        INTEGER NOT NULL,                   -- which formulas made it
    data_json       TEXT NOT NULL
) STRICT;

-- Every probe and every throughput interval of a series, packed and compressed in one value
-- (ispbench.storage.packing): a tenth of the size of a row each. NULL: still in latency_sample
-- and throughput_sample, where versions up to 0.5.0 put them, or never kept.
ALTER TABLE latency_series ADD COLUMN samples BLOB;
ALTER TABLE throughput_test ADD COLUMN samples BLOB;

-- When the times, the length or the kind of test last changed: what was not measured before then
-- was not missed.
ALTER TABLE campaign ADD COLUMN changed_at TEXT;

-- The outage watch: while it was looking...
CREATE TABLE watch_span (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT NOT NULL,
    medium          TEXT                                -- ethernet | wifi | cellular
) STRICT;

-- ... and what it saw go down.
CREATE TABLE outage (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,                               -- NULL: still down when last seen
    place           TEXT NOT NULL,                      -- computer | home | isp
    medium          TEXT
) STRICT;

-- "Troquei o roteador": a date to mark on the charts and to compare before and after.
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
