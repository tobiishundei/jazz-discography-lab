"""Shared common JSON generation from immutable source bytes."""
from .source_config import SourceConfig


def generate_document(raw: bytes, source: SourceConfig, *, paths=None, standard_only=False, progress=None):
    """Build a document without reading or writing source files."""
    from .adapters.jazzdisco import build_datasets
    from .transform import transform_review

    from jdl.personnel.role_dictionary import load_role_dictionary

    from jdl.personnel.modifier_dictionary import load_modifier_dictionary
    from jdl.personnel.role_recognition import RoleVocabulary

    dictionary = load_role_dictionary(paths=paths, standard_only=standard_only)
    modifiers = load_modifier_dictionary(paths=paths, standard_only=standard_only)
    vocabulary = RoleVocabulary(dictionary.roles, modifiers.modifiers, modifiers.person_modifiers)
    datasets, recording_results = build_datasets(raw, roles=vocabulary, structured_reviews=True, progress=progress)
    if progress is not None:
        progress('AP-05')
    return transform_review(
        datasets, recording_results=recording_results, raw=raw,
        document_key=source.document_key, name=source.name, source=source,
        dictionary_snapshot=dictionary.snapshot(),
        modifier_dictionary_snapshot=modifiers.snapshot(),
    )
