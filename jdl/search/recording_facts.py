import re

def session_recording_rows(recordings):
    """Display-only expansion of dash titles and adjacent release references."""
    previous = None
    rows = []
    previous_release = None
    for recording in recordings:
        raw = recording.get("matrix_raw") or ""
        number = recording.get("explicit_number")
        prefix = re.match(r"^([0-9]+)\.\s*", raw)
        matrix = raw[prefix.end():] if prefix and number == int(prefix[1]) else raw
        title = recording.get("title_raw") or ""
        table = recording.get("recording_table_id")
        row_number = recording.get("row_number")
        if (title == "-" and table and previous
                and previous[0] == table and type(row_number) is int
                and type(previous[1]) is int and row_number == previous[1] + 1
                and previous[2] not in ("", "-")):
            title = previous[2]
        releases = recording.get("releases_raw")
        if (releases == "-" and table and previous_release
                and previous_release[0] == table and type(row_number) is int
                and type(previous_release[1]) is int
                and row_number == previous_release[1] + 1
                and previous_release[2] not in (None, "", "-")):
            releases = previous_release[2]
        previous_release = (table, row_number, releases)
        rows.append(dict(recording=recording, number=number, matrix=matrix, title=title, releases=releases))
        previous = (table, row_number, title)
    return rows


def recording_display_row(item):
    for row in session_recording_rows(item['related'].get('recordings', [])):
        if row['recording']['recording_id'] == item['record_id']:
            return row
    return session_recording_rows([item['record']])[0]


def reference_evidence(candidate, session_id):
    """Conservative interpretation of stored link status; no source mutation."""
    segment = candidate['segment']
    link = candidate.get('link') or {}
    inherited = (link.get('link_status') in ('reference_candidate', 'review_required')
                 and link.get('reference_type') in ('personnel_reference', 'session_reference')
                 and link.get('target_session_id') == segment.get('session_id'))
    uncertain = (bool(link.get('review_reasons')) or link.get('link_status') in ('review_required', 'unresolved')
                 or (inherited and link.get('reference_status') != 'candidate')
                 or (segment.get('session_id') != session_id and not inherited))
    return inherited, uncertain


def recording_personnel_rows(item):
    # Retain uncertain roles rather than assigning an unscoped role to a take.
    number = item['record'].get('explicit_number')
    seen = set()
    for candidate in item['related'].get('personnel_candidates', []):
        p = candidate['segment']
        if p['personnel_segment_id'] in seen:
            continue
        seen.add(p['personnel_segment_id'])
        inherited, reference_review = reference_evidence(candidate, item['record'].get('session_id'))
        roles = p.get('roles') or []
        scoped = any(r.get('number_spec_raw') or r.get('numbers') is not None for r in roles)
        for role_index, role in enumerate(roles or [{}]):
            numbers = role.get('numbers')
            spec = role.get('number_spec_raw')
            uncertain = bool(p.get('context_review_required') or p.get('scope_ambiguous') or p.get('qualifier_raw') or p.get('alternative_names') or reference_review)
            if isinstance(numbers, list) and numbers and type(number) is int:
                if number not in numbers and not uncertain and not inherited:
                    continue
                state = '要確認'
            elif scoped or spec or p.get('number_spec_raw') or uncertain:
                state = '要確認'
            else:
                state = ''
            yield dict(segment=p, role_index=role_index, role=role.get('role') or '—', spec=spec or '', state=state, additional_information=role.get('additional_information', []), inherited=inherited, reference_review=reference_review, reference_text=(candidate.get('link') or {}).get('personnel_text_raw') if inherited else None)
