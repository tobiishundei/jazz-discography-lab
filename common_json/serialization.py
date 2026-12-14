"""Deterministic JSON text, preserving JSON value types."""
import json
import math
from .errors import SerializationError


def _validate(value, active):
    kind = type(value)
    if kind in (str, int, bool, type(None)):
        return
    if kind is float and math.isfinite(value):
        return
    if kind not in (dict, list):
        raise SerializationError('Expected a JSON value')
    if id(value) in active:
        raise SerializationError('Circular JSON value')
    active.add(id(value))
    try:
        if kind is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise SerializationError('JSON keys must be strings')
                _validate(item, active)
        else:
            for item in value:
                _validate(item, active)
    finally:
        active.remove(id(value))


def canonical(value):
    """Return deterministic UTF-8-compatible JSON text with final newline."""
    try:
        _validate(value, set())
        result = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + '\n'
        result.encode('utf-8')
        return result
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, SerializationError):
            raise
        raise SerializationError('Invalid JSON value') from exc


def check(actual, expected, label):
    if canonical(actual) != canonical(expected):
        raise SerializationError(f'Mismatch: {label}')
