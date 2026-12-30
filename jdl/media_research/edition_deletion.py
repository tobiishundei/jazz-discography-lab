"""Delete one edition with everything registered under it, after a verified backup.

Only registrations are removed: never music files, original images or source
materials. Captured recording evidence is kept, as in unlinking, and managed
image copies stay on disk until the explicit cleanup of unused images.
"""
import hashlib
import json

from .artwork import ArtworkRepository
from .bundle import _bundle_locked
from .database import transaction
from .repository import ChangedEditionError, _dicts, _row

_OWNED = "track_id IN (SELECT track_id FROM edition_tracks WHERE edition_id=?)"
# In the order of deletion: nothing is removed before the rows that refer to it.
_PARTS = (("media_sources", _OWNED), ("recording_media_links", _OWNED),
          ("recording_note_tracks", _OWNED), ("edition_tracks", "edition_id=?"),
          ("artworks", "edition_id=?"), ("edition_album_origins", "edition_id=?"))


class EditionDeletion:
    def __init__(self, repository):
        self.path = repository.path

    @staticmethod
    def _contents(db, edition_id):
        edition = _row(db, "editions", "edition_id", edition_id)
        parts = {table: _dicts(db.execute(f"SELECT * FROM {table} WHERE {owned} ORDER BY 1", (edition_id,)))
                 for table, owned in _PARTS}
        state = json.dumps([dict(edition), parts], sort_keys=True).encode("ascii")
        return parts, hashlib.sha256(state).hexdigest()

    def preview(self, edition_id):
        """{table: number of rows deleted with the edition}, and a fingerprint of that state."""
        with transaction(self.path) as db:
            parts, fingerprint = self._contents(db, edition_id)
        return {table: len(rows) for table, rows in parts.items()}, fingerprint

    def delete(self, edition_id, fingerprint):
        """Delete exactly the confirmed state, or nothing. Returns the backup path."""
        with transaction(self.path, write=True) as db:
            parts, current = self._contents(db, edition_id)
            if current != fingerprint:
                raise ChangedEditionError("The edition changed; check it again")
            saved = _bundle_locked(self.path, db, reason="before-delete")
            for table, owned in _PARTS:
                db.execute(f"DELETE FROM {table} WHERE {owned}", (edition_id,))
            db.execute("DELETE FROM editions WHERE edition_id=?", (edition_id,))
            for sha in {row["asset_sha256"] for row in parts["artworks"]}:
                ArtworkRepository._forget_unused(db, sha)
            return saved
