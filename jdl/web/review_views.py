from flask import current_app, request, render_template, abort
from jdl.search.review_queries import search_reviews, CODES
from .metadata_views import display_sources


def review_view():
    db = current_app.config['DATABASE']
    sources = display_sources(db)
    source = request.args.get('source','')
    if source and source not in {s['source_document_id'] for s in sources}:
        abort(400)
    options = dict(reason=request.args.get('reason',''), query=request.args.get('q','').strip(), include_disabled=request.args.get('disabled')=='1', sort=request.args.get('sort','source'))
    try:
        options.update(page=int(request.args.get('page',1)), page_size=int(request.args.get('page_size',50)))
        result = search_reviews(db, source_ids=[source] if source else [], **options)
    except ValueError:
        abort(400)
    return render_template('review_list.html', sources=sources, source=source, codes=CODES, options=options, result=result)
