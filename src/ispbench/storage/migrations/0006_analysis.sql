-- Schema version 6: what the person arranges to look at the data: labels and favorites, saved
-- filters, and the panels they build (docs/plano/12-analise-e-graficos.md).

ALTER TABLE run ADD COLUMN tags TEXT NOT NULL DEFAULT '[]';                -- JSON array of strings
ALTER TABLE run ADD COLUMN starred INTEGER NOT NULL DEFAULT 0;
ALTER TABLE scenario ADD COLUMN starred INTEGER NOT NULL DEFAULT 0;

-- A panel: its filters, its sides and its charts, as text (ispbench.explore.board).
CREATE TABLE board (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL CHECK (length(trim(name)) > 0),
    data_json       TEXT NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,         -- order in the list
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

-- Filters with a name, used by the history, the analysis and the command line.
CREATE TABLE saved_filter (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL CHECK (length(trim(name)) > 0),
    data_json       TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

-- The port of the cable agreed on less than before: 1,000 to 100 Mbps is a pair of wires that lost
-- contact. Seen by the watch, second by second.
CREATE TABLE port_drop (
    id              TEXT PRIMARY KEY,
    scenario_id     TEXT NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,                               -- NULL: not back when last seen
    before_mbps     REAL NOT NULL CHECK (before_mbps > after_mbps),
    after_mbps      REAL NOT NULL CHECK (after_mbps >= 0)  -- 0: no contact
) STRICT;

CREATE INDEX port_drop_by_scenario ON port_drop (scenario_id, started_at);

-- Runs by the cable with the port slower than it already was in the same place.
UPDATE run SET flags = json_insert(flags, '$[#]', 'port_below')
 WHERE iface_kind = 'ethernet' AND link_mbps IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM json_each(run.flags) WHERE value = 'port_below')
   AND link_mbps < (SELECT max(o.link_mbps) FROM run AS o
                     WHERE o.scenario_id = run.scenario_id AND o.iface_kind = 'ethernet'
                       AND o.computer_id IS run.computer_id AND o.adapter_key IS run.adapter_key);
