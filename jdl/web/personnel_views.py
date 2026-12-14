from flask import abort, current_app, render_template, request, url_for
from jdl.search.matching import personnel_matches
from jdl.search.personnel_activity import activity


def personnel_detail(item):
    names=list(dict.fromkeys(g['name'] for g in personnel_matches(item['record'],None,None,'exact') if g['name']))
    name=request.args.get('name',names[0] if len(names)==1 else '')
    if name and name not in names: abort(400)
    tab=request.args.get('tab','sessions')
    if tab not in ('sessions','recordings','peers','evidence'): abort(400)
    try: page=int(request.args.get('page','1'))
    except ValueError: abort(400)
    if page<1: abort(400)
    data=activity(current_app.config['DATABASE'],name) if name else None
    if data and not any(r['record_id']==item['record_id'] and r['source_document_id']==item['source_document_id'] and r['common_json_document_id']==item['common_json_document_id'] for r in data['evidence']):
        return render_template('detail.html',stale=True,section='personnel',label='演奏者'),409
    def link(**changes):
        args=dict(section='personnel',record_id=item['record_id'],source_id=item['source_document_id'],artifact=item['common_json_document_id'],name=name,tab=tab,page=1)
        args.update(changes)
        return url_for('web.detail_page',**args)
    rows=data[tab] if data else []
    return render_template('personnel_research.html',item=item,names=names,name=name,data=data,tab=tab,page=page,rows=rows[(page-1)*50:page*50],total=len(rows),link=link)
