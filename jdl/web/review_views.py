from flask import current_app, request, render_template, abort
from jdl.search.review_queries import search_reviews, CODES
from .metadata_views import display_sources

# Reasons that a dictionary entry can remove; the rows of these lead to the dictionaries.
FIXABLE = dict(unknown_role='likely', additional_information='likely', personnel_boundary='sometimes',
               role_completion_ambiguous='sometimes', other='sometimes')


def review_view():
    db = current_app.config['DATABASE']
    sources = display_sources(db)
    selected = [value for value in request.args.getlist('source') if value]
    if any(value not in {s['source_document_id'] for s in sources} for value in selected):
        abort(400)
    options = dict(reason=request.args.get('reason',''), query=request.args.get('q','').strip(), include_disabled=request.args.get('disabled')=='1', sort=request.args.get('sort','source'), descending=request.args.get('direction','asc')=='desc')
    if request.args.get('direction','asc') not in ('asc','desc'):
        abort(400)
    try:
        options.update(page=int(request.args.get('page',1)), page_size=int(request.args.get('page_size',50)))
        result = search_reviews(db, source_ids=selected, **options)
    except ValueError:
        abort(400)
    return render_template('review_list.html', sources=sources, selected=selected, codes=CODES, fixable=FIXABLE, options=options, result=result)
