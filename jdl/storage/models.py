"""Structured storage operation results."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ImportResult:
    status: str
    path: str
    source_document_id: str | None = None
    source_snapshot_id: str | None = None
    common_json_document_id: int | None = None
    payload_sha256: str | None = None
    payload_size_bytes: int | None = None
    active: bool | None = None
    inserted: dict = field(default_factory=lambda: dict(source_documents=0, source_snapshots=0, common_json_documents=0))
    error: str | None = None


@dataclass(frozen=True)
class BatchResult:
    results: list[ImportResult]
    not_processed: list[str]
    internal_error: str | None = None

    @property
    def exit_code(self):
        if self.internal_error is not None:
            return 4
        if any(r.status == 'failed_storage' for r in self.results):
            return 3
        return int(any(r.status.startswith('rejected_') for r in self.results))


class ManagementError(ValueError):
    """Requested management operation is invalid."""
