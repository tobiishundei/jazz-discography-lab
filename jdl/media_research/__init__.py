"""Independent user-managed media research (Stage 12-B backend)."""
from .database import MediaResearchError, connect_media, initialize_media, media_path
from .references import StaleRecordingError, capture_recording, reference_state
from .recording_notes import RecordingNotes
from .repository import MediaRepository, validate_locator
from .backup import create_backup, restore_backup
from .artwork import ArtworkRepository
from .album_origins import AlbumOrigins
from .bundle import create_media_bundle, restore_media_bundle
from .carry_over import CarryOver
from .edition_deletion import EditionDeletion

__all__ = ["MediaResearchError", "StaleRecordingError", "MediaRepository",
           "connect_media", "initialize_media", "media_path", "capture_recording",
           "reference_state", "validate_locator", "create_backup", "restore_backup",
           "ArtworkRepository", "AlbumOrigins", "CarryOver", "EditionDeletion", "RecordingNotes",
           "create_media_bundle", "restore_media_bundle"]
