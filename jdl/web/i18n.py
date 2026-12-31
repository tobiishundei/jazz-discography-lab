"""Presentation-only localization for the web interface."""
import json
from pathlib import Path
from string import Formatter
from flask import request
from markupsafe import Markup
from jdl.search.date_display import format_recording_date, format_release_date, format_place, date_evidence, unique_date_places

LANGUAGES = ("ja", "en")
COOKIE = "jdl_language"

def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate translation key: {key}")
        result[key] = value
    return result


def _load(language):
    return json.loads((Path(__file__).parent / "locales" / f"{language}.json").read_text(encoding="utf-8"), object_pairs_hook=_unique)


CATALOGS = {language: _load(language) for language in LANGUAGES}

def validate_catalogs():
    ja, en = (CATALOGS[x] for x in LANGUAGES)
    if ja.keys() != en.keys():
        raise ValueError("Translation keys differ")
    for key in ja:
        a, b = ja[key], en[key]
        if isinstance(a, dict):
            if not isinstance(b, dict) or a.keys() != b.keys() or set(a) != {"one", "other"}:
                raise ValueError(key)
            pairs = [(a[k], b[k]) for k in a]
        else:
            pairs = [(a, b)]
        for x, y in pairs:
            if not all(isinstance(v, str) and v.strip() for v in (x, y)):
                raise ValueError(key)
            fields = lambda v: sorted(f for _, f, _, _ in Formatter().parse(v) if f is not None)
            if fields(x) != fields(y):
                raise ValueError(key)


validate_catalogs()

def ui_language():
    saved = request.cookies.get(COOKIE)
    if saved in LANGUAGES:
        return saved
    preferred = request.accept_languages.best
    return "ja" if preferred and preferred.lower().split("-")[0] == "ja" else "en"


def translate(language, key, **values):
    value = CATALOGS[language][key]
    if isinstance(value, dict):
        value = value["one" if values["count"] == 1 else "other"]
    return value.format(**{k: f"{v:,}" if type(v) is int else v for k, v in values.items()})


def t(key, **values):
    return translate(ui_language(), key, **values)


def init_i18n(app):
    app.jinja_env.globals.update(t=t, ui_language=ui_language, fact_label=fact_label, participation_label=participation_label, management_messages=management_messages,
                                 date_label=date_label, release_date_label=release_date_label, place_label=place_label, date_evidence=date_evidence,
                                 unique_date_places=unique_date_places, ui_icon=ui_icon)


# Internal captions are stable; do not match mutable display translations.
_UI_LABEL_KEYS = {'セッション名': 'research.session_name', '日付（原資料表記）': 'research.date_raw', '場所（原資料表記）': 'research.place_raw', 'セクション': 'research.section', '演奏者・共演候補（1行1名）': 'research.candidate_names', '日付': 'research.date', '場所': 'research.place', '曲名': 'research.title', '人名（1行1名）': 'research.names', '名前・別名': 'research.alias', '楽器・役割': 'research.role', '日付（時系列）': 'research.confirmed_date', '資料': 'research.source', '識別子': 'research.id', '名称': 'research.name_generic', 'マトリックス番号': 'research.matrix', '名前': 'research.name', 'レーベル': 'research.label', 'カタログ番号': 'research.catalog', 'アーティスト・レーベル': 'research.subject', '関連セッション数': 'research.related_sessions_count', '関連セッション': 'research.related_sessions', '関連録音曲': 'research.related_recordings_plain', '演奏者記述': 'research.personnel_entry', 'リリース識別子': 'research.release_ids', '関連録音候補': 'research.linked_recordings', '関連リリース候補': 'research.linked_releases', 'Recording title': 'research.block_recording_title', 'Review required': 'research.block_review_filter'}

def ui_label(value):
    key = _UI_LABEL_KEYS.get(value)
    return t(key) if key else value


def date_label(fact):
    return format_recording_date(fact, t)


def release_date_label(fact):
    return format_release_date(fact, t)


def place_label(fact):
    return format_place(fact, t)


def fact_label(value):
    if value == '記述なし':
        return t('research.missing')
    if value == '未分離（原表記）':
        return t('research.unseparated_raw')
    return value


def participation_label(value):
    if value == '要確認':
        return t('research.review')
    if value.endswith('（要確認）'):
        return t('research.review_spec', spec=value[:-5])
    return value


def management_messages():
    return {k: v for k, v in CATALOGS[ui_language()].items() if k.startswith("management.")}


# Locally authored outline SVGs; no external resources or user-supplied markup.
_ICON_PATHS = {'home': '<path d="M3 10 12 3l9 7v11H3z M9 21v-7h6v7"/>', 'session': '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-13 5h1m4 0h1m4 0h1"/>', 'recording': '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2"/><path d="M6 12a6 6 0 0 1 6-6m6 6a6 6 0 0 1-6 6"/>', 'person': '<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2z"/>', 'people': '<circle cx="9" cy="7" r="3"/><path d="M2 21v-3a7 7 0 0 1 14 0v3z M16 4a3 3 0 0 1 0 6m2 3a5 5 0 0 1 4 5v3"/>', 'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.2"/>', 'database': '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>', 'book': '<path d="M12 6C8 3 5 3 2 4v15c4-1 7 0 10 2 3-2 6-3 10-2V4c-3-1-6-1-10 2z M12 6v15"/>', 'original': '<path d="M5 2h9l5 5v15H5zM14 2v5h5m-8 5-3 3 3 3m2-6 3 3-3 3"/>', 'analysis': '<path d="M5 2h9l5 5v15H5zM14 2v5h5M10 11H9v3l-1 1 1 1v3h1m4-8h1v3l1 1-1 1v3h-1"/>', 'heading': '<path d="M5 2h9l5 5v15H5zM14 2v5h5M8 11h8m-8 4h8m-8 4h5"/>', 'group': '<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>', 'album': '<rect x="3" y="4" width="13" height="16" rx="1"/><path d="M16 6a6.5 6.5 0 0 1 0 12M16 10.5a1.5 1.5 0 0 1 0 3"/>', 'release': '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>', 'eye': '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>', 'eye-off': '<path d="M3 3l18 18M2 12s4-7 10-7 10 7 10 7-1 2-3 4M15 19c-1 .2-2 .3-3 .3-6 0-10-7-10-7l3-4"/>', 'in-use': '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/>', 'not-in-use': '<circle cx="12" cy="12" r="8"/>', 'search': '<circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 6 6"/>', 'music': '<path d="M9 18V5l12-3v13M9 8l12-3"/><ellipse cx="6" cy="18" rx="3" ry="2"/><ellipse cx="18" cy="15" rx="3" ry="2"/>', 'list-music': '<path d="M3 5h11M3 10h11M3 15h7m8 1V5l4-1"/><ellipse cx="15" cy="17" rx="3" ry="2"/>', 'contact': '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="12" cy="9" r="3"/><path d="M6 19a6 6 0 0 1 12 0"/>'}

_ICON_PATHS.update({
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1.9-1.1 1.8M12 17h.01"/>',
    'power': '<path d="M12 3v9M6 6a9 9 0 1 0 12 0"/>',
    'folder-open': '<path d="M3 19V5h6l2 3h10v3M3 19l4-8h15l-4 8z"/>',
    'file-up': '<path d="M5 2h9l5 5v15H5zM14 2v5h5M12 18v-8m-4 4 4-4 4 4"/>',
    'history': '<path d="M4 5v6h6M4.5 10a8 8 0 1 1 1 8M12 7v5l4 2"/>',
    'reset': '<path d="M4 5v6h6M4.5 10a8 8 0 1 1 1 8"/>',
    'save': '<path d="M4 3h13l3 3v15H4zM8 3v6h8V3M8 21v-8h8v8"/>',
    'check': '<path d="m5 12 4 4 10-10"/>',
    'delete': '<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
    'notebook': '<path d="M6 3h13v18H6zM3 7h5M3 12h5M3 17h5M11 8h5M11 12h5"/>',
    'backup': '<path d="M12 2 4 5v7c0 5 4 8 8 10 4-2 8-5 8-10V5zM8 12l3 3 5-6"/>',
    'refresh': '<path d="M20 4v6h-6M4 20v-6h6M4.5 9a8 8 0 0 1 15 1M19.5 15a8 8 0 0 1-15-1"/>',
})

def ui_icon(name):
    shape = _ICON_PATHS.get(name)
    if shape is None:
        raise ValueError(f"Unknown UI icon: {name}")
    return Markup('<svg class="ui-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + shape + '</svg>')
