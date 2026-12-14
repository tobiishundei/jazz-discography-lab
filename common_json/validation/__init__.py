"""Independent validation of complete, single-snapshot common JSON documents."""
from ..errors import CommonJSONError
from ..schema import validate_structure
from ..serialization import check
from ..identifiers import decode
from .identifiers import validate_identifiers, PRIMARY
from .references import validate_references
from .link_occurrences import validate_link_occurrences
from .link_summaries import validate_link_summaries


def validate(document):
    """Validate without transformation or reconstruction; return audit metrics."""
    validate_structure(document)
    if document["schema_version"] in ("0.2.0", "0.3.0"):
        _validate_dictionary_snapshot(document["extensions"]["role_dictionary"])
        scoped = document["schema_version"] == "0.3.0"
        effective = None
        if "modifier_dictionary" in document["extensions"]:
            effective = _validate_modifier_snapshot(document["extensions"]["modifier_dictionary"],
                                                     expected_version=2 if scoped else 1)
        for segment in document["personnel_segments"]:
            _validate_personnel_reviews(segment, effective if scoped else None, scoped=scoped)
        _validate_condition_positions(document)
    try:
        if len(document['sources']) != 1 or len(document['source_snapshots']) != 1:
            raise CommonJSONError('Validation supports exactly one source snapshot')
        prefix = decode(document['source_snapshots'][0]['source_snapshot_id'], 'source_snapshot')[1]
        for collection, field in PRIMARY.items():
            if collection in ('sources', 'source_snapshots', 'subjects', 'reference_impacts'):
                continue
            for row in document[collection]:
                check(list(decode(row[field])[1][:2]), list(prefix), 'snapshot scope')
        check(document['quality']['collection_counts'],
              {k: len(v) for k, v in document.items() if isinstance(v, list)}, 'collection counts')
        result = dict(identifiers=validate_identifiers(document),
                      references=validate_references(document),
                      link_occurrences=validate_link_occurrences(document),
                      link_summaries=dict(validate_link_summaries(document)))
        result['review_positions'] = _review_positions(document)
        return result
    except (KeyError, TypeError, IndexError) as exc:
        raise CommonJSONError('Invalid semantic validation input') from exc


def _review_positions(document):
    """Check every review-recording occurrence, including non-review links."""
    selected = {}
    for i, row in enumerate(document['recordings']):
        needed = row['release_link_summary']['review_link_count'] > 0
        if needed != ('review_required_recording' in row):
            raise CommonJSONError('Review recording coverage')
        if needed:
            pos = len(selected)
            check(row['review_required_recording']['origin'],
                  dict(dataset='generated/review-required-recordings', positions=[pos]), 'review recording origin')
            selected[i] = pos
    expected = {}; actual = {}
    flags = ('external_identity_verified', 'physical_release_verified', 'recording_assignment_verified')
    for wrapper in document['recording_release_links']:
        kind = wrapper['record_kind']
        if kind in ('numbered_link_result', 'special_link_result'):
            for field in flags:
                if type(wrapper[kind][field]) is not bool:
                    raise CommonJSONError('Invalid verification flag: ' + field)
        if kind == 'integrated_link_result':
            i, j, n = wrapper['origin']['positions']
            if i in selected:
                expected[selected[i], j, n] = (wrapper['recording_release_link_id'], wrapper[kind])
        elif kind == 'review_required_recording_link':
            pos = tuple(wrapper['origin']['positions'])
            if pos in actual:
                raise CommonJSONError('Duplicate review position')
            actual[pos] = (wrapper['recording_release_link_id'], wrapper[kind])
    check(sorted(map(list, expected)), sorted(map(list, actual)), 'review position coverage')
    for pos, (lid, payload) in expected.items():
        check([lid, payload], list(actual[pos]), 'review position evidence')
    return dict(recordings=len(selected), occurrences=len(expected))


def _validate_dictionary_snapshot(snapshot):
    """Verify stored semantic hashes; raw file hashes are provenance only."""
    from jdl.personnel.role_dictionary import canonical_bytes, digest, merge_role_dictionaries
    standard = snapshot['standard']
    user = snapshot['user']
    try:
        for record in [standard] + ([user] if user['present'] else []):
            check(record['version'], record['content']['version'], 'dictionary version')
            check(record['sha256'], digest(canonical_bytes(record['content'])), 'dictionary content hash')
        effective = merge_role_dictionaries(standard['content'], user['content'] if user['present'] else {'version': 1, 'entries': []})
        check(snapshot['effective_sha256'], digest(canonical_bytes(effective)), 'effective dictionary hash')
    except (ValueError, KeyError, TypeError) as exc:
        raise CommonJSONError('Invalid dictionary snapshot') from exc


def _validate_modifier_snapshot(snapshot, *, expected_version=1):
    """Validate the recorded vocabulary independently of live files."""
    from jdl.personnel.role_dictionary import canonical_bytes, digest
    from jdl.personnel.modifier_dictionary import effective_snapshot_map, empty_user_dictionary
    standard = snapshot['standard']
    user = snapshot['user']
    try:
        check(snapshot['snapshot_version'], expected_version, 'modifier snapshot version')
        for record in [standard] + ([user] if user['present'] else []):
            check(record['version'], record['content']['version'], 'modifier dictionary version')
            check(record['sha256'], digest(canonical_bytes(record['content'])), 'modifier dictionary content hash')
        effective = effective_snapshot_map(standard['content'],
            user['content'] if user['present'] else empty_user_dictionary(), expected_version)
        check(snapshot['effective_sha256'], digest(canonical_bytes(effective)), 'effective modifier dictionary hash')
        return effective
    except (ValueError, KeyError, TypeError) as exc:
        raise CommonJSONError('Invalid modifier dictionary snapshot') from exc


def _validate_personnel_reviews(node, effective=None, *, scoped=False):
    """Validate references local to the containing personnel node."""
    roles = node.get("roles", [])
    if scoped and node.get('status') == 'parsed_partial':
        names = node.get('names', [])
        items = node.get('review_items', [])
        unresolved = [i for i in items if i['code'] in ('personnel_boundary', 'role_completion_ambiguous')]
        if (len(names) != 1 or not roles or not node.get('reason') or not unresolved
                or any(node.get(k) for k in ('components', 'participants', 'alternative_names', 'number_spec_raw', 'scope_ambiguous'))
                or any(r.get('numbers') is not None or r.get('number_spec_raw') for r in roles)
                or any(not i.get('text_raw') or i['text_raw'] not in node.get('text_raw', '') or 'role_index' in i for i in unresolved)):
            raise CommonJSONError('Invalid partial personnel evidence')
    for item in node.get("review_items", []):
        index = item.get("role_index")
        if index is not None and not 0 <= index < len(roles):
            raise CommonJSONError("Invalid review role index")
        if item["code"] == "additional_information":
            if index is None or item["text_raw"] not in roles[index].get("additional_information", []):
                raise CommonJSONError("Invalid additional information review")
    for alias in node.get("person_aliases", []):
        if alias["name"] not in node.get("names", []):
            raise CommonJSONError("Invalid person alias assignment")
    if effective is not None:
        from jdl.personnel.role_dictionary import normalize_role_key
        role_modifiers = {entry['modifier'] for entry in effective.values() if entry['scope'] == 'role'}
        for role in roles:
            for info in role.get('additional_information', []):
                if info not in role_modifiers:
                    raise CommonJSONError('Invalid scoped role modifier')
        seen = set()
        for item in node.get('person_modifiers', []):
            try:
                key = normalize_role_key(item['text_raw'])
                definition = effective.get(key)
                if definition != {'modifier': item['modifier'], 'scope': 'person'}:
                    raise CommonJSONError('Invalid scoped person modifier')
                if node.get('names', []).count(item['name']) != 1:
                    raise CommonJSONError('Invalid person modifier assignment')
                pair = (item['name'], item['modifier'])
                if pair in seen:
                    raise CommonJSONError('Duplicate person modifier assignment')
                seen.add(pair)
                # Both spellings must occur together in the containing raw
                # statement, not merely somewhere else in the document.
                import re
                evidence = re.escape(item['text_raw']) + r'\s+' + re.escape(item['name'])
                if not re.search(r'(?<!\w)' + evidence + r'(?!\w)', node.get('text_raw', '')):
                    raise CommonJSONError('Missing raw person modifier evidence')
            except (ValueError, TypeError, KeyError) as exc:
                raise CommonJSONError('Invalid person modifier evidence') from exc
    for component in node.get("components", []):
        _validate_personnel_reviews(component, effective, scoped=scoped)


def _validate_condition_positions(document):
    segments = {s["personnel_segment_id"]: s for s in document["personnel_segments"]}
    conditions = {c["personnel_condition_id"]: c for c in document["personnel_conditions"]}
    keys = ("role_index", "component_path", "condition_group_number")
    for condition in conditions.values():
        if "role_index" not in condition:
            if any(k in condition for k in keys[1:]):
                raise CommonJSONError("Incomplete condition role position")
            continue
        try:
            node = segments[condition["personnel_segment_id"]]
            for index in condition["component_path"]:
                node = node["components"][index]
            role = node["roles"][condition["role_index"]]
            for key in ("role", "numbers", "number_spec_raw", "condition_group_number"):
                check(condition.get(key), role.get(key), "condition role evidence")
        except (KeyError, IndexError, TypeError) as exc:
            raise CommonJSONError("Invalid condition role position") from exc
    for link in document["personnel_condition_links"]:
        condition = conditions.get(link["personnel_condition_id"])
        if condition is None:
            raise CommonJSONError("Missing personnel condition")
        for key in keys:
            check(link.get(key), condition.get(key), "condition link role position")
