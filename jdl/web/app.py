from .i18n import t
from pathlib import Path
from jdl.paths import resolve_paths, validate_library_paths
import secrets
import re
from flask import Flask, render_template, abort, request
from werkzeug.exceptions import SecurityError
from .routes import bp
from .progress import Progress
from .album_views import AlbumPreviews
from .i18n import init_i18n
from .navigation import init_navigation


from jdl.search.session_facts import session_date_place


def session_heading_name(source_name):
    # Use the registered display name; remove only the conventional descriptor.
    return re.sub(r"\s+Discography(?=\s+[0-9]{4}-[0-9]{4}$|$)", "", source_name) or source_name


from jdl.search.recording_facts import session_recording_rows, recording_display_row, recording_personnel_rows


def release_display_rows(statements):
    previous = None
    for row in statements:
        title = row.get("title_raw")
        block = row.get("metadata_block_id")
        line = row.get("line_number")
        if (title == "-" and previous and block and block == previous[0]
                and type(line) is int and type(previous[1]) is int
                and line == previous[1] + 1 and previous[2] not in (None, "", "-")):
            title = previous[2]
        yield row, title
        previous = (block, line, title)


from .personnel_display import session_groups, recording_groups
from .media_views import recording_buttons


def recording_personnel_display_groups(item):
    return recording_groups(item, recording_personnel_rows(item))


def create_app(db_path=None, *, paths=None, lifecycle=None):
    if paths is not None and db_path is not None:
        raise ValueError("Specify paths or db_path, not both")
    paths = resolve_paths(database_path=db_path) if paths is None else paths
    validate_library_paths(paths)
    app = Flask(__name__)
    app.config.update(DATABASE=paths.database_path, APP_PATHS=paths, TRUSTED_HOSTS=["127.0.0.1"], MAX_CONTENT_LENGTH=32 * 1024 * 1024)
    app.config.update(SECRET_KEY=secrets.token_hex(32), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", IMPORT_ROOT=paths.import_root)
    app.extensions["jdl_progress"] = Progress()
    app.extensions["jdl_imports"] = AlbumPreviews(2)
    app.register_blueprint(bp)
    init_i18n(app)
    init_navigation(app)
    app.jinja_env.globals['shutdown_available'] = lifecycle is not None
    if lifecycle is not None:
        from .management_views import csrf_token, require_csrf
        app.wsgi_app = lifecycle.wrap(app.wsgi_app)

        @app.route('/shutdown', methods=['GET', 'POST'])
        def shutdown_view():
            if request.remote_addr != '127.0.0.1':
                abort(400)
            if request.method != 'POST':
                return render_template('shutdown.html', state='confirm', csrf=csrf_token())
            require_csrf()
            if set(request.form) != {'csrf'} or len(request.form.getlist('csrf')) != 1:
                abort(400)
            # Prepare the response before committing the admission transition.
            accepted = render_template('shutdown.html', state='accepted')
            if not lifecycle.request_exit():
                return render_template('shutdown.html', state='busy', csrf=csrf_token()), 409
            return accepted

    app.jinja_env.globals["session_date_place"] = session_date_place
    app.jinja_env.globals["session_heading_name"] = session_heading_name
    app.jinja_env.globals["session_recording_rows"] = session_recording_rows
    app.jinja_env.globals["recording_display_row"] = recording_display_row
    app.jinja_env.globals["recording_personnel_rows"] = recording_personnel_rows
    app.jinja_env.globals["session_personnel_display_groups"] = session_groups
    app.jinja_env.globals["recording_personnel_display_groups"] = recording_personnel_display_groups
    app.jinja_env.globals["release_display_rows"] = release_display_rows
    app.jinja_env.globals["recording_buttons"] = recording_buttons

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(SecurityError)
    def security_error(exc):
        return (
            t('management.access_denied'),
            400,
            {"Content-Type": "text/plain; charset=utf-8"},
        )

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(405)
    @app.errorhandler(500)
    def error(exc):
        return render_template("error.html", code=exc.code), exc.code

    return app
