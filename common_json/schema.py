"""Structural validation against the tracked common JSON schema."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError as MetaSchemaError
from .errors import CommonJSONError
from .serialization import canonical

DEFAULT_SCHEMA_PATH = (Path(__file__).resolve().parent /
                       'schemas/common-json.schema.json')
SCHEMA_PATHS = {'0.1.0': DEFAULT_SCHEMA_PATH,
                '0.2.0': DEFAULT_SCHEMA_PATH.with_name('common-json-0.2.0.schema.json'),
                '0.3.0': DEFAULT_SCHEMA_PATH.with_name('common-json-0.3.0.schema.json')}
DRAFT = 'https://json-schema.org/draft/2020-12/schema'


class SchemaError(CommonJSONError):
    """Schema loading or structural validation failure."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SchemaError(f'Duplicate schema key: {key}')
        result[key] = value
    return result


def load_schema(path=None):
    """Load a fresh schema; never fall back to a prototype."""
    path = DEFAULT_SCHEMA_PATH if path is None else Path(path)
    try:
        schema = json.loads(path.read_text(encoding='utf-8'),
                            object_pairs_hook=_unique_object)
        canonical(schema)
        if not isinstance(schema, dict) or schema.get('$schema') != DRAFT:
            raise SchemaError('Expected Draft 2020-12 schema')
        Draft202012Validator.check_schema(schema)
    except (OSError, ValueError, MetaSchemaError) as exc:
        if isinstance(exc, SchemaError):
            raise
        raise SchemaError(f'Cannot load schema: {path}') from exc
    return schema


def validate_structure(document, *, schema_path=None):
    """Return None on success; raise on invalid JSON or schema mismatch.

    Reference integrity and domain semantics are separate validation steps.
    """
    canonical(document)
    if schema_path is None:
        version = document.get('schema_version') if isinstance(document, dict) else None
        if not isinstance(version, str) or version not in SCHEMA_PATHS:
            raise SchemaError('Unsupported schema_version')
        schema_path = SCHEMA_PATHS[version]
    validator = Draft202012Validator(load_schema(schema_path))
    error = next(validator.iter_errors(document), None)
    if error is not None:
        pointer = ''.join('/' + str(p).replace('~', '~0').replace('/', '~1')
                          for p in error.absolute_path)
        raise SchemaError(f'{pointer or "/"}: {error.message}')
