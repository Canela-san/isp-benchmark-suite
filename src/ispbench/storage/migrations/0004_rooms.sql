-- Schema version 4: a scenario is an ISP in a home, and each run says in which room it was made
-- (docs/plano/04-dados.md, 4.4; docs/adr/0018).

-- The drawing of a home: walls, doors, names of the rooms and the router, in meters. Two
-- scenarios of the same home (two ISPs) share one.
CREATE TABLE floor_plan (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    drawing_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
) STRICT;

ALTER TABLE scenario ADD COLUMN plan_id TEXT REFERENCES floor_plan(id) ON DELETE SET NULL;

ALTER TABLE run ADD COLUMN room TEXT;                   -- what the person calls it: "Quarto"
ALTER TABLE run ADD COLUMN spot_x REAL;                 -- where in the plan, in meters
ALTER TABLE run ADD COLUMN spot_y REAL;
ALTER TABLE run ADD COLUMN plan_id TEXT;                -- which plan; kept when the plan goes

ALTER TABLE campaign ADD COLUMN room TEXT;              -- where the computer stays meanwhile
