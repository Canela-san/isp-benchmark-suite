-- Schema version 8: what it takes to choose an ISP, to hold it to what it sold, and to look after a
-- game or a meeting (docs/plano/09-roteiro.md, 0.9.0; docs/adr/0025).

-- What the plan costs. In the money of the person: only they compare one with the other.
ALTER TABLE scenario ADD COLUMN price_month REAL CHECK (price_month >= 0);
ALTER TABLE scenario ADD COLUMN price_setup REAL CHECK (price_setup >= 0);       -- once, to install
ALTER TABLE scenario ADD COLUMN contract_months INTEGER CHECK (contract_months >= 0);
-- Who lives there and what each one does online, for "does this plan fit us?" (JSON).
ALTER TABLE scenario ADD COLUMN needs_json TEXT NOT NULL DEFAULT '{}';

-- Every time the person talked to the ISP, or to who watches over it, about a problem.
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

-- "I am going to play", "I have a meeting": a light watch while it lasts, and what happened in it.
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

-- Whether the ISP meddles: made-up DNS answers, broken IPv6, closed ports.
CREATE TABLE network_check (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    at              TEXT NOT NULL,
    data_json       TEXT NOT NULL
) STRICT;

CREATE INDEX network_check_by_scenario ON network_check (scenario_id, at);

-- The map asks for the runs of a plan each time it is drawn, and there may be thousands.
CREATE INDEX run_on_plan ON run (plan_id) WHERE plan_id IS NOT NULL;
