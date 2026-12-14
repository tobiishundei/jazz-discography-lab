"""Strict input decoding and storage metadata extraction."""
import hashlib
import json
import math
from pathlib import Path
from common_json.errors import CommonJSONError
from common_json.validation import validate


class InvalidInput(ValueError):
    pass


class UnsupportedInput(InvalidInput):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput('Duplicate JSON key')
        result[key] = value
    return result


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise InvalidInput('Nonfinite number')
    return result


def reject_constant(value):
    raise InvalidInput('Nonfinite number')


def text_field(row, key, optional=False):
    value = row.get(key)
    if optional and value is None:
        return None
    if type(value) is not str or (not optional and (not value or value.startswith('\0'))):
        raise InvalidInput('Invalid metadata: ' + key)
    return value


def reject_surrogates(document):
    pending = [document]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            try:
                value.encode('utf-8', errors='strict')
            except UnicodeEncodeError as exc:
                raise InvalidInput('Unpaired Unicode surrogate') from exc
        elif isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def read_input(path):
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise InvalidInput(str(exc)[:500]) from exc
    try:
        text = raw.decode('utf-8', errors='strict')
        document = json.loads(text, object_pairs_hook=unique_object,
                              parse_float=finite_float, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise InvalidInput(str(exc)[:500]) from exc
    if not isinstance(document, dict):
        raise InvalidInput('Expected JSON object')
    reject_surrogates(document)
    for key, supported in [('schema_version', ('0.1.0', '0.2.0', '0.3.0')), ('identifier_encoding_version', ('v1',))]:
        value = text_field(document, key)
        if value not in supported:
            raise UnsupportedInput('Unsupported ' + key)
    try:
        validate(document)
    except CommonJSONError as exc:
        raise InvalidInput(str(exc)[:500]) from exc
    source = document['sources'][0]
    snapshot = document['source_snapshots'][0]
    s = tuple(text_field(source, k) for k in ('source_document_id', 'source_document_key', 'name')) + (text_field(source, 'source_url', True),)
    size = snapshot.get('content_size_bytes')
    if type(size) is not int or not 0 <= size <= 2**63-1:
        raise InvalidInput('Invalid content_size_bytes')
    h = text_field(snapshot, 'content_sha256')
    if len(h) != 64 or any(c not in '0123456789abcdef' for c in h):
        raise InvalidInput('Invalid content_sha256')
    t = (text_field(snapshot, 'source_snapshot_id'), text_field(snapshot, 'source_document_id'), h, size, text_field(snapshot, 'media_type'), text_field(snapshot, 'source_filename', True), text_field(snapshot, 'source_url', True))
    if t[1] != s[0]:
        raise InvalidInput('Snapshot source mismatch')
    return raw, text, s, t, hashlib.sha256(raw).hexdigest()
