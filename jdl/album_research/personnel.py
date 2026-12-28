"""Personnel of album sessions: statements, references and per-track results."""
import re

from jdl.personnel.personnel_quality_analysis import build_personnel_results
from jdl.personnel.refine_personnel import refine_personnel
from jdl.extraction.extract_metadata import extract_metadata

_REFERENCE = re.compile(r"same (personnel|session)\.?", re.I)


def reference_kind(text):
    """same_personnel / same_session, other_reference, or None for a statement."""
    if not text or not re.match(r"same\s", text, re.I):
        return None
    match = _REFERENCE.fullmatch(text)
    return "same_" + match[1].casefold() if match else "other_reference"


def parse_statements(texts, roles):
    """Parse each distinct statement once with the existing personnel parser."""
    texts = list(dict.fromkeys(texts))
    sessions = [dict(source_id=str(n), section=None, title="", blocks=[
        dict(tag="p", classes=[], text=text, html="")]) for n, text in enumerate(texts)]
    segments, _ = build_personnel_results(sessions, extract_metadata(sessions), roles=roles)
    result = {text: [] for text in texts}
    for segment in refine_personnel(segments, roles):
        result[texts[int(segment["source_id"])]].append(segment)
    return result


def _reference(kind):
    return dict(kind=kind, status="unresolved", scope=None, target_anchor=None,
                target_session_number=None, target_text_raw=None, review_reasons=[])


def resolve_references(albums):
    """Resolve "same ..." backwards only, keeping why each result needs a check.

    A session without a usable statement is a boundary: an older statement is
    never searched for beyond it.
    """
    previous = None
    for album in albums:
        for index, session in enumerate(album["sessions"]):
            session["personnel_reference"] = None
            kind = reference_kind(session["personnel_raw"])
            if kind is None:
                continue
            reference = session["personnel_reference"] = _reference(kind)
            reasons = reference["review_reasons"]
            target = None
            if kind == "other_reference":
                reasons.append("reference_unsupported")
            elif index:
                reference["scope"] = "same_album"
                target = album["sessions"][index - 1], album
                if kind == "same_session" and target[0]["date_place_raw"] != session["date_place_raw"]:
                    reasons.append("reference_date_differs")
            elif previous is None or not previous["sessions"]:
                reasons.append("reference_without_target")
            elif previous["section_raw"] != album["section_raw"]:
                reasons.append("reference_crosses_section")
            else:
                reference["scope"] = "previous_album"
                reasons.append("reference_previous_album")
                target = _previous_album_target(kind, session, previous, reasons)
            if target is None:
                continue
            _follow(reference, *target)
        previous = album


def _previous_album_target(kind, session, previous, reasons):
    rows = previous["sessions"]
    if kind == "same_session":
        rows = [row for row in rows if row["date_place_raw"] == session["date_place_raw"]]
        if len(rows) != 1:
            reasons.append("reference_several_sessions" if rows else "reference_date_differs")
            return None
    elif len(rows) > 1:
        reasons.append("reference_several_sessions")
    return rows[-1], previous


def _follow(reference, target, album):
    earlier = target["personnel_reference"]
    if earlier is not None:
        for reason in earlier["review_reasons"]:
            if reason not in reference["review_reasons"]:
                reference["review_reasons"].append(reason)
        if earlier["target_text_raw"] is None:
            return
        reference.update({key: earlier[key] for key in
                          ("target_anchor", "target_session_number", "target_text_raw")})
    elif target["personnel_raw"] is None:
        reference["review_reasons"].append("reference_without_target")
        return
    else:
        reference.update(target_anchor=album["anchor"], target_session_number=target["session_number"],
                         target_text_raw=target["personnel_raw"])
    if "#" in reference["target_text_raw"] and "reference_numbered_conditions" not in reference["review_reasons"]:
        reference["review_reasons"].append("reference_numbered_conditions")
    reference["status"] = "review_required" if reference["review_reasons"] else "resolved"


def effective_text(session):
    """The statement that applies: the session's own, or the referenced one."""
    reference = session["personnel_reference"]
    return reference["target_text_raw"] if reference else session["personnel_raw"]


def people(segment):
    """Flatten one parsed segment. Returns (entries, reason when unresolved)."""
    if segment["status"] in ("deferred", "unparsed"):
        return [], "notation_unresolved"
    entries = []
    for node in segment.get("components") or [segment]:
        # Memberships and nested notations state more than a list of people.
        if "participants" in node or node.get("components"):
            return [], "notation_unresolved"
        base = dict(name=None, alternative_names=[], group_raw=None,
                    segment_raw=segment["text_raw"], certainty=node.get("certainty") or "stated",
                    roles=node.get("roles", []), numbers=node.get("numbers"),
                    number_spec_raw=node.get("number_spec_raw"), review_reasons=[])
        if segment.get("context_review_required") or node.get("context_review_required"):
            base["review_reasons"].append("context_review")
        kind = node.get("identity_type", "named")
        if node.get("alternative_names"):
            entries.append(dict(base, alternative_names=list(node["alternative_names"])))
        elif kind in ("group", "unknown_group"):
            entries.append(dict(base, group_raw=node.get("group_label_raw") or node.get("text_raw") or segment["text_raw"]))
        elif kind == "unknown":
            entries.append(base)
        elif node.get("names"):
            entries.extend(dict(base, name=name, review_reasons=list(base["review_reasons"]))
                           for name in node["names"])
        else:
            return [], "notation_unresolved"
    return entries, "notation_partial" if segment["status"] == "parsed_partial" else None


def _applies(numbers, track, table_numbers, inherited):
    """(participation, reason). Row positions never stand in for track numbers."""
    if inherited:
        return "unresolved", "numbers_inherited"
    if track["number"] is None or table_numbers.count(track["number"]) != 1:
        return "unresolved", "track_number_unusable"
    if track["number"] not in numbers:
        return None, None
    return "listed", None if set(numbers) <= set(table_numbers) else "number_not_in_table"


def _participant(entry, track, table_numbers, inherited):
    # A person-level number and role-level numbers are both explicit conditions.
    conditioned = entry["numbers"] is not None or any(r.get("numbers") is not None for r in entry["roles"])
    reasons, instruments, results = list(entry["review_reasons"]), [], []
    for role in entry["roles"] or [None]:
        numbers = role.get("numbers") if role else None
        spec = role.get("number_spec_raw") if role else None
        if numbers is None:
            numbers, spec = entry["numbers"], entry["number_spec_raw"]
        if numbers is not None:
            state, reason = _applies(numbers, track, table_numbers, inherited)
        elif conditioned:
            state, reason = "unresolved", "condition_scope"
        else:
            state, reason = "all", None
        if state is None:
            continue
        if reason and reason not in reasons:
            reasons.append(reason)
        results.append(state)
        if role:
            instruments.append(dict(raw=role.get("role_raw") or role["role"], normalized=role["role"],
                                    additional_information=list(role.get("additional_information", [])),
                                    condition_raw="#" + spec if spec else None, participation=state))
    if not results:
        return None
    participation = next(state for state in ("all", "listed", "unresolved") if state in results)
    return dict(name=entry["name"], alternative_names=entry["alternative_names"],
                group_raw=entry["group_raw"], segment_raw=entry["segment_raw"], instruments=instruments,
                participation=participation, certainty=entry["certainty"], inherited=inherited,
                review_reasons=reasons)


def assign_participants(session, statements):
    text = effective_text(session)
    inherited = session["personnel_reference"] is not None
    entries, unresolved = [], []
    for segment in statements.get(text, []):
        found, reason = people(segment)
        entries.extend(found)
        if reason:
            unresolved.append(dict(text_raw=segment["text_raw"], reason=reason, detail=segment.get("reason")))
    session["unresolved_personnel"] = unresolved
    numbers = [track["number"] for track in session["tracks"] if track["number"] is not None]
    for track in session["tracks"]:
        rows = [_participant(entry, track, numbers, inherited) for entry in entries]
        track["participants"] = [row for row in rows if row]
        track["participants_complete"] = text is not None and not unresolved
