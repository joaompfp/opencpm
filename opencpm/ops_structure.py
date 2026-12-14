"""
Structure operations: WBS elements and the activities under them, a calendar's exceptions and its week.

A calendar edit changes the working pattern the engine reads. The calendar's stored text (P6's
`clndr_data`) is emptied, and `translate.to_xer` generates it again from the pattern, saying so.
"""

from datetime import date as _date

from opencpm import model
from opencpm.opbase import OpError, _activity, _next_key


def _wbs(doc, uid):
    w = next((w for w in doc.wbs if w.id == uid), None)
    if w is None:
        raise OpError(f"no such WBS element: {uid}")
    return w


def _calendar(doc, uid):
    c = next((c for c in doc.calendars if c.id == uid), None)
    if c is None:
        raise OpError(f"no such calendar: {uid}")
    return c


def _clock(v, what):
    try:
        h, m = str(v).split(":")
        if not (len(h) == 2 and len(m) == 2 and h.isdigit() and m.isdigit() and 0 <= int(m) < 60
                and (int(h) < 24 or (int(h) == 24 and int(m) == 0))):    # 24:00 is the end of the day, 24:30 is not a time
            raise ValueError
    except ValueError:
        raise OpError(f"{what} must be a time as HH:MM") from None
    return str(v)


def _mins(t: str) -> int:
    return int(t[:2]) * 60 + int(t[3:])


def _periods(raw, what="the working periods"):
    """Checked periods, sorted. P6 writes a day that runs to midnight with a finish of 00:00 (a 24-hour day is
    00:00-00:00) and the engine reads it so; any other finish must come after its start."""
    if not isinstance(raw, list):
        raise OpError(f"{what} are a list of start and finish times")
    out = []
    for p in raw:
        if not isinstance(p, dict):
            raise OpError(f"{what} are a list of start and finish times")
        s, f = _clock(p.get("start"), "a start"), _clock(p.get("finish"), "a finish")
        end = 1440 if f == "00:00" else _mins(f)
        if end <= _mins(s):
            raise OpError(f"a period must finish after it starts ({s} to {f})")
        out.append(({"start": s, "finish": f}, _mins(s), end))
    out.sort(key=lambda x: x[1])
    for (a, _, ae), (b, bs, _) in zip(out, out[1:]):
        if bs < ae:
            raise OpError(f"periods overlap ({a['start']}-{a['finish']} and {b['start']}-{b['finish']})")
    return [x[0] for x in out]


def _add_wbs(doc, op, new_id):
    code, name = op.get("code"), op.get("name", "")
    if not code or not isinstance(code, str):
        raise OpError("a WBS element needs a code")
    parent = _wbs(doc, op["parent"]) if op.get("parent") else None
    if any(w.code == code and w.parent == (parent.id if parent else None) for w in doc.wbs):
        raise OpError(f"{code} already exists under this parent")
    uid = op.get("id") or new_id()
    if any(o.id == uid for o in doc.wbs):
        raise OpError(f"id already in use: {uid}")
    key = _next_key(doc.wbs)
    row = {"wbs_id": key, "proj_id": doc.project.fields["proj_id"], "wbs_short_name": code, "wbs_name": name,
           "parent_wbs_id": parent.source.key if parent else ""}
    doc.wbs.append(model.Wbs(uid, model.Source("native", "PROJWBS", key), row, code, name, parent.id if parent else None))
    return {**op, "id": uid}


def _move_activity(doc, op, new_id):
    a, w = _activity(doc, op.get("activity")), _wbs(doc, op.get("wbs"))
    was = a.fields.get("wbs_id")
    a.wbs, a.fields["wbs_id"] = w.id, w.source.key
    return {**op, "was": was}


def _touch(c):
    c.fields["clndr_data"] = ""     # to_xer writes it again from the pattern


def _add_exception(doc, op, new_id):
    c = _calendar(doc, op.get("calendar"))
    try:
        day = _date.fromisoformat(str(op.get("date")))
    except ValueError:
        raise OpError("an exception is on a date, as YYYY-MM-DD") from None
    periods = _periods(op.get("periods", []), "the exception's working periods")    # none: a holiday
    was = next((e for e in c.exceptions if e["date"] == day.isoformat()), None)
    c.exceptions[:] = [e for e in c.exceptions if e["date"] != day.isoformat()] + [{"date": day.isoformat(), "periods": periods}]
    c.exceptions.sort(key=lambda e: e["date"])
    _touch(c)
    return {**op, "periods": periods, "was": was}


def _remove_exception(doc, op, new_id):
    c = _calendar(doc, op.get("calendar"))
    was = next((e for e in c.exceptions if e["date"] == op.get("date")), None)
    if was is None:
        raise OpError(f"the calendar has no exception on {op.get('date')}")
    c.exceptions.remove(was)
    _touch(c)
    return {**op, "was": was}


def _set_weekday(doc, op, new_id):
    c = _calendar(doc, op.get("calendar"))
    day = str(op.get("weekday"))
    if day not in "1234567" or len(day) != 1:
        raise OpError("a weekday is 1 (Sunday) to 7 (Saturday), as P6 numbers it")
    periods = _periods(op.get("periods"))
    was = c.weekdays.get(day)
    c.weekdays[day] = periods
    _touch(c)
    return {**op, "weekday": day, "periods": periods, "was": was}


OPERATIONS = {"add_wbs": _add_wbs, "move_activity": _move_activity, "add_exception": _add_exception,
              "remove_exception": _remove_exception, "set_weekday": _set_weekday}
