"""
MSPDI, the XML Microsoft Project saves, read into the native document.

    doc, loss = translate_mspdi_in.from_mspdi(xml_text)

What it reads is what the document can hold: calendars (with the base calendar a derived one rests on, and
dated exceptions), the outline as WBS elements, tasks with their durations, remaining work, actual dates and
constraints, and the links. What it does not carry is said in the `Loss`, and what it cannot read it refuses by
name instead of approximating: a project scheduled from its finish, a duration or lag in elapsed or percent
units, a link to a summary task, a working day with no working times, calendars that inherit from each other in
a loop.

The dates Microsoft Project calculated (Start, Finish, slack, critical) are not read: the document schedules the
logic itself. And it does so under the rules the library models for Primavera P6, not Microsoft Project's own, so a
date calculated from this document can differ from the one in the file; the Loss says so every time.
"""

import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Optional

from opencpm import model, translate
from opencpm.opbase import OpError

# ConstraintType (MPXJ): Must Start/Finish On are the mandatory constraints, because Project holds the date against
# later logic; Start/Finish No Earlier/Later Than are P6's on-or-after / on-or-before.
CONSTRAINT = {"1": "CS_ALAP", "2": "CS_MANDSTART", "3": "CS_MANDFIN", "4": "CS_MSOA", "5": "CS_MSOB",
              "6": "CS_MEOA", "7": "CS_MEOB"}
LINK_TYPE = {"0": "PR_FF", "1": "PR_FS", "2": "PR_SF", "3": "PR_SS"}
# LagFormat values that are not working time on the successor's calendar: elapsed units and percent of duration.
_ELAPSED_OR_PERCENT = {"4", "6", "8", "10", "12", "19", "20", "36", "38", "40", "42", "44", "51", "52"}
_DURATION = re.compile(r"^PT(\d+)H(\d+)M(\d+(?:\.\d+)?)S$")
MAX_EXCEPTION_DAYS = 400


def _t(el, tag):
    """The text of a direct child, whatever the namespace, or None."""
    for c in el:
        if c.tag.rsplit("}", 1)[-1] == tag:
            return (c.text or "").strip()
    return None


def _kids(el, tag):
    return [c for c in el if c.tag.rsplit("}", 1)[-1] == tag]


def _first(el, tag):
    k = _kids(el, tag)
    return k[0] if k else None


def _flag(el, tag: str) -> bool:
    """An xsd:boolean child: 1 or true, 0 or false (absent is false). Anything else is refused, not read as false."""
    v = _t(el, tag)
    if v is None or v == "":
        return False
    if v in ("1", "true"):
        return True
    if v in ("0", "false"):
        return False
    raise OpError(f"{tag}: {v!r} is not a boolean")


def _num(text: Optional[str], what: str, default: float = 0.0) -> float:
    """A finite number of reasonable size, or a refusal naming where it was."""
    if text is None or text == "":
        return default
    try:
        v = float(text)
    except ValueError:
        raise OpError(f"{what}: {text!r} is not a number") from None
    if not -1e9 < v < 1e9:
        raise OpError(f"{what}: {text!r} is out of range")
    return v


def _hours(text: Optional[str], what: str) -> Optional[float]:
    if text is None or text == "":
        return None
    m = _DURATION.match(text)
    if not m:
        raise OpError(f"{what}: {text!r} is not a working-time duration (PTnHnMnS); elapsed and other units are not read")
    v = int(m.group(1)) + int(m.group(2)) / 60 + float(m.group(3)) / 3600
    if v > 1e6:
        raise OpError(f"{what}: {text!r} is out of range")
    return v


def _stamp(text: Optional[str], what: str) -> Optional[str]:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        raise OpError(f"{what}: {text!r} is not a date and time") from None


def _clock(text: str, what: str) -> str:
    try:
        h, m = int(text[0:2]), int(text[3:5])
    except ValueError:
        raise OpError(f"{what}: {text!r} is not a time of day") from None
    if (h, m) == (24, 0):
        return "00:00"
    if not (0 <= h < 24 and 0 <= m < 60):
        raise OpError(f"{what}: {text!r} is not a time of day")
    return f"{h:02d}:{m:02d}"


def _periods(wd, what: str) -> list:
    out = []
    wt = _first(wd, "WorkingTimes")
    for t in (_kids(wt, "WorkingTime") if wt is not None else []):
        a, b = _t(t, "FromTime"), _t(t, "ToTime")
        if not a or not b:
            raise OpError(f"{what}: a working time needs both a start and a finish")
        out.append({"start": _clock(a, what), "finish": _clock(b, what)})
    return out


def _calendars(root, loss) -> tuple:
    """([{uid, name, weekdays, exceptions, base}], default uid)."""
    raw = {}
    cals = _first(root, "Calendars")
    for c in (_kids(cals, "Calendar") if cals is not None else []):
        uid = _t(c, "UID")
        if uid is None:
            raise OpError("a calendar has no UID")
        name = _t(c, "Name") or f"Calendar {uid}"
        days, exceptions = {}, []
        wds = _first(c, "WeekDays")
        what = f"calendar {name!r}"

        def dated(wd, d0, d1):
            if d1 < d0 or (d1 - d0).days >= MAX_EXCEPTION_DAYS:
                raise OpError(f"{what}: an exception from {d0} to {d1} is out of order or longer than {MAX_EXCEPTION_DAYS} days")
            periods = _periods(wd, what) if _flag(wd, "DayWorking") else []
            if _flag(wd, "DayWorking") and not periods:
                raise OpError(f"{what}: a working exception on {d0} gives no working times")
            return [{"date": (d0 + timedelta(days=i)).isoformat(), "periods": periods} for i in range((d1 - d0).days + 1)]

        def span(tp):
            try:
                return (date.fromisoformat((_t(tp, "FromDate") or "")[:10]), date.fromisoformat((_t(tp, "ToDate") or "")[:10]))
            except ValueError:
                raise OpError(f"{what}: an exception has no readable dates") from None

        # Project 2007 and later write the Exceptions list (and the legacy DayType 0 entries beside it for the same days);
        # when the list holds anything it is the one read, as MPXJ and XERlock's reader do.
        listed = _first(c, "Exceptions")
        listed = _kids(listed, "Exception") if listed is not None else []
        for wd in (_kids(wds, "WeekDay") if wds is not None else []):
            kind = _t(wd, "DayType")
            if kind in {"1", "2", "3", "4", "5", "6", "7"}:
                periods = _periods(wd, what) if _flag(wd, "DayWorking") else []
                if _flag(wd, "DayWorking") and not periods:
                    raise OpError(f"{what}: day {kind} is working but gives no working times")
                days[kind] = periods
            elif kind == "0" and not listed:
                tp = _first(wd, "TimePeriod")
                if tp is not None:
                    exceptions.extend(dated(wd, *span(tp)))
        for ex in listed:
            tp = _first(ex, "TimePeriod")
            if tp is None:
                continue
            if _t(ex, "Type") not in (None, "", "1") or _t(ex, "Period") not in (None, "", "1") or (_t(ex, "EnteredByOccurrences") in ("1", "true") and _t(ex, "Occurrences") not in (None, "", "1")):
                raise OpError(f"{what}: a recurring exception (Type {_t(ex, 'Type')}) is not read; give each day as a dated exception")
            exceptions.extend(dated(ex, *span(tp)))
        base = _t(c, "BaseCalendarUID")
        raw[uid] = {"uid": uid, "name": name, "days": days, "exceptions": exceptions,
                    "base": None if base in (None, "", "-1") else base,
                    "derived": _t(c, "IsBaseCalendar") in ("0", "false")}
        if _first(c, "WorkWeeks") is not None:
            loss.notes.append(f"calendar {name!r} has work weeks (a pattern that applies from a date); they are not read")

    resolved: dict = {}

    def resolve(uid, trail=()):
        if uid in resolved:
            return resolved[uid]
        if uid in trail:
            raise OpError("calendars inherit from each other in a loop: " + " -> ".join((*trail, uid)))
        c = raw.get(uid)
        if c is None:
            raise OpError(f"a calendar rests on base calendar {uid}, which the file does not hold")
        days, exceptions = {}, []
        if c["base"] is not None:
            b = resolve(c["base"], (*trail, uid))
            days, exceptions = dict(b["weekdays"]), list(b["exceptions"])
        days.update(c["days"])
        own = {e["date"] for e in c["exceptions"]}
        exceptions = [e for e in exceptions if e["date"] not in own] + c["exceptions"]
        resolved[uid] = {"uid": uid, "name": c["name"],
                         "weekdays": {str(d): days.get(str(d), []) for d in range(1, 8)},
                         "exceptions": sorted(exceptions, key=lambda e: e["date"])}
        return resolved[uid]

    out = [resolve(u) for u in raw]
    return out, _t(root, "CalendarUID")


def from_mspdi(text: str, data_date: Optional[str] = None, new_id=None) -> tuple:
    """(Document, Loss). The data date is the file's StatusDate; a file without one needs `data_date`
    (YYYY-MM-DD HH:MM), because a schedule has no meaning without the date it is measured from."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise OpError(f"not XML: {e}") from None
    if root.tag.rsplit("}", 1)[-1] != "Project":
        raise OpError("not an MSPDI file: the root element is not Project")
    if (_t(root, "ScheduleFromStart") or "1") in ("0", "false"):
        raise OpError("this project is scheduled from its finish date, which the engine does not model")
    loss = translate.Loss()
    status = _stamp(_t(root, "StatusDate"), "StatusDate") or data_date
    if not status:
        raise OpError("the file has no status date and none was given: a schedule needs the data date it is measured from")
    try:
        status = datetime.strptime(status, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        raise OpError("the data date must be given as YYYY-MM-DD HH:MM") from None

    cals, default_uid = _calendars(root, loss)
    if not cals:
        raise OpError("the file holds no calendar, so no work can be placed in time")
    uids = [c["uid"] for c in cals]
    default_uid = default_uid if default_uid in uids else uids[0]
    tables_cal = [{"clndr_id": c["uid"], "clndr_name": c["name"], "default_flag": "Y" if c["uid"] == default_uid else "N",
                   "clndr_data": translate.calendar_blob(c["weekdays"], c["exceptions"])} for c in cals]

    name = _t(root, "Name") or _t(root, "Title") or "MS Project import"
    tasks_el = _first(root, "Tasks")
    every = [t for t in (_kids(tasks_el, "Task") if tasks_el is not None else []) if _t(t, "UID") != "0" and _t(t, "OutlineLevel") != "0"]
    # An inactive task (Active 0) does not schedule in Microsoft Project and its links do not drive anything: it is left out, and said.
    inactive = {_t(t, "UID") for t in every if _t(t, "Active") in ("0", "false")}
    if any(_flag(t, "Summary") for t in every if _t(t, "UID") in inactive):
        raise OpError("an inactive summary task is not read: its branch would have to be left out too")
    raw = [t for t in every if _t(t, "UID") not in inactive]
    if not raw:
        raise OpError("the file holds no tasks")

    # The outline: a summary task is a WBS element, a task under it is an activity of that element.
    wbs_rows, task_rows, stack = [], [], []          # stack: (outline level, wbs id)
    seen = set()
    root_id = "root"
    top = [t for t in raw if _t(t, "OutlineLevel") == "1"]
    one_summary_root = len(top) == 1 and _flag(top[0], "Summary")
    if not one_summary_root:
        wbs_rows.append({"wbs_id": root_id, "proj_id": "1", "wbs_short_name": name, "wbs_name": name, "parent_wbs_id": ""})
        loss.notes.append("the outline has no single top summary, so one WBS element named for the project holds it")
    for t in raw:
        uid = _t(t, "UID")
        if uid is None or uid in seen:
            raise OpError(f"task UID {uid!r} is missing or repeated")
        seen.add(uid)
        try:
            level = int(_t(t, "OutlineLevel") or 1)
        except ValueError:
            raise OpError(f"task {uid}: the outline level is not a number") from None
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = stack[-1][1] if stack else ("" if one_summary_root else root_id)
        label = _t(t, "Name") or f"Task {uid}"
        if _flag(t, "Summary"):
            code = _t(t, "WBS") or _t(t, "OutlineNumber") or uid
            wbs_rows.append({"wbs_id": uid, "proj_id": "1", "wbs_short_name": code, "wbs_name": label, "parent_wbs_id": parent})
            stack.append((level, uid))
            continue
        task_rows.append(_task(t, uid, label, parent or root_id, default_uid, {c["uid"] for c in cals}))
    if not task_rows:
        raise OpError("the file holds summary tasks only")

    ids = {r["task_id"] for r in task_rows}
    summary_uids = {r["wbs_id"] for r in wbs_rows}
    pred_rows, n = [], 0
    for t in raw:
        if _flag(t, "Summary"):
            if _kids(t, "PredecessorLink"):
                raise OpError(f"summary task {_t(t, 'UID')} has predecessor links: a summary is a WBS element here, which holds no logic")
            continue
        for link in _kids(t, "PredecessorLink"):
            p = _t(link, "PredecessorUID")
            if p in inactive:
                continue
            if p in summary_uids:
                raise OpError(f"task {_t(t, 'UID')} is linked to a summary task ({p}), which the document does not hold as an activity")
            if p not in ids:
                raise OpError(f"task {_t(t, 'UID')} has a predecessor {p} that is not a task in the file")
            fmt = _t(link, "LagFormat")
            if fmt in _ELAPSED_OR_PERCENT:
                raise OpError(f"task {_t(t, 'UID')}: the lag from {p} is in elapsed or percent units, which are not read")
            lag = _num(_t(link, "LinkLag"), f"task {_t(t, 'UID')}, the lag from {p}") / 600.0      # tenths of a minute
            kind = LINK_TYPE.get(_t(link, "Type") or "1")
            if kind is None:
                raise OpError(f"task {_t(t, 'UID')}: link type {_t(link, 'Type')!r} is unknown")
            n += 1
            pred_rows.append({"task_pred_id": str(n), "task_id": _t(t, "UID"), "pred_task_id": p, "proj_id": "1",
                              "pred_proj_id": "1", "pred_type": kind, "lag_hr_cnt": f"{lag:g}"})

    derived_any = any([r.pop("_derived_remaining") for r in task_rows])      # every row is stripped; any() on a generator stops at the first
    project = {"proj_id": "1", "proj_short_name": name, "last_recalc_date": status}
    start = _stamp(_t(root, "StartDate"), "StartDate")
    if start:
        project["plan_start_date"] = start
    tables = {"PROJECT": [project], "CALENDAR": tables_cal, "PROJWBS": wbs_rows, "TASK": task_rows, "TASKPRED": pred_rows,
              "SCHEDOPTIONS": []}
    doc = model.from_tables(tables, "1", fmt="mspdi", **({} if new_id is None else {"new_id": new_id}))
    loss.notes.append("the document schedules this logic under the rules the library models for Primavera P6, not Microsoft Project's own, "
                      "so a date calculated from it can differ from the one Project calculated")
    loss.notes.append("the file carries none of the scheduling options a P6 project has, so the document has none and the engine names "
                      "what it assumes (Retained Logic, finish float, the predecessor's calendar for lags); set them with set_setting")
    loss.notes.append("Project's own calculated dates, slack and critical flags are not read; resources, costs, assignments, baselines, "
                      "custom fields and task notes are not carried")
    if inactive:
        loss.notes.append(f"{len(inactive)} inactive task(s) are not read: Microsoft Project does not schedule them, so neither does the document")
    if any(r["task_type"] == "TT_Mile" for r in task_rows):
        loss.notes.append("MSPDI does not tell a start milestone from a finish milestone: every milestone is read as a start milestone")
    if derived_any:
        loss.notes.append("a task with no remaining duration has it derived from its percent complete")
    return doc, loss


def _task(t, uid, label, wbs, default_cal, cal_uids) -> dict:
    what = f"task {uid}"
    for tag in ("DurationFormat", "RemainingDurationFormat"):
        if _t(t, tag) in _ELAPSED_OR_PERCENT:
            raise OpError(f"{what}: the duration is in elapsed or percent units ({tag} {_t(t, tag)}), which are not read")
    total = _hours(_t(t, "Duration"), f"{what}, Duration")
    if total is None:
        raise OpError(f"{what}: has no duration")
    remain = _hours(_t(t, "RemainingDuration"), f"{what}, RemainingDuration")
    pct = _num(_t(t, "PercentComplete"), f"{what}, percent complete")
    a_start, a_end = _stamp(_t(t, "ActualStart"), f"{what}, ActualStart"), _stamp(_t(t, "ActualFinish"), f"{what}, ActualFinish")
    complete = pct >= 100 or a_end is not None
    started = complete or a_start is not None or pct > 0
    derived = remain is None
    if remain is None:
        remain = 0.0 if complete else total * (1 - pct / 100)
    if complete:
        remain = 0.0
    milestone = _flag(t, "Milestone")
    cal = _t(t, "CalendarUID")
    row = {"task_id": uid, "proj_id": "1", "wbs_id": wbs, "task_type": "TT_Mile" if milestone else "TT_Task",
           "task_code": _t(t, "ID") or uid, "task_name": label,
           "status_code": "TK_Complete" if complete else "TK_Active" if started else "TK_NotStart",
           "clndr_id": cal if cal in cal_uids else default_cal,
           "target_drtn_hr_cnt": f"{total:g}", "remain_drtn_hr_cnt": f"{remain:g}", "_derived_remaining": derived}
    if a_start:
        row["act_start_date"] = a_start
    if a_end:
        row["act_end_date"] = a_end
    ct = CONSTRAINT.get(_t(t, "ConstraintType") or "0")
    if ct:
        row["cstr_type"] = ct
        d = _stamp(_t(t, "ConstraintDate"), f"{what}, ConstraintDate")
        if d and ct != "CS_ALAP":
            row["cstr_date"] = d
        elif ct != "CS_ALAP":
            raise OpError(f"{what}: a constraint that needs a date has none")
    return row
