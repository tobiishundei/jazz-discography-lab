"""Public search result and input validation."""
from dataclasses import dataclass

@dataclass(frozen=True)
class SearchPage:
    items: list
    total_count: int
    page: int
    page_size: int
    total_pages: int
    unseparated_count: int = 0
    # Session search counts across all matched blocks, before pagination.
    # Other search types leave these fields unset.
    session_heading_count: int | None = None
    recording_block_count: int | None = None
    recording_count: int | None = None

class SearchError(ValueError):
    """Invalid search arguments."""
