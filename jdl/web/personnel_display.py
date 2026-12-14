"""Presentation-only role/participation rows; never modify source records."""


from jdl.search.recording_facts import reference_evidence


def modifier_reviews(segment, role_index):
    """Use stored role-local review evidence, not the presence of a modifier."""
    return [item['text_raw'] for item in segment.get('review_items', [])
            if item.get('code') == 'additional_information' and item.get('role_index') == role_index]


def role_rows(segment, conditions, session_id, *, inherited=False, reference_review=None):
    roles = segment.get('roles') or [{}]
    specs = [r.get('number_spec_raw') or '' for r in roles]
    scoped = [bool(s or r.get('numbers') is not None) for r, s in zip(roles, specs)]
    mixed = any(scoped) and not all(scoped)
    uncertain = bool(segment.get('context_review_required') or segment.get('scope_ambiguous')
                     or segment.get('qualifier_raw') or segment.get('alternative_names')
                     or (segment.get('session_id') != session_id if reference_review is None else reference_review))
    extra = list(dict.fromkeys(v for v in [segment.get('number_spec_raw')] + [
        c.get('number_spec_raw') for c in conditions
        if c.get('personnel_segment_id') == segment.get('personnel_segment_id')
    ] if v and v not in specs))
    rows = []
    unscoped_seen = False
    for index, (r, spec, has_scope) in enumerate(zip(roles, specs, scoped)):
        review = uncertain or (inherited and (has_scope or bool(segment.get('number_spec_raw')))) or (mixed and (not has_scope or unscoped_seen))
        if not has_scope:
            unscoped_seen = True
        if not spec and isinstance(r.get('numbers'), list) and r['numbers']:
            spec = ','.join(map(str, r['numbers']))
        if len(roles) == 1 and not spec and len(extra) == 1:
            spec = extra.pop()
            review = True
        rows.append(dict(role=r.get('role') or '—', spec=spec, review=review,
                         numbers=r.get('numbers'), additional_information=r.get('additional_information', []),
                         modifier_reviews=modifier_reviews(segment, index), state=(spec + '（要確認）' if spec else '要確認') if review else spec))
    if extra:
        rows.append(dict(role='—', spec='', review=True, numbers=None,
                         state=' / '.join(extra) + '（要確認）'))
    return rows


def session_groups(item):
    rel = item['related']
    groups = {}
    for c in rel.get('personnel_candidates', []):
        p = c['segment']
        groups.setdefault(p['personnel_segment_id'], []).append(c)
    for p in rel.get('personnel_segments', []):
        groups.setdefault(p['personnel_segment_id'], [dict(segment=p)])
    for candidates in groups.values():
        p = candidates[0]['segment']
        flags = [reference_evidence(c, item['record_id']) for c in candidates]
        inherited = any(i for i, _ in flags)
        review = any(r for _, r in flags)
        reference_texts = list(dict.fromkeys((c.get('link') or {}).get('personnel_text_raw')
                                           for c, (i, _) in zip(candidates, flags)
                                           if i and (c.get('link') or {}).get('personnel_text_raw')))
        yield dict(segment=p, inherited=inherited, reference_texts=reference_texts,
                   rows=role_rows(p, rel.get('personnel_conditions', []), item['record_id'],
                                  inherited=inherited, reference_review=review))


def recording_groups(item, eligible_rows):
    groups = {}
    for row in eligible_rows:
        p = row['segment']
        group = groups.setdefault(p['personnel_segment_id'], dict(segment=p, rows=[], inherited=row.get('inherited', False),
                                                                        reference_texts=[row['reference_text']] if row.get('reference_text') else []))
        candidates = role_rows(p, item['related'].get('personnel_conditions', []), item['record'].get('session_id'), inherited=row.get('inherited', False), reference_review=row.get('reference_review'))
        matches = [r for r in candidates if r['role'] == row['role'] and r['spec'] == row['spec']]
        number = item['record'].get('explicit_number')
        clear = (not row.get('inherited') and len(matches) == 1 and not matches[0]['review'] and not any(r['review'] for r in candidates)
                 and isinstance(matches[0]['numbers'], list) and type(number) is int and number in matches[0]['numbers'])
        group['rows'].append(dict(role=row['role'], state='' if clear else row['state'],
                                  additional_information=row.get('additional_information', []),
                                  modifier_reviews=modifier_reviews(p, row.get('role_index'))))
    return list(groups.values())
