"""Review and add recording links left behind by another analysis in use."""
from flask import current_app, flash, redirect, render_template, request, url_for

from jdl.media_research import CarryOver, StaleRecordingError
from jdl.media_research.carry_over import GROUPS, CarryOverChangedError
from .i18n import t
from .management_views import csrf_token, message, require_csrf
from .media_views import ERRORS, _error, repo


def carry_over():
    if request.method == "POST":
        return _apply()
    try:
        plan = CarryOver(repo()).plan()
    except ERRORS as exc:
        return _error(exc)
    return render_template("media_carry_over.html", plan=plan, groups=GROUPS, csrf=csrf_token())


def _apply():
    require_csrf()
    values = request.form.getlist("link")
    if not values:
        flash(t("media.carry_none_chosen"))
        return redirect(url_for("web.carry_over"), 303)
    if not all(value.isdecimal() and len(value) < 19 for value in values):
        return message(t("media.carry_outdated"), 400)
    try:
        count = CarryOver(repo()).apply([int(value) for value in values], request.form.get("fingerprint", ""))
    except (CarryOverChangedError, StaleRecordingError):
        return message(t("media.carry_outdated"), 409)
    except ERRORS as exc:
        return _error(exc)
    flash(t("media.carry_done", count=count))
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
