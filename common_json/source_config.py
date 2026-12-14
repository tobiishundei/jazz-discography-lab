"""Source metadata shared by CLI and Web UI."""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SourceConfig:
    key: str
    document_key: str
    name: str
    subject_key: str
    subject_name: str
    subject_type: str
    html_path: Path
    source_url: str
