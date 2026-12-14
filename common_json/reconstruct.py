"""Public reconstruction of all 24 datasets from a single source snapshot."""
from .domains.derived import review, integrated
from .domains.release import links
from .errors import CommonJSONError
from .identifiers import identifier
from .references import SnapshotScope, CoordinateIndex
from .schema import validate_structure
from .serialization import check


def reconstruct(document):
    """Return independent datasets; reject partial or multi-snapshot documents.

    Structural and reconstruction checks do not replace independent semantic
    validation or verification of the original source bytes.
    """
    validate_structure(document)
    try:
        check(document['manifest']['dataset_scope'], list(review.SCOPE),
              'complete dataset scope')
        if len(document['sources']) != 1 or len(document['source_snapshots']) != 1:
            raise CommonJSONError('Expected exactly one source and snapshot')
        source = document['sources'][0]
        snapshot = document['source_snapshots'][0]
        scope = SnapshotScope(source['source_document_key'], snapshot['content_sha256'])
        check(source['source_document_id'], identifier('source_document', scope.document_key), 'source ID')
        check(snapshot['source_snapshot_id'], scope.snapshot_id, 'snapshot ID')
        check(snapshot['source_document_id'], source['source_document_id'], 'snapshot parent')
        index = CoordinateIndex(document, scope)
        for collection, namespace in (('sessions', 'session'), ('metadata_blocks', 'metadata_block'), ('recording_tables', 'recording_table'), ('recordings', 'recording')):
            for row in document[collection]:
                index.coordinates(row[namespace + '_id'])
        check(document['quality']['collection_counts'],
              {key: len(value) for key, value in document.items()
               if isinstance(value, list)}, 'collection counts')
        result = review.reconstruct(document, scope)
        _check_integrated_evidence(result)
        check(sorted(result), sorted(review.SCOPE), 'reconstructed dataset scope')
        return result
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError('Invalid reconstruction input') from exc


def _check_integrated_evidence(result):
    """Require each integrated link to match exactly one source link result."""
    evidence = {}
    for row in result[links.NUMBERED] + result[links.SPECIAL]:
        key = integrated.link_key(row)
        if key in evidence:
            raise CommonJSONError('Duplicate source link identity')
        evidence[key] = row
    for recording in result[integrated.DATASET]:
        for reference in recording['release_references']:
            for row in reference['release_links']:
                key = integrated.link_key(row)
                if key not in evidence:
                    raise CommonJSONError('Missing or repeated integrated link evidence')
                check(row, evidence.pop(key), 'integrated link evidence')
    if evidence:
        raise CommonJSONError('Unconsumed source link evidence')
