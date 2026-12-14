"""Canonical v1 identifiers. Decode returns namespace and string components."""
import re
from urllib.parse import quote, unquote_to_bytes
from .errors import IdentifierError

REGISTRY = dict(source_document='D', source_snapshot='DH', subject='DU', session='DHS', metadata_block='DHSB', recording_table='DHSBT', recording='DHSBTR', personnel_segment='DHSBG', personnel_reference='DHSB', personnel_link='DHSBT', personnel_condition='DHSBGC', personnel_condition_link='DHSBGC', release_statement='DHSBL', release_identifier='DHSBLP', recording_release_reference='DHSBTRF', recording_catalog_number='DHSBTRFN', release_catalog_number='DHSBLPN', reference_impact='ij', candidate_association='kql')

def decode(value, expected=None):
    if type(value) is not str: raise IdentifierError('ID must be a string')
    prefix, version, ns, *encoded = value.split(':') if value.count(':') >= 2 else ('','','')
    if (prefix,version)!=('jdl','v1') or (expected is not None and ns!=expected): raise IdentifierError('Invalid ID prefix or namespace')
    parts=[]
    for item in encoded:
        try: p=unquote_to_bytes(item).decode('utf-8','strict')
        except UnicodeError as exc: raise IdentifierError('Invalid UTF-8') from exc
        if not p or quote(p,safe='-._~')!=item: raise IdentifierError('Noncanonical component')
        parts.append(p)
    if ns=='recording_release_link':
        if not parts or parts[0] not in ('numbered','special'): raise IdentifierError('Invalid link kind/order')
        pattern='qDHSBTRFN' if parts[0]=='numbered' else 'qDHSBTRF'
    else: pattern=REGISTRY.get(ns)
    if pattern is None or len(pattern)!=len(parts): raise IdentifierError('Unknown namespace or wrong arity')
    for symbol,p in zip(pattern,parts):
        if symbol=='H' and not re.fullmatch('[0-9a-f]{64}',p): raise IdentifierError('Invalid SHA-256')
        if symbol in 'BTRGCLPFN' and not re.fullmatch('[1-9][0-9]*',p): raise IdentifierError('Invalid positive integer')
        if symbol=='q' and p not in ('numbered','special'): raise IdentifierError('Invalid kind')
        if symbol in 'ijk': decode(p,{'i':'personnel_condition','j':'personnel_link','k':'recording_release_link'}[symbol])
        if symbol=='l': decode(p,'release_catalog_number' if parts[1]=='numbered' else 'release_identifier')
    return ns,tuple(parts)


def identifier(namespace, *parts):
    """Generate a canonical identifier, requiring integer coordinates."""
    if type(namespace) is not str:
        raise IdentifierError('Namespace must be a string')
    if namespace == 'recording_release_link':
        pattern = {'numbered': 'qDHSBTRFN', 'special': 'qDHSBTRF'}.get(parts[0]) if parts and type(parts[0]) is str else None
    else:
        pattern = REGISTRY.get(namespace)
    if pattern is None or len(pattern) != len(parts):
        raise IdentifierError('Unknown namespace or wrong arity')
    for symbol, part in zip(pattern, parts):
        if symbol in 'BTRGCLPFN':
            if type(part) is not int or part <= 0:
                raise IdentifierError('Coordinate must be a positive integer')
        elif type(part) is not str or not part:
            raise IdentifierError('Component must be a nonempty string')
    try:
        value = ':'.join(['jdl', 'v1', namespace, *(quote(str(p), safe='-._~') for p in parts)])
    except (UnicodeError, ValueError) as exc:
        raise IdentifierError('Invalid component encoding') from exc
    decode(value, namespace)
    return value
