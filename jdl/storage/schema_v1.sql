CREATE TABLE source_documents (
    source_document_id TEXT PRIMARY KEY NOT NULL CHECK (length(source_document_id) > 0),
    source_document_key TEXT NOT NULL UNIQUE CHECK (length(source_document_key) > 0),
    name TEXT NOT NULL CHECK (length(name) > 0),
    source_url TEXT,
    registered_at TEXT NOT NULL CHECK (length(registered_at) > 0),
    active_common_json_document_id INTEGER NOT NULL,
    FOREIGN KEY (source_document_id, active_common_json_document_id)
        REFERENCES common_json_documents (source_document_id, common_json_document_id)
        DEFERRABLE INITIALLY DEFERRED
) STRICT;
CREATE TABLE source_snapshots (
    source_snapshot_id TEXT PRIMARY KEY NOT NULL CHECK (length(source_snapshot_id) > 0),
    source_document_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL CHECK (length(CAST(content_sha256 AS BLOB)) = 64 AND length(content_sha256) = 64 AND content_sha256 NOT GLOB '*[^0-9a-f]*'),
    content_size_bytes INTEGER NOT NULL CHECK (content_size_bytes >= 0),
    media_type TEXT NOT NULL CHECK (length(media_type) > 0),
    source_filename TEXT,
    source_url TEXT,
    registered_at TEXT NOT NULL CHECK (length(registered_at) > 0),
    UNIQUE (source_document_id, content_sha256),
    UNIQUE (source_document_id, source_snapshot_id),
    FOREIGN KEY (source_document_id) REFERENCES source_documents (source_document_id)
) STRICT;
CREATE TABLE common_json_documents (
    common_json_document_id INTEGER PRIMARY KEY,
    source_snapshot_id TEXT NOT NULL,
    source_document_id TEXT NOT NULL,
    schema_version TEXT NOT NULL CHECK (length(schema_version) > 0),
    identifier_encoding_version TEXT NOT NULL CHECK (length(identifier_encoding_version) > 0),
    payload_sha256 TEXT NOT NULL CHECK (length(CAST(payload_sha256 AS BLOB)) = 64 AND length(payload_sha256) = 64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    payload_size_bytes INTEGER NOT NULL CHECK (payload_size_bytes > 0),
    software_version TEXT,
    generator_revision TEXT,
    payload TEXT NOT NULL,
    registered_at TEXT NOT NULL CHECK (length(registered_at) > 0),
    UNIQUE (source_snapshot_id, payload_sha256),
    UNIQUE (source_document_id, common_json_document_id),
    FOREIGN KEY (source_document_id, source_snapshot_id)
        REFERENCES source_snapshots (source_document_id, source_snapshot_id),
    CHECK (CASE WHEN json_valid(payload) = 1 THEN
        json_type(payload) = 'object'
        AND json_type(payload, '$.schema_version') IS 'text'
        AND json_extract(payload, '$.schema_version') IS schema_version
        AND json_type(payload, '$.identifier_encoding_version') IS 'text'
        AND json_extract(payload, '$.identifier_encoding_version') IS identifier_encoding_version
        ELSE 0 END),
    CHECK (payload_size_bytes = length(CAST(payload AS BLOB)))
) STRICT;
PRAGMA application_id = 0x4A444C31;
PRAGMA user_version = 1;
