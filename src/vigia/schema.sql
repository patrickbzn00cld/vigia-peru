-- Normalized schema for OCDS compiled releases (one row per contracting process).
-- SQLite for now; kept to portable SQL so it can move to Postgres later.

CREATE TABLE IF NOT EXISTS processes (
    ocid                    TEXT PRIMARY KEY,
    release_id              TEXT,
    release_date            TEXT,
    buyer_id                TEXT,
    title                   TEXT,
    status                  TEXT,
    procurement_method      TEXT,
    procurement_method_details TEXT,
    main_category           TEXT,
    tender_value            REAL,
    tender_currency         TEXT,
    number_of_tenderers     INTEGER,
    date_published          TEXT,
    source_file             TEXT
);

CREATE TABLE IF NOT EXISTS parties (
    party_id    TEXT PRIMARY KEY,
    name        TEXT,
    identifier_scheme TEXT,
    identifier_id     TEXT,
    region      TEXT
);

-- A party can play several roles in several processes.
CREATE TABLE IF NOT EXISTS process_parties (
    ocid        TEXT NOT NULL REFERENCES processes(ocid) ON DELETE CASCADE,
    party_id    TEXT NOT NULL REFERENCES parties(party_id),
    role        TEXT NOT NULL,
    PRIMARY KEY (ocid, party_id, role)
);

CREATE TABLE IF NOT EXISTS awards (
    ocid        TEXT NOT NULL REFERENCES processes(ocid) ON DELETE CASCADE,
    award_id    TEXT NOT NULL,
    status      TEXT,
    award_date  TEXT,
    amount      REAL,
    currency    TEXT,
    PRIMARY KEY (ocid, award_id)
);

CREATE TABLE IF NOT EXISTS award_suppliers (
    ocid        TEXT NOT NULL,
    award_id    TEXT NOT NULL,
    party_id    TEXT NOT NULL REFERENCES parties(party_id),
    PRIMARY KEY (ocid, award_id, party_id),
    FOREIGN KEY (ocid, award_id) REFERENCES awards(ocid, award_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS contracts (
    ocid        TEXT NOT NULL REFERENCES processes(ocid) ON DELETE CASCADE,
    contract_id TEXT NOT NULL,
    award_id    TEXT,
    status      TEXT,
    date_signed TEXT,
    amount      REAL,
    currency    TEXT,
    PRIMARY KEY (ocid, contract_id)
);

-- Audit trail: what was loaded, when, and what was skipped.
CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    source_file TEXT NOT NULL,
    releases_seen    INTEGER NOT NULL,
    releases_loaded  INTEGER NOT NULL,
    releases_skipped INTEGER NOT NULL,
    skip_reasons     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_processes_buyer ON processes(buyer_id);
CREATE INDEX IF NOT EXISTS idx_award_suppliers_party ON award_suppliers(party_id);
