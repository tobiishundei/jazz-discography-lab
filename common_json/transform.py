"""Public transformation entry points for implemented dataset scopes."""
from .domains import session_recording
from .schema import load_schema, validate_structure, SCHEMA_PATHS
from .errors import CommonJSONError
from .adapters.existing_datasets import normalize_existing_datasets


def transform_session_recording(data, *, raw, document_key, name):
    """Convert four datasets for one explicit source snapshot without modifying input."""
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    try:
        result = session_recording.convert(normalize_existing_datasets(data), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid session/recording input") from exc
    validate_structure(result)
    return result


def transform_personnel(data, *, raw, document_key, name):
    """Convert the ten session/recording and personnel datasets."""
    from .domains import personnel
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(personnel.SCOPE):
        raise CommonJSONError("Expected ten datasets")
    try:
        result = personnel.convert(normalized, load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid personnel input") from exc
    validate_structure(result)
    return result


def transform_release_statements(data, *, raw, document_key, name):
    """Convert the thirteen datasets through release statements and identifiers."""
    from .domains.release import statements
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(statements.SCOPE):
        raise CommonJSONError("Expected thirteen datasets")
    try:
        result = statements.convert(normalized, load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid release statement input") from exc
    validate_structure(result)
    return result


def transform_release_catalog(data, *, recording_results, raw, document_key, name):
    """Convert fifteen datasets using independently parsed recording references."""
    from .domains.release import catalog
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(catalog.SCOPE):
        raise CommonJSONError("Expected fifteen datasets")
    try:
        result = catalog.convert(normalized, normalize_existing_datasets(recording_results), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid catalog input") from exc
    validate_structure(result)
    return result


def transform_release_special(data, *, recording_results, raw, document_key, name):
    """Convert sixteen datasets including special references."""
    from .domains.release import special
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(special.SCOPE):
        raise CommonJSONError("Expected sixteen datasets")
    try:
        result = special.convert(normalized, normalize_existing_datasets(recording_results), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid special reference input") from exc
    validate_structure(result)
    return result


def transform_release_links(data, *, recording_results, raw, document_key, name):
    """Convert nineteen datasets through numbered and special link results."""
    from .domains.release import links
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(links.SCOPE):
        raise CommonJSONError("Expected nineteen datasets")
    try:
        result = links.convert(normalized, normalize_existing_datasets(recording_results), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid link input") from exc
    validate_structure(result)
    return result


def transform_integrated(data, *, recording_results, raw, document_key, name):
    """Convert twenty datasets through integrated recording results."""
    from .domains.derived import integrated
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(integrated.SCOPE):
        raise CommonJSONError("Expected twenty datasets")
    try:
        result = integrated.convert(normalized, normalize_existing_datasets(recording_results), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid integrated input") from exc
    validate_structure(result)
    return result


def transform_reverse_index(data, *, recording_results, raw, document_key, name):
    """Convert twenty-one datasets through reverse index results."""
    from .domains.derived import reverse_index
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(reverse_index.SCOPE):
        raise CommonJSONError("Expected twenty-one datasets")
    try:
        result = reverse_index.convert(normalized, normalize_existing_datasets(recording_results), load_schema(), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid reverse index input") from exc
    validate_structure(result)
    return result


def transform_review(data, *, recording_results, raw, document_key, name, source=None, dictionary_snapshot=None, modifier_dictionary_snapshot=None):
    """Convert twenty-four datasets through review results."""
    from .domains.derived import review
    if modifier_dictionary_snapshot is not None and dictionary_snapshot is None:
        raise CommonJSONError("Modifier snapshot requires a role dictionary snapshot")
    if type(raw) is not bytes or type(name) is not str or not name:
        raise CommonJSONError("Expected source bytes and nonempty source name")
    normalized = normalize_existing_datasets(data)
    if set(normalized) != set(review.SCOPE):
        raise CommonJSONError("Expected twenty-four datasets")
    version = ('0.3.0' if modifier_dictionary_snapshot is not None and
               modifier_dictionary_snapshot.get('snapshot_version') == 2 else
               '0.2.0' if dictionary_snapshot is not None else '0.1.0')
    try:
        result = review.convert(normalized, normalize_existing_datasets(recording_results), load_schema(SCHEMA_PATHS[version]), raw, document_key, name)
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError("Invalid review input") from exc
    if dictionary_snapshot is not None:
        import copy
        result["schema_version"] = version
        result["extensions"]["role_dictionary"] = copy.deepcopy(dictionary_snapshot)
        if modifier_dictionary_snapshot is not None:
            result["extensions"]["modifier_dictionary"] = copy.deepcopy(modifier_dictionary_snapshot)
    if source is not None:
        from .identifiers import identifier
        if (source.document_key, source.name) != (document_key, name):
            raise CommonJSONError("Source configuration mismatch")
        document_id = result['sources'][0]['source_document_id']
        result['sources'][0]['source_url'] = source.source_url
        result['source_snapshots'][0].update(
            source_url=source.source_url,
            source_filename=source.html_path.name,
            media_type='text/html',
        )
        result['subjects'] = [dict(
            subject_id=identifier('subject', document_key, source.subject_key),
            source_document_id=document_id,
            subject_key=source.subject_key,
            name_raw=source.subject_name,
            subject_type=source.subject_type,
        )]
        result['quality']['collection_counts']['subjects'] = 1
    validate_structure(result)
    return result
