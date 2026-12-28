CREATE TABLE album_sources (
    album_source_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),
    artist_name TEXT NOT NULL CHECK (length(trim(artist_name)) > 0),
    source_url TEXT NOT NULL CHECK (length(source_url) > 0),
    is_enabled INTEGER NOT NULL CHECK (is_enabled IN (0,1)),
    active_analysis_id INTEGER NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    registered_at TEXT NOT NULL CHECK (length(registered_at) > 0),
    updated_at TEXT NOT NULL CHECK (length(updated_at) > 0),
    FOREIGN KEY (album_source_id, active_analysis_id)
        REFERENCES album_analyses (album_source_id, analysis_id)
        DEFERRABLE INITIALLY DEFERRED
) STRICT;
CREATE TABLE album_analyses (
    analysis_id INTEGER PRIMARY KEY,
    album_source_id INTEGER NOT NULL REFERENCES album_sources (album_source_id),
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64 AND content_sha256 NOT GLOB '*[^0-9a-f]*'),
    content_size_bytes INTEGER NOT NULL CHECK (content_size_bytes >= 0),
    source_filename TEXT NOT NULL CHECK (length(source_filename) > 0),
    software_version TEXT,
    dictionaries TEXT NOT NULL CHECK (json_valid(dictionaries) AND json_type(dictionaries) = 'object'),
    result_sha256 TEXT NOT NULL CHECK (length(result_sha256) = 64 AND result_sha256 NOT GLOB '*[^0-9a-f]*'),
    page_payload TEXT NOT NULL CHECK (json_valid(page_payload) AND json_type(page_payload) = 'object'),
    registered_at TEXT NOT NULL CHECK (length(registered_at) > 0),
    UNIQUE (album_source_id, analysis_id),
    UNIQUE (album_source_id, content_sha256, result_sha256)
) STRICT;
CREATE TABLE albums (
    analysis_id INTEGER NOT NULL REFERENCES album_analyses (analysis_id),
    anchor TEXT NOT NULL CHECK (length(anchor) > 0),
    position INTEGER NOT NULL CHECK (position > 0),
    title_raw TEXT NOT NULL,
    label TEXT,
    catalog_number TEXT,
    year INTEGER,
    payload TEXT NOT NULL CHECK (json_valid(payload) AND json_type(payload) = 'object'),
    PRIMARY KEY (analysis_id, anchor),
    UNIQUE (analysis_id, position)
) STRICT;
CREATE TABLE album_checks (
    check_id INTEGER PRIMARY KEY,
    analysis_id INTEGER NOT NULL REFERENCES album_analyses (analysis_id),
    source_document_id TEXT NOT NULL CHECK (length(source_document_id) > 0),
    source_name TEXT NOT NULL CHECK (length(source_name) > 0),
    payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    software_version TEXT,
    payload TEXT NOT NULL CHECK (json_valid(payload) AND json_type(payload) = 'object'),
    checked_at TEXT NOT NULL CHECK (length(checked_at) > 0),
    UNIQUE (check_id, analysis_id)
) STRICT;
CREATE TABLE album_recording_links (
    check_id INTEGER NOT NULL,
    analysis_id INTEGER NOT NULL,
    anchor TEXT NOT NULL,
    session_number INTEGER NOT NULL CHECK (session_number > 0),
    position_in_table INTEGER NOT NULL CHECK (position_in_table > 0),
    recording_id TEXT NOT NULL CHECK (length(recording_id) > 0),
    number_basis TEXT NOT NULL CHECK (number_basis IN ('row','heading','none')),
    matrix_basis TEXT NOT NULL CHECK (matrix_basis IN ('same','not_compared')),
    PRIMARY KEY (check_id, anchor, session_number, position_in_table),
    FOREIGN KEY (check_id, analysis_id) REFERENCES album_checks (check_id, analysis_id),
    FOREIGN KEY (analysis_id, anchor) REFERENCES albums (analysis_id, anchor)
) STRICT;
CREATE INDEX album_recording_links_recording ON album_recording_links (recording_id);
PRAGMA application_id = 0x4A444C41;
PRAGMA user_version = 1;
