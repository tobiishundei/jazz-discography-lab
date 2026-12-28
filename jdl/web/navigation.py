"""Return links that keep list conditions, and compact links for notes."""
from urllib.parse import parse_qsl, urlencode, urlsplit
import re

from flask import request, url_for
from markupsafe import Markup, escape

from .i18n import t

_PAGING = ('sort', 'direction', 'page', 'page_size')
_RESEARCH = ('source', 'date', 'place', 'title', 'recording_title', 'review_required',
             'section', 'personnel_names', 'match')
# kind: (endpoint, endpoint values, accepted conditions, label)
LISTS = {
    'sessions': ('web.search_page', {'section': 'sessions'}, _RESEARCH + _PAGING, 'media.back_search'),
    'recordings': ('web.search_page', {'section': 'recordings'}, _RESEARCH + _PAGING, 'media.back_search'),
    'personnel': ('web.search_page', {'section': 'personnel'},
                  ('source', 'name', 'role', 'match') + _PAGING, 'media.back_search'),
    'reviews': ('web.review_view', {},
                ('source', 'reason', 'q', 'disabled') + _PAGING, 'review.back'),
    'gallery': ('web.media_gallery', {},
                _RESEARCH + _PAGING + ('scope', 'q') + tuple('gallery_' + key for key in _PAGING),
                'media.back_gallery'),
    'library': ('web.media_library', {}, ('q',) + _PAGING, 'media.back_library'),
    'albums': ('web.album_search', {},
               ('source', 'title', 'number', 'year', 'track_title', 'personnel_names', 'review', 'match') + _PAGING,
               'album.back_search'),
}
DETAILS = frozenset(('web.detail_page', 'web.media_edition', 'web.media_track', 'web.album_detail',
                     'web.album_edition'))
MAX_ORIGIN = 4000


def _listing():
    """The kind of list the current request shows, if it is one."""
    view = request.view_args or {}
    if request.endpoint in ('web.search_page', 'web.pending') and request.args:
        section = view.get('section')
        return section if section in ('sessions', 'recordings', 'personnel') else None
    return {'web.review_view': 'reviews', 'web.media_gallery': 'gallery',
            'web.media_library': 'library',
            'web.album_search': 'albums' if request.args else None}.get(request.endpoint)


def _encode(kind, pairs):
    accepted = LISTS[kind][2]
    kept = [(key, value) for key, value in pairs if key in accepted and value.strip()]
    if not kept and LISTS[kind][0] in ('web.search_page', 'web.album_search'):
        kept = [('page', '1')]  # A search without conditions still shows its results.
    origin = kind + '?' + urlencode(kept)
    return origin if len(origin) <= MAX_ORIGIN else None


def _submitted():
    values = (request.form if request.method == 'POST' else request.args).getlist('origin')
    if len(values) != 1 or len(values[0]) > MAX_ORIGIN:
        return None
    kind, separator, query = values[0].partition('?')
    if not separator or kind not in LISTS:
        return None
    try:
        return _encode(kind, parse_qsl(query, keep_blank_values=True, max_num_fields=200))
    except ValueError:
        return None


def return_origin():
    """A list name and its conditions; never an address."""
    kind = _listing()
    return _encode(kind, request.args.items(multi=True)) if kind else _submitted()


def return_link():
    """The list a detail page was opened from. Its address is always built here."""
    origin = _submitted()
    if origin is None:
        return None
    kind, _, query = origin.partition('?')
    endpoint, values, _, label = LISTS[kind]
    return dict(kind=kind, href=url_for(endpoint, **values) + ('?' + query if query else ''), label=t(label))


def active_menu():
    """The menu entry the current page belongs to, by the address that entry opens."""
    path = request.path
    if path.startswith('/media'):
        origin = _submitted()
        kind = origin.partition('?')[0] if origin else None
        gallery = (path == '/media/gallery' or
                   path.startswith('/media/edition/') and kind != 'library' or
                   path.startswith('/media/track/') and kind == 'gallery')
        return '/media/gallery' if gallery else '/media'
    if path.startswith('/albums/') and path not in ('/albums/detail', '/albums/edition'):
        return '/sources'
    first = path.removeprefix('/search').split('/')[1]
    return '/dictionaries/roles' if first == 'dictionaries' else '/' + first


def _short_url(url):
    parts = urlsplit(url)
    host = parts.netloc.removeprefix('www.')
    rest = url.split(parts.netloc, 1)[1].rstrip('/')
    return host + rest if len(host + rest) <= 40 else host + '/…' + rest[-12:]


def note_links(text):
    """Show addresses in a note briefly; the stored note is unchanged."""
    result, end = Markup(), 0
    for match in re.finditer(r'https?://[^\s<>"「」『』（）、。]+', text or ''):
        url = match[0].rstrip('.,;:!?\'')
        while url.endswith(')') and url.count(')') > url.count('('):
            url = url[:-1].rstrip('.,;:!?\'')
        try:
            short = _short_url(url)
            if not urlsplit(url).netloc:
                continue
        except ValueError:
            continue
        result += escape(text[end:match.start()])
        result += Markup('<a href="{0}" title="{0}" target="_blank" rel="noopener noreferrer">{1}</a>').format(url, short)
        end = match.start() + len(url)
    return result + escape((text or '')[end:])


def init_navigation(app):
    @app.url_defaults
    def keep_origin(endpoint, values):
        if endpoint in DETAILS and 'origin' not in values:
            origin = return_origin()
            if origin:
                values['origin'] = origin

    app.jinja_env.globals.update(return_origin=return_origin, return_link=return_link,
                                active_menu=active_menu)
    app.jinja_env.filters['note_links'] = note_links
