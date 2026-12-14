"""
Progress and constraint operations: the data date, actual dates, percent complete, constraints.

P6's rules, each stated where it is applied. None goes beyond what the document stores: no
resource units (so no percent by units), no suspend and resume, no expected finish. An
operation that cannot be applied exactly is refused in words, never approximated.
"""

from datetime import datetime

from opencpm.opbase import OpError, _activity

STAMP = "%Y-%m-%d %H:%M"
CONSTRAINTS = ("CS_MSO", "CS_MSOA", "CS_MSOB", "CS_MEO", "CS_MEOA", "CS_MEOB", "CS_MANDSTART", "CS_MANDFIN", "CS_ALAP")
# Constraints that hold a start date: P6 ignores them on work that has already started.
START_CONSTRAINTS = ("CS_MSO", "CS_MSOA", "CS_MSOB", "CS_MANDSTART")


def _stamp(value, what: str) -> str:
    """'YYYY-MM-DD HH:MM', exactly: a date with no time of day would invent one."""
    try:
        return datetime.strptime(str(value).strip(), STAMP).strftime(STAMP)
    except (TypeError, ValueError):
        raise OpError(f"{what} must be a date and time, as YYYY-MM-DD HH:MM") from None


def _hours(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def _data_date(doc):
    return (doc.project.fields.get("last_recalc_date") or "").strip()


def _put(a, was: dict, field: str, value: str) -> None:
    was[field] = a.fields.get(field)
    a.fields[field] = value


def _set_data_date(doc, op, new_id):
    date = _stamp(op.get("date"), "the data date")
    f = doc.project.fields
    later = sum(1 for a in doc.activities for k in ("act_start_date", "act_end_date")
                if (a.fields.get(k) or "").strip() > date)
    # P6 does not accept an actual date after the data date; saying so beats a document that cannot be loaded back.
    if later:
        raise OpError(f"{later} actual date(s) lie after {date}: an actual date cannot be in the future")
    was = f.get("last_recalc_date")
    f["last_recalc_date"] = date
    return {**op, "was": was}


def _check_actual(doc, date: str):
    dd = _data_date(doc)
    if dd and date > dd:
        raise OpError(f"{date} is after the data date ({dd}); an actual date cannot lie in the future")


def _set_actual_start(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    date = _stamp(op.get("date"), "the date")
    _check_actual(doc, date)
    end = (a.fields.get("act_end_date") or "").strip()
    if a.fields.get("status_code") == "TK_Complete" and end and date > end:
        raise OpError(f"{a.code} started {date}, which is after its actual finish ({end})")
    was: dict = {}
    _put(a, was, "act_start_date", date)
    if a.fields.get("status_code") in (None, "", "TK_NotStart"):
        _put(a, was, "status_code", "TK_Active")
    return {**op, "was": was}


def _set_actual_finish(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    date = _stamp(op.get("date"), "the date")
    _check_actual(doc, date)
    start = (a.fields.get("act_start_date") or "").strip()
    if op.get("start") not in (None, ""):
        start = _stamp(op.get("start"), "the actual start")
        _check_actual(doc, start)
    if not start:
        raise OpError(f"{a.code} has no actual start, so it cannot be finished; give the 'start' as well")
    if date < start:
        raise OpError(f"{a.code} finishes {date}, which is before its actual start ({start})")
    was: dict = {}
    _put(a, was, "act_start_date", start)
    _put(a, was, "act_end_date", date)
    _put(a, was, "status_code", "TK_Complete")
    _put(a, was, "remain_drtn_hr_cnt", "0")
    if a.fields.get("complete_pct_type") != "CP_Drtn":     # by duration the percent follows the remaining, now none
        _put(a, was, "phys_complete_pct", "100")
    return {**op, "was": was}


def _set_percent_complete(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    try:
        pct = float(str(op.get("pct")))
    except (TypeError, ValueError):
        raise OpError("the percent complete must be a number") from None
    if not 0 < pct < 100:
        raise OpError("the percent complete must lie between 0 and 100, exclusive: "
                      "record the actual start for 0%, the actual finish for 100%")
    status = a.fields.get("status_code")
    if status != "TK_Active":
        raise OpError(f"{a.code} " + ("is complete" if status == "TK_Complete" else
                      "has no actual start, so no progress can be recorded on it; record the actual start first"))
    kind = a.fields.get("complete_pct_type") or "CP_Phys"
    if kind == "CP_Units":
        raise OpError(f"{a.code} measures percent complete by units, which depend on resources the document "
                      "does not model, so it would be a guess")
    was: dict = {}
    if kind == "CP_Drtn":
        try:
            original = float(a.fields.get("target_drtn_hr_cnt") or "")
        except ValueError:
            raise OpError(f"{a.code} has no original duration to take the percent of") from None
        _put(a, was, "remain_drtn_hr_cnt", _hours(original * (1 - pct / 100)))
    else:
        _put(a, was, "phys_complete_pct", _hours(pct))
    return {**op, "was": was}


def _set_constraint(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    ctype = str(op.get("type") or "").strip().upper()
    if ctype not in CONSTRAINTS:
        raise OpError(f"unknown constraint type {ctype!r}; use one of {', '.join(CONSTRAINTS)}")
    if a.fields.get("status_code") == "TK_Complete":
        raise OpError(f"{a.code} is complete; a constraint on finished work means nothing")
    raw = op.get("date")
    if ctype == "CS_ALAP":
        if raw not in (None, ""):
            raise OpError("As Late As Possible takes no date")
        date = ""
    else:
        if raw in (None, ""):
            raise OpError(f"{ctype} needs a date")
        date = _stamp(raw, "the constraint date")
    was: dict = {}
    _put(a, was, "cstr_type", ctype)
    _put(a, was, "cstr_date", date)
    # P6 ignores a start constraint on started work. The edit is allowed, as P6 allows it; the record says so.
    ignored = a.fields.get("status_code") == "TK_Active" and ctype in START_CONSTRAINTS
    return {**op, "type": ctype, "was": was, **({"ignored_by_p6": True} if ignored else {})}


OPERATIONS = {
    "set_data_date": _set_data_date, "set_actual_start": _set_actual_start, "set_actual_finish": _set_actual_finish,
    "set_percent_complete": _set_percent_complete, "set_constraint": _set_constraint,
}
