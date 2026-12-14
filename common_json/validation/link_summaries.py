"""Independent G-4 D audit: summaries, nested positions and reverse index."""
from collections import Counter, defaultdict
from common_json.identifiers import decode
from common_json.errors import CommonJSONError


def validate_link_summaries(out):
    counts = Counter()
    def require(ok, message):
        if not ok:
            raise CommonJSONError('Summary integrity: ' + message)
    def parts(value, ns):
        return decode(value, ns)[1]
    def coordinates(p):
        return (p[2], *(int(v) for v in p[3:]))
    def summary(rows, saved, label):
        expected = dict(link_count=len(rows),
                        adopted_link_count=sum(r['source_link_adopted'] for r in rows),
                        review_link_count=sum(r['review_required'] for r in rows),
                        candidate_count=sum(len(r['link_candidates']) for r in rows),
                        adopted_candidate_count=sum(len(r['adopted_candidates']) for r in rows),
                        status_only_count=sum(r['link_status'] in ('release_status_only', 'recording_status_only') for r in rows))
        require(set(saved)==set(expected), label+' summary fields')
        for k,v in expected.items():
            require(type(saved[k]) is int and saved[k]==v, label+' '+k)
            counts['summary_fields'] += 1
        counts['summary_objects'] += 1
    refs = defaultdict(list)
    for r in out['recording_release_references']:
        refs[r['recording_id']].append(r)
    links = defaultdict(list)
    reverse = []
    for w in out['recording_release_links']:
        kind=w['record_kind']
        if kind=='integrated_link_result':
            i,j,n=w['origin']['positions']
            links[i,j].append((n,w))
        elif kind=='reverse_index':
            reverse.append(w)
    expected_reverse=defaultdict(list)
    for i,r in enumerate(out['recordings']):
        rid=r['recording_id']; rp=parts(rid,'recording'); all_rows=[]
        for j,ref in enumerate(refs.pop(rid,[])):
            fp=parts(ref['recording_release_reference_id'],'recording_release_reference')
            require(fp[:-1]==rp, rid+' reference parent')
            rows=[]
            for n,(position,w) in enumerate(sorted(links.pop((i,j),[]),key=lambda pair:pair[0])):
                require(position==n,rid+' nested link position')
                lid=w['recording_release_link_id']; lp=parts(lid,'recording_release_link')
                require((lp[1:-1] if lp[0]=='numbered' else lp[1:])==fp,lid+' nested link parent')
                x=w['integrated_link_result']; rows.append(x)
                for t in x['link_candidates']:
                    kind='numbered' if 'number_index' in t else 'special'
                    key=(kind,t['source_id'],t['block_number'],t['line_number'],t['part_number'])
                    if kind=='numbered': key+=(t['number_index'],)
                    expected_reverse[key].append(dict(recording_identity=list(coordinates(rp)),reference_number=ref['reference_number'],number_index=x.get('number_index'),link_status=x['link_status'],source_link_adopted=x['source_link_adopted'],review_required=x['review_required'],recording_id=rid,recording_release_link_id=lid))
                counts['nested_link_positions']+=1
            summary(rows,ref['release_link_summary'],ref['recording_release_reference_id'])
            all_rows.extend(rows)
        summary(all_rows,r['release_link_summary'],rid)
    require(not refs and not links,'unconsumed references or nested links')
    keys=sorted(expected_reverse)
    require(len(reverse)==len(keys),'reverse target coverage')
    for i,(w,key) in enumerate(zip(reverse,keys)):
        x=w['reverse_index']; kind=key[0]
        require(w['origin']['positions']==[i],'reverse position')
        require(x['identity_kind']==kind and tuple(x['release_identity'])==key[1:],'reverse identity/order')
        p=parts(x['target_id'],'release_catalog_number' if kind=='numbered' else 'release_identifier')
        require(coordinates(p)==key[1:],'reverse target coordinates')
        rows=expected_reverse[key]
        require(type(x['recording_link_count']) is int and x['recording_link_count']==len(rows),'reverse count')
        # Strict scalar types and ordered membership, including multiplicity.
        import json
        require(json.dumps(x['recording_links'],sort_keys=True,allow_nan=False)==json.dumps(rows,sort_keys=True,allow_nan=False),'reverse membership/order')
        counts['reverse_targets']+=1
        counts['reverse_associations']+=len(rows)
    return counts
