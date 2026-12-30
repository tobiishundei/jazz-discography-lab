"""Review and add recording links left behind by another analysis in use."""
from flask import current_app, flash, redirect, render_template, request, url_for

from jdl.media_research import CarryOver, StaleRecordingError
from jdl.media_research.carry_over import GROUPS, CarryOverChangedError
from jdl.media_research.recording_notes import AlreadyNotedError, ChangedNoteError
from .i18n import t
from .management_views import csrf_token, message, require_csrf
from .media_views import ERRORS, _error, repo
from .note_carry import CHOOSABLE, GROUPS as NOTE_GROUPS, AlbumLibraryError, apply_notes, note_plan


def carry_over():
    if request.method == "POST":
        return _apply()
    try:
        plan, notes = CarryOver(repo()).plan(), note_plan()
    except (*ERRORS, AlbumLibraryError) as exc:
        return _error(exc)
    return render_template("media_carry_over.html", plan=plan, groups=GROUPS, notes=notes, note_groups=NOTE_GROUPS,
                           choosable_notes=CHOOSABLE, csrf=csrf_token())


def _apply():
    require_csrf()
    notes = request.form.get("kind") == "notes"
    values = request.form.getlist("member" if notes else "link")
    if not values:
        flash(t("media.carry_none_chosen"))
        return redirect(url_for("web.carry_over"), 303)
    if not all(value.isdecimal() and len(value) < 19 for value in values):
        return message(t("media.carry_outdated"), 400)
    try:
        apply = apply_notes if notes else CarryOver(repo()).apply
        count = apply({int(value) for value in values}, request.form.get("fingerprint", ""))
    except (CarryOverChangedError, StaleRecordingError, ChangedNoteError, AlreadyNotedError):
        return message(t("media.carry_outdated"), 409)
    except (*ERRORS, AlbumLibraryError) as exc:
        return _error(exc)
    flash(t("media.carry_notes_done" if notes else "media.carry_done", count=count))
    return redirect(url_for("web.carry_over"), 303)


def waiting_links(source_id=None):
    """How many links can be carried over; 0 when that cannot be read."""
    try:
        sources = CarryOver(repo()).plan()["sources"]
    except ERRORS:
        current_app.logger.warning("Could not compare recording links", exc_info=True)
        return 0
    return sum(source["counts"]["same"] + source["counts"]["changed"] for source in sources
               if source_id in (None, source["source_document_id"]))


def waiting_notes(source_id=None):
    """The same for statements on recording notes."""
    try:
        items = note_plan()["items"]
    except (*ERRORS, AlbumLibraryError):
        current_app.logger.warning("Could not compare recording notes", exc_info=True)
        return 0
    return sum(item["group"] in CHOOSABLE and source_id in (None, item["source_key"]) for item in items)
