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
