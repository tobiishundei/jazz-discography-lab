"""Import saved pages of one artist or label: analyse, review, register.

Session sources and album sources stay in their own databases, so registration
is not one transaction. Each part records its own outcome, a part that
succeeded is kept, and only the rest is tried again. Nothing is written to
disk before registration; the reviewed result stays in memory.
"""
import json
from pathlib import Path
import secrets
import tempfile

from flask import abort, current_app, redirect, render_template, request, url_for

from common_json.generation import generate_document
from common_json.serialization import canonical
from common_json.source_config import SourceConfig
from common_json.validation import validate
from jdl.album_research import AlbumPageError, load_vocabulary
from jdl.album_research.analysis import (analyze_page, check_albums, dictionary_info, read_sessions,
                                         with_checks)
from jdl.album_research.library import AlbumLibraryError
from jdl.album_research.registered import session_sources
from jdl.album_research.saved_pages import (KINDS, SavedPageError, address, check_session_index,
                                            read_pages, subject_name, subject_type)
from jdl.paths import validate_local_path
from jdl.source_archive import archive_name, preserve_original
from jdl.storage import import_document, list_documents, list_snapshots, list_sources, StorageError, ManagementError
from jdl.storage.metadata import get_metadata
from .album_library_views import library, registered_check
from .i18n import CATALOGS, t
from .management_views import (RESULT_PAGES, _local_owner, _operation, _operation_message, _operation_result,
                               csrf_token, db, message, registered_config, safe_url, slug)

FINISHED = ("created", "added", "unchanged")
SESSION_ERRORS = {
    "rejected_invalid": "management.parsed_data_validation_failed",
    "rejected_unsupported": "management.unsupported_source_format",
    "rejected_conflict": "management.registration_failed_due_to_a_conflict_with_existing_information",
}
SESSION_STAGES = tuple(f"AP-{n:02d}" for n in range(2, 7))


def _entries():
    return current_app.extensions["jdl_imports"]


def error_text(code, filename=""):
    key = next(k for k in ("import.error." + code, "album.error." + code, "management." + code,
                           "album.error.failed") if k in CATALOGS["ja"])
    return t("import.error_file", filename=filename, message=t(key)) if filename else t(key)


def _album_sources():
    return library().sources()


def _form(status=200, *, error=None, filename="", target=None, album_target=None):
    """The one import form, optionally for adding to a registered source."""
    names = {}
    if target:
        names["session"] = next((r["name"] for r in session_sources(db()).values()
                                 if r["source_document_id"] == target), None)
    if album_target:
        try:
            names["album"] = next((s["name"] for s in _album_sources() if str(s["album_source_id"]) == album_target), None)
        except AlbumLibraryError as exc:
            current_app.logger.warning("Album library unavailable", exc_info=exc)
            error, names["album"] = error or "failed_library", ""
    if None in names.values():
        if not error:
            abort(404)
        # The message explains it; the form starts again without the unknown source.
        target, album_target, names = None, None, {}
    return render_template("source_import.html", csrf=csrf_token(), kinds=KINDS, names=names, target=target,
                           album_target=album_target, error=error and error_text(error, filename),
                           first=not list_sources(db()), html_root=current_app.config["APP_PATHS"].html_root), status


def import_view():
    return _form(target=request.args.get("source"), album_target=request.args.get("album"))


def _uploads():
    files = [f for f in request.files.getlist("pages") if f.filename]
    if set(request.files) - {"pages"} or not files:
        raise SavedPageError("pages_required")
    if len(files) > len(KINDS):
        raise SavedPageError("too_many")
    for file in files:
        name = file.filename
        if (len(name) > 255 or any(c in "/\\" or ord(c) < 32 for c in name)
                or Path(name).suffix.lower() not in (".html", ".htm")):
            raise SavedPageError("file_invalid", name)
    return [(file.filename, file.read()) for file in files]


def _session_candidates(pages):
    """Registered session sources of this page, or else one with the same name."""
    page = pages.get("discography")
    first = next(iter(pages.values()))
    place = first["owner"] + "/" + (page["section"] if page else "discography")
    originals = {row["source_document_id"]: row for row in list_sources(db())}
    rows = [dict(row, id=key, same_page=place in (address(row["url"]), address(originals[key]["source_url"]))
                 or page is not None and row["content_sha256"] == page["sha256"])
            for key, row in session_sources(db()).items()]
    found = [row for row in rows if row["same_page"]]
    if not found and page:
        found = [row for row in rows if originals[row["id"]]["source_document_key"] == slug(page["title"])]
    return rows, found


def _album_candidates(page):
    rows = [dict(s, id=str(s["album_source_id"]), same_page=address(s["source_url"]) == address(page["url"])
                 or any(a["content_sha256"] == page["sha256"] for a in s["analyses"])) for s in _album_sources()]
    found = [row for row in rows if row["same_page"]]
    return rows, found or [row for row in rows if row["name"] == page["title"]]


def _choose(rows, found, wanted):
    """(source, None), or (None, candidates) when the person has to choose one."""
    if wanted:
        source = next((row for row in rows if row["id"] == wanted), None)
        if source is None:
            raise SavedPageError("target_missing")
        return source, None
    return (None, found) if len(found) > 1 else (found[0] if found else None, None)


def _targets(pages, target, album_target):
    source, session_choices = _choose(*_session_candidates(pages), target)
    album, album_choices = (_choose(*_album_candidates(pages["catalog"]), album_target)
                            if "catalog" in pages else (None, None))
    return source, album, {name: rows for name, rows in (("target", session_choices),
                                                       ("album_target", album_choices)) if rows}


def _analyze_sessions(page, owner_name, source, notify):
    if source:
        # The same saved page keeps the file name it was first registered with.
        known = {row["content_sha256"]: row["source_filename"] for row in list_snapshots(db(), source["id"])}
        config = registered_config(source["id"], known.get(page["sha256"], page["filename"]))
    else:
        key, subject = slug(page["title"]), slug(owner_name)
        if not key or not subject or not safe_url(page["url"]) or max(len(page["title"]), len(owner_name)) > 300:
            raise SavedPageError("names_unusable", page["filename"])
        config = SourceConfig(key, key, page["title"], subject, owner_name, subject_type(page["url"]),
                              Path(page["filename"]), page["url"])
    document = generate_document(page["raw"], config, paths=current_app.config["APP_PATHS"], progress=notify)
    notify("AP-06")
    validate(document)
    if not document["sessions"] or not document["recordings"]:
        raise SavedPageError("sessions_structure", page["filename"])
    return dict(name=source["name"] if source else page["title"], known=bool(source), state="pending", error=None,
                source_id=source and source["id"], document_id=None, other_address=bool(source) and not source["same_page"],
                payload=canonical(document).encode("utf-8"), counts=document["quality"]["collection_counts"],
                keys=(config.document_key, config.subject_key), index=None)


def _analyze_albums(pages, roles, known):
    page, index = pages["catalog"], pages.get("album_index")
    result = analyze_page(page["raw"], index=index and index["raw"], roles=roles)
    if not known and (not safe_url(page["url"]) or not page["title"] or len(page["title"]) > 300):
        raise SavedPageError("names_unusable", page["filename"])
    if known and known["active"]["subject_type"]:
        result["subject_type"] = known["active"]["subject_type"]
    return dict(name=known["name"] if known else page["title"], known=bool(known), state="pending", error=None,
                source_id=known and known["album_source_id"], analysis_id=None,
                other_address=bool(known) and not known["same_page"], page=result, result=result,
                dictionaries=dictionary_info(current_app.config["APP_PATHS"]))


def _analyze(pages, target, album_target, notify):
    owner_name, page = subject_name(pages), pages.get("discography")
    base = dict(token=secrets.token_hex(16), pages=pages, subject=owner_name, error=None,
                subject_type=subject_type((page or pages["catalog"])["url"]))
    source, album, choices = _targets(pages, target, album_target)
    if choices:
        return base | dict(choices=choices, chosen=dict(target=target, album_target=album_target))
    roles = load_vocabulary(current_app.config["APP_PATHS"])
    if page:
        sessions = _analyze_sessions(page, owner_name, source, notify)
    else:
        sessions = None
        for stage in SESSION_STAGES:
            notify(stage, skip=True)
    notify("AP-07", skip="catalog" not in pages)
    albums = _analyze_albums(pages, roles, album) if "catalog" in pages else None
    if sessions and "session_index" in pages:
        sessions["index"] = check_session_index(page["raw"], pages["session_index"]["raw"])
        if albums:
            albums["page"]["session_index"] = sessions["index"]
    check = None
    if albums and (source or page):
        # Registered recordings are what albums link to, so the analysis in use comes first.
        if source:
            found = registered_check(source["id"], albums["page"]["albums"], roles)
            title, results = found["source_name"], found["results"]
        else:
            title, tables = read_sessions(page["raw"])
            results = check_albums(albums["page"]["albums"], tables, roles=roles)
        albums["result"] = with_checks(albums["page"], results, title)
        check = dict(name=title, summary=albums["result"]["summary"],
                     other_page=bool(source and page and source["content_sha256"] != page["sha256"]))
    return base | dict(choices=None, sessions=sessions, albums=albums, check=check,
                       check_source=source and source["id"], archive=None)


def _refuse(code, status=400, filename=""):
    return _operation_result("source_import.html", status, error=code, filename=filename,
                             target=request.form.get("target") or None,
                             album_target=request.form.get("album_target") or None)


@_operation("analysis")
def analyze_view(notify):
    notify("AP-01")
    owner = _local_owner()
    target, album_target = (request.form.get(name) or None for name in ("target", "album_target"))
    try:
        if "token" in request.form:  # A source was chosen for the pages kept from the last step.
            entry = _entries().get(owner)
            if entry is None or entry["token"] != request.form["token"] or not entry["choices"]:
                return _operation_message("management.progress_preview_unavailable", 409)
            pages, chosen = entry["pages"], entry["chosen"]
            target, album_target = target or chosen["target"], album_target or chosen["album_target"]
        else:
            files = _uploads()
            _entries().discard(owner)  # An earlier review can no longer be registered.
            pages = read_pages(files)
            if target and "discography" not in pages or album_target and "catalog" not in pages:
                raise SavedPageError("target_page")
        entry = _analyze(pages, target, album_target, notify)
    except AlbumPageError as exc:
        current_app.logger.warning("Import refused: %s", exc)
        return _refuse(exc.code, filename=getattr(exc, "filename", ""))
    except AlbumLibraryError as exc:
        current_app.logger.warning("Album library unavailable", exc_info=exc)
        return _refuse("failed_library", 409)
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        current_app.logger.exception("Import analysis failed")
        return _refuse("failed")
    _entries().put(owner, entry)
    return _operation_result("import_review.html", token=entry["token"])


def _parts(entry):
    return [entry[name] for name in ("sessions", "albums") if entry[name]]


def _session_status(part):
    """(in search, analysis in use) as they are now; None when they cannot be read."""
    try:
        active = {row["common_json_document_id"]: bool(row["active"]) for row in list_documents(db(), part["source_id"])}
        return bool(get_metadata(db(), part["source_id"])["is_enabled"]), active.get(part["document_id"])
    except (ManagementError, StorageError, OSError):
        # Registration has already finished; only its present state is unknown.
        current_app.logger.warning("Could not read registered source status", exc_info=True)
        return None, None


def _album_status(part):
    try:
        source = next((s for s in _album_sources() if s["album_source_id"] == part["source_id"]), None)
    except AlbumLibraryError:
        current_app.logger.warning("Could not read registered album status", exc_info=True)
        source = None
    if source is None:
        return None, None, None
    return bool(source["is_enabled"]), source["active_analysis_id"] == part["analysis_id"], source["revision"]


def _review(entry, status=200):
    if entry["choices"]:
        return render_template("import_review.html", entry=entry, kinds=KINDS, csrf=csrf_token()), status
    states = [part["state"] for part in _parts(entry)]
    sessions, albums = entry["sessions"], entry["albums"]
    return render_template(
        "import_review.html", entry=entry, kinds=KINDS, csrf=csrf_token(), error=entry["error"] and error_text(entry["error"]),
        session_status=_session_status(sessions) if sessions and sessions["state"] in FINISHED else None,
        album_status=_album_status(albums) if albums and albums["state"] in FINISHED else None,
        archive_root=current_app.config["APP_PATHS"].html_root / "archive",
        started=any(s != "pending" for s in states), finished=all(s in FINISHED for s in states)), status


def review_view():
    entry = _entries().get(csrf_token())
    if entry is None:
        return _form(404, error="expired")
    return _review(entry)


def _review_result(status, token):
    """After an operation: the review page, unless a later analysis replaced it."""
    entry = _entries().get(csrf_token())
    if entry is None or entry["token"] != token:
        return message(t("management.progress_preview_unavailable"), 409)
    if status < 400:
        return redirect(url_for("web.import_review"), 303)
    return _review(entry, status)


RESULT_PAGES["import_review.html"] = _review_result
RESULT_PAGES["source_import.html"] = _form


def _name(field, current):
    value = request.form.get(field, current).strip()
    if not value or len(value) > 300 or any(ord(c) < 32 for c in value):
        raise SavedPageError("names_invalid")
    return value


def _read_names(entry):
    """Names the person may change for new sources; a registered source keeps its own."""
    kind = request.form.get("subject_type", entry["subject_type"])
    if kind not in ("artist", "label"):
        raise SavedPageError("names_invalid")
    names = dict(subject=_name("subject", entry["subject"]), subject_type=kind)
    for part, field in ((entry["sessions"], "session_name"), (entry["albums"], "album_name")):
        if part and not part["known"] and part["state"] not in FINISHED:
            names[field] = _name(field, part["name"])
    entry.update(subject=names["subject"], subject_type=kind)
    for part, field in ((entry["sessions"], "session_name"), (entry["albums"], "album_name")):
        if field in names:
            part["name"] = names[field]


def _named_payload(entry):
    """The reviewed document with the names shown on the page. Its keys never change."""
    part = entry["sessions"]
    document = json.loads(part["payload"])
    source, (subject,) = document["sources"][0], document["subjects"]
    if (source["name"], subject["name_raw"], subject["subject_type"]) == (
            part["name"], entry["subject"], entry["subject_type"]):
        return part["payload"]
    source["name"] = part["name"]
    subject.update(name_raw=entry["subject"], subject_type=entry["subject_type"])
    validate(document)
    return canonical(document).encode("utf-8")


def _register_sessions(entry, notify):
    part, root = entry["sessions"], current_app.config["IMPORT_ROOT"]
    notify("RP-03")
    try:
        payload = part["payload"] if part["known"] else _named_payload(entry)
        validate_local_path(root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="register-", dir=root, ignore_cleanup_errors=True) as folder:
            path = Path(folder) / "common.json"
            path.write_bytes(payload)
            result = import_document(db(), path, progress=notify)
    except (OSError, ValueError):
        current_app.logger.warning("Could not stage the session registration", exc_info=True)
        part.update(state="failed", error="management.database_registration_failed")
        return
    if result.status != "skipped_duplicate" and not result.status.startswith("imported_"):
        current_app.logger.warning("Session registration refused: %s %s", result.status, result.error)
        part.update(state="failed", error=SESSION_ERRORS.get(result.status, "management.database_registration_failed"))
        return
    part.update(state={"skipped_duplicate": "unchanged", "imported_new_source": "created"}.get(result.status, "added"),
                error=None, source_id=result.source_document_id, document_id=result.common_json_document_id)


def _register_albums(entry):
    part, page = entry["albums"], entry["pages"]["catalog"]
    source = entry["sessions"]["source_id"] if entry["sessions"] else entry["check_source"]
    if part["source_id"]:
        target = dict(source_id=part["source_id"])
    else:
        target = dict(name=part["name"], artist=entry["subject"], url=page["url"])
        part["page"]["subject_type"] = entry["subject_type"]
    try:
        check = registered_check(source, part["page"]["albums"]) if source else None
        result = library().register(part["page"], raw=page["raw"], filename=page["filename"],
                                    dictionaries=part["dictionaries"], check=check, **target)
    except (AlbumPageError, AlbumLibraryError) as exc:
        current_app.logger.warning("Album registration refused", exc_info=exc)
        prefix = "album.library_error." if isinstance(exc, AlbumLibraryError) else "album.error."
        part.update(state="failed", error=prefix + exc.code)
        return
    part.update(state=result["status"], source_id=result["source_id"], analysis_id=result["analysis_id"], error=None)


def _preserve(entry):
    """Copies of the chosen pages, made before anything is registered."""
    root = current_app.config["APP_PATHS"].html_root
    return [dict(kind=kind, name=archive_name(page["sha256"], len(page["raw"])),
                 result=preserve_original(root, page["raw"], page["sha256"], len(page["raw"])))
            for kind, page in entry["pages"].items()]


@_operation("registration")
def register_view(notify):
    notify("RP-01")
    entry = _entries().get(_local_owner())
    if entry is None or entry["token"] != request.form.get("token") or entry["choices"] or all(
            part["state"] in FINISHED for part in _parts(entry)):
        return _operation_message("management.progress_preview_unavailable", 409)
    choice = request.form.getlist("preserve_original")
    if choice not in ([], ["1"]):
        return _operation_message("management.progress_invalid", 400)
    entry["error"] = None
    try:
        _read_names(entry)
    except SavedPageError as exc:
        entry["error"] = exc.code
        return _operation_result("import_review.html", 400, token=entry["token"])
    wanted = bool(choice) and not entry["archive"]
    notify("RP-02", skip=not wanted)
    if wanted:
        try:
            entry["archive"] = _preserve(entry)
        except (OSError, ValueError):
            current_app.logger.warning("Original preservation failed", exc_info=True)
            entry["error"] = "archive_failed"
            return _operation_result("import_review.html", 409, token=entry["token"])
    sessions, albums = entry["sessions"], entry["albums"]
    if sessions and sessions["state"] not in FINISHED:
        _register_sessions(entry, notify)
    else:
        notify("RP-03", skip=True)
    if not sessions or sessions["state"] in FINISHED:
        # Albums link to the registered recordings, so they wait for the sessions.
        notify("RP-04", skip=True)
        waiting = albums and albums["state"] not in FINISHED
        notify("RP-05", skip=not waiting)
        if waiting:
            _register_albums(entry)
    done = all(part["state"] in FINISHED for part in _parts(entry))
    return _operation_result("import_review.html", 200 if done else 409, token=entry["token"])
