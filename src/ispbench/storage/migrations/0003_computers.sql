-- Schema version 3: who measured and with what, and runs that can be set aside or thrown away
-- (docs/plano/04-dados.md, 4.4).

-- The computers that measured. The id is a keyed digest of the system's own identifier: the same
-- computer is recognized, and the identifier cannot be read back. No serial number, no host name.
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

ALTER TABLE run ADD COLUMN computer_id TEXT REFERENCES computer(id);
ALTER TABLE run ADD COLUMN adapter_key TEXT;            -- the model of the card: pci:168c:003e
ALTER TABLE run ADD COLUMN adapter_name TEXT;
ALTER TABLE run ADD COLUMN router_name TEXT;            -- maker and model, as the router says

-- Kept and shown, but out of every average, verdict and comparison.
ALTER TABLE run ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1));

-- In the trash since then; NULL: not in the trash.
ALTER TABLE run ADD COLUMN deleted_at TEXT;

-- Tells a changed router from the same one. Never exported, like the rest of this table.
ALTER TABLE run_private ADD COLUMN gateway_mac TEXT;

-- With the cable and the Wi-Fi on at the same time, measure by one and then by the other.
ALTER TABLE campaign ADD COLUMN every_link INTEGER NOT NULL DEFAULT 0
    CHECK (every_link IN (0, 1));

CREATE INDEX run_by_computer ON run (computer_id) WHERE computer_id IS NOT NULL;
CREATE INDEX run_in_trash ON run (deleted_at) WHERE deleted_at IS NOT NULL;
