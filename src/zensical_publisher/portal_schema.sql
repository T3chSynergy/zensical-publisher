-- Schema der Portal-Datenbank (portal.db), Version 1.
-- Gemeinsame Quelle für zensical-publisher (portal init-db) und die Tests des Portals.
-- Jede Änderung braucht eine neue Version (SCHEMA_VERSION in portal.py) und eine Migration.
-- Listen (Gruppen, Muster) stehen als JSON-Array in einer Textspalte.

-- Bereiche: wie ein Eintrag unter sites: in config.yaml. NULL = Vorgabe aus defaults.
CREATE TABLE IF NOT EXISTS areas (
    id                      INTEGER PRIMARY KEY,
    name                    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    path                    TEXT NOT NULL,
    mode                    TEXT NOT NULL DEFAULT 'folder' CHECK (mode IN ('folder', 'subfolders')),
    slug                    TEXT,
    description             TEXT,
    read_groups             TEXT NOT NULL DEFAULT '[]',
    edit_groups             TEXT NOT NULL DEFAULT '[]',
    exclude                 TEXT NOT NULL DEFAULT '[]',
    ignore                  TEXT,
    strict                  INTEGER,
    max_delete_ratio        REAL,
    delete_guard_min_files  INTEGER,
    enabled                 INTEGER NOT NULL DEFAULT 1,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    updated_by              TEXT
);

-- Zeitpläne: area_id NULL = alle Websites. time ist die Ortszeit des Servers (HH:MM),
-- weekdays eine Bitmaske (Mo = 1 … So = 64). last_slot ist der zuletzt ausgelöste
-- Termin (Ortszeit, yyyy-MM-ddTHH:mm); die Zeitsteuerung des Portals setzt ihn per
-- Vergleich-und-Tausch (Schutz vor Doppelstart).
CREATE TABLE IF NOT EXISTS schedules (
    id          INTEGER PRIMARY KEY,
    area_id     INTEGER REFERENCES areas(id) ON DELETE CASCADE,
    time        TEXT NOT NULL,
    weekdays    INTEGER NOT NULL DEFAULT 127,
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_slot   TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    updated_by  TEXT
);

-- Aufträge. kind: run (veröffentlichen), preview (Vorschau bauen), rollback.
-- Ziel: area_id (Bereich aus dem Portal) und/oder site (Name oder slug, auch für
-- Einträge aus config.yaml und einzelne Websites eines subfolders-Bereichs);
-- beides NULL = alle Websites (nur kind = run).
-- release: nur rollback, Version zum Zurückschalten (NULL = die vorige).
-- status: queued, running, cancelling (Abbruch angefordert), dann done, warnings,
-- failed, blocked (Löschschutz), aborted oder cancelled.
-- message: während des Laufs der grobe Stand, danach das Ergebnis.
-- pid: Prozess, der den Auftrag ausführt (zum harten Beenden).
CREATE TABLE IF NOT EXISTS jobs (
    id                   INTEGER PRIMARY KEY,
    kind                 TEXT NOT NULL DEFAULT 'run' CHECK (kind IN ('run', 'preview', 'rollback')),
    area_id              INTEGER REFERENCES areas(id) ON DELETE CASCADE,
    site                 TEXT,
    release              TEXT,
    force                INTEGER NOT NULL DEFAULT 0,
    allow_mass_delete    INTEGER NOT NULL DEFAULT 0,
    trigger              TEXT NOT NULL DEFAULT 'manual',
    schedule_id          INTEGER REFERENCES schedules(id) ON DELETE SET NULL,
    requested_by         TEXT NOT NULL,
    requested_at         TEXT NOT NULL,
    status               TEXT NOT NULL DEFAULT 'queued',
    started_at           TEXT,
    finished_at          TEXT,
    run_id               INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    message              TEXT,
    pid                  INTEGER,
    cancel_requested_at  TEXT,
    cancel_requested_by  TEXT
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs (status, id);

-- Verlauf: ein Eintrag je Lauf (auch Läufe aus der Aufgabenplanung) und je Website.
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL DEFAULT 'run',
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    trigger      TEXT NOT NULL,
    selection    TEXT,
    exit_code    INTEGER,
    summary      TEXT
);

CREATE TABLE IF NOT EXISTS run_sites (
    run_id    INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    slug      TEXT NOT NULL,
    name      TEXT NOT NULL,
    area_id   INTEGER REFERENCES areas(id) ON DELETE SET NULL,
    status    TEXT NOT NULL,
    message   TEXT,
    warnings  TEXT NOT NULL DEFAULT '[]',
    added     INTEGER NOT NULL DEFAULT 0,
    changed   INTEGER NOT NULL DEFAULT 0,
    removed   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, slug)
);
CREATE INDEX IF NOT EXISTS run_sites_slug ON run_sites (slug, run_id);

CREATE TABLE IF NOT EXISTS audit (
    id       INTEGER PRIMARY KEY,
    at       TEXT NOT NULL,
    user     TEXT NOT NULL,
    area_id  INTEGER REFERENCES areas(id) ON DELETE SET NULL,
    action   TEXT NOT NULL,
    details  TEXT
);
CREATE INDEX IF NOT EXISTS audit_area ON audit (area_id, id);

-- Kleine Statuswerte, z. B. scheduler_heartbeat (letztes Lebenszeichen der Zeitsteuerung, UTC).
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
