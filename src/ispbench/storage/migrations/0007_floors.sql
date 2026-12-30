-- Schema version 7: a home with more than one floor, and the picture its plan is drawn over
-- (docs/plano/14-planta-e-mapa.md, docs/adr/0021). The drawings of before stay as they are and are
-- read as they were; each one is written in the new way when it is next changed.

ALTER TABLE run ADD COLUMN floor TEXT;                  -- which one the spot is on; NULL: the first

-- The plan of the building, or a photo of it, under the drawing. It never leaves this computer.
CREATE TABLE floor_plan_image (
    plan_id         TEXT NOT NULL REFERENCES floor_plan(id) ON DELETE CASCADE,
    floor           TEXT NOT NULL,
    image           BLOB NOT NULL,                      -- saved again by the app: only pixels
    place_json      TEXT NOT NULL,                      -- where, how big, how faded, locked
    PRIMARY KEY (plan_id, floor)
) STRICT;
