-- Stable identifiers for syncing items across machines, and links between
-- local collections and collections shared through the sync server.

ALTER TABLE collections ADD COLUMN uuid TEXT;
ALTER TABLE folders ADD COLUMN uuid TEXT;
ALTER TABLE requests ADD COLUMN uuid TEXT;

UPDATE collections SET uuid = lower(hex(randomblob(16))) WHERE uuid IS NULL;
UPDATE folders SET uuid = lower(hex(randomblob(16))) WHERE uuid IS NULL;
UPDATE requests SET uuid = lower(hex(randomblob(16))) WHERE uuid IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_collections_uuid ON collections(uuid);
CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_uuid ON folders(uuid);
CREATE UNIQUE INDEX IF NOT EXISTS idx_requests_uuid ON requests(uuid);

CREATE TRIGGER IF NOT EXISTS trg_collections_uuid AFTER INSERT ON collections WHEN NEW.uuid IS NULL
BEGIN
    UPDATE collections SET uuid = lower(hex(randomblob(16))) WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_folders_uuid AFTER INSERT ON folders WHEN NEW.uuid IS NULL
BEGIN
    UPDATE folders SET uuid = lower(hex(randomblob(16))) WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_requests_uuid AFTER INSERT ON requests WHEN NEW.uuid IS NULL
BEGIN
    UPDATE requests SET uuid = lower(hex(randomblob(16))) WHERE id = NEW.id;
END;

CREATE TABLE IF NOT EXISTS cloud_links (
    collection_id  INTEGER PRIMARY KEY REFERENCES collections(id) ON DELETE CASCADE,
    remote_id      TEXT    NOT NULL UNIQUE,
    role           TEXT    NOT NULL,
    owner_email    TEXT    NOT NULL DEFAULT '',
    remote_version INTEGER NOT NULL DEFAULT 0,
    base_document  TEXT    NOT NULL DEFAULT '{}',
    last_synced_at TEXT
);
