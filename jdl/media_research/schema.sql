CREATE TABLE recording_references (
    reference_id INTEGER PRIMARY KEY,
    source_document_id TEXT NOT NULL,
    source_snapshot_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256)=64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    recording_id TEXT NOT NULL,
    evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json) AND json_type(evidence_json)='object'),
    created_at TEXT NOT NULL,
    UNIQUE(source_document_id, source_snapshot_id, payload_sha256, recording_id)
) STRICT;
CREATE TABLE editions (
    edition_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK (length(trim(title))>0),
    artist TEXT,
    label TEXT,
    catalog_number TEXT,
    medium TEXT,
    release_year INTEGER CHECK (release_year BETWEEN 1 AND 9999),
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE TABLE edition_tracks (
    track_id INTEGER PRIMARY KEY,
    edition_id INTEGER REFERENCES editions(edition_id) ON DELETE RESTRICT,
    title TEXT NOT NULL CHECK (length(trim(title))>0),
    disc_number INTEGER CHECK (disc_number>0),
    disc_side TEXT CHECK (disc_side IS NULL OR (length(disc_side)=1 AND disc_side GLOB '[A-Z]' AND disc_number IS NULL)),
    track_number INTEGER CHECK (track_number>0),
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE TABLE media_sources (
    media_id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES edition_tracks(track_id) ON DELETE RESTRICT,
    kind TEXT NOT NULL CHECK (kind IN ('local_file','external_url','spotify_uri','physical')),
    locator TEXT NOT NULL CHECK (length(trim(locator))>0),
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(track_id,kind,locator)
) STRICT;
CREATE TABLE recording_media_links (
    link_id INTEGER PRIMARY KEY,
    reference_id INTEGER NOT NULL REFERENCES recording_references(reference_id) ON DELETE RESTRICT,
    track_id INTEGER NOT NULL REFERENCES edition_tracks(track_id) ON DELETE RESTRICT,
    confirmation TEXT NOT NULL CHECK (confirmation IN ('confirmed','needs_review')),
    evidence TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    confirmed_at TEXT,
    CHECK ((confirmation='confirmed' AND confirmed_at IS NOT NULL) OR
           (confirmation='needs_review' AND confirmed_at IS NULL)),
    UNIQUE(reference_id,track_id)
) STRICT;
CREATE INDEX tracks_by_edition ON edition_tracks(edition_id);
CREATE INDEX links_by_track ON recording_media_links(track_id);
CREATE TABLE artwork_assets (
    sha256 TEXT PRIMARY KEY NOT NULL CHECK (length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    format TEXT NOT NULL CHECK (format IN ('JPEG','PNG','WEBP')),
    byte_size INTEGER NOT NULL CHECK (byte_size BETWEEN 1 AND 20971520),
    width INTEGER NOT NULL CHECK (width BETWEEN 1 AND 10000),
    height INTEGER NOT NULL CHECK (height BETWEEN 1 AND 10000 AND width*height<=24000000),
    thumbnail_sha256 TEXT NOT NULL CHECK (length(thumbnail_sha256)=64 AND thumbnail_sha256 NOT GLOB '*[^0-9a-f]*'),
    thumbnail_size INTEGER NOT NULL CHECK (thumbnail_size BETWEEN 1 AND 1048576)
) STRICT;
CREATE TABLE artworks (
    artwork_id INTEGER PRIMARY KEY,
    edition_id INTEGER REFERENCES editions(edition_id) ON DELETE RESTRICT,
    asset_sha256 TEXT NOT NULL REFERENCES artwork_assets(sha256) ON DELETE RESTRICT,
    is_primary INTEGER NOT NULL CHECK (is_primary IN (0,1) AND (is_primary=0 OR edition_id IS NOT NULL)),
    source TEXT,
    rights_note TEXT,
    notes TEXT,
    original_filename TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX artworks_by_asset ON artworks(asset_sha256);
CREATE INDEX artworks_by_edition ON artworks(edition_id);
CREATE UNIQUE INDEX one_primary_artwork ON artworks(edition_id) WHERE is_primary=1;
CREATE TABLE edition_album_origins (
    origin_id INTEGER PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES editions(edition_id) ON DELETE CASCADE,
    source_url TEXT NOT NULL CHECK (length(trim(source_url))>0),
    anchor TEXT NOT NULL CHECK (length(anchor)>0),
    release_kind TEXT NOT NULL CHECK (release_kind IN ('album','related')),
    release_raw TEXT,
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256)=64 AND content_sha256 NOT GLOB '*[^0-9a-f]*'),
    evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json) AND json_type(evidence_json)='object'),
    created_at TEXT NOT NULL,
    UNIQUE(edition_id,source_url,anchor)
) STRICT;
CREATE INDEX origins_by_album ON edition_album_origins(source_url,anchor);
CREATE TABLE recording_notes (
    note_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK (length(trim(title))>0),
    artist TEXT,
    body TEXT NOT NULL CHECK (length(body)<=50000),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE TABLE recording_note_conclusions (
    conclusion_id INTEGER PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES recording_notes(note_id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position>0),
    item TEXT NOT NULL CHECK (length(trim(item))>0),
    value TEXT NOT NULL CHECK (length(trim(value))>0),
    basis TEXT,
    confirmation TEXT NOT NULL CHECK (confirmation IN ('confirmed','needs_review')),
    UNIQUE(note_id,position)
) STRICT;
CREATE TABLE recording_note_members (
    member_id INTEGER PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES recording_notes(note_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('recording','album_track')),
    source_key TEXT NOT NULL CHECK (length(source_key)>0),
    snapshot TEXT NOT NULL CHECK (length(snapshot)>0),
    version TEXT NOT NULL CHECK (length(version)>0),
    locator TEXT NOT NULL CHECK (length(locator)>0),
    evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json) AND json_type(evidence_json)='object'),
    basis TEXT,
    confirmation TEXT NOT NULL CHECK (confirmation IN ('confirmed','needs_review')),
    confirmed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(kind,source_key,snapshot,version,locator),
    CHECK ((confirmation='confirmed' AND confirmed_at IS NOT NULL) OR
           (confirmation='needs_review' AND confirmed_at IS NULL))
) STRICT;
CREATE INDEX recording_note_members_by_note ON recording_note_members(note_id);
CREATE TABLE recording_note_tracks (
    link_id INTEGER PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES recording_notes(note_id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES edition_tracks(track_id) ON DELETE CASCADE,
    basis TEXT,
    confirmation TEXT NOT NULL CHECK (confirmation IN ('confirmed','needs_review')),
    confirmed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(note_id,track_id),
    CHECK ((confirmation='confirmed' AND confirmed_at IS NOT NULL) OR
           (confirmation='needs_review' AND confirmed_at IS NULL))
) STRICT;
CREATE INDEX recording_note_tracks_by_track ON recording_note_tracks(track_id);
PRAGMA application_id = 0x4A444D31;
PRAGMA user_version = 4;
