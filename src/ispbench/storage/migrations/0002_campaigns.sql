-- Schema version 2: campaigns that run by themselves (docs/plano/04-dados.md, 4.4).

-- The local times of the day, a JSON array of "HH:MM"; runs_per_day is its length.
ALTER TABLE campaign ADD COLUMN times TEXT NOT NULL DEFAULT '[]';

-- A scheduled moment that was reached and not measured, and why (another network, no network...).
-- A moment with neither a run nor a skip was simply missed: the computer was off.
CREATE TABLE campaign_skip (
    id              INTEGER PRIMARY KEY,
    campaign_id     TEXT NOT NULL REFERENCES campaign(id) ON DELETE CASCADE,
    at              TEXT NOT NULL,
    reason          TEXT NOT NULL                       -- no_network | other_network | other_medium | busy
) STRICT;

CREATE INDEX campaign_skip_by_campaign ON campaign_skip (campaign_id, at);

-- The history lists every scenario together, newest first.
CREATE INDEX run_by_start ON run (started_at);
