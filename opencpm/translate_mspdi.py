"""
The document written as MSPDI, the XML Microsoft Project opens.

Written, not read: reading a Project file is XERlock's reader (backend/mspdi.py), and what this module
writes is checked by reading it back there. The file carries what the document holds that MSPDI has a place
for (calendars and their exceptions, WBS as summary tasks, tasks with their durations, constraints and actual
dates, and the links) and the `Loss` says, in words, what it does not carry.

Dates the engine calculated are NOT written: Microsoft Project calculates them when it opens the file, under
its own rules, and the two can differ. Nothing here claims they match; the file has not been opened in
Microsoft Project by this library's tests.

    xml, loss = translate_mspdi.to_mspdi(doc)
"""

from datetime import date, datetime
from xml.etree import ElementTree as ET

from opencpm import model, translate

NS = "http://schemas.microsoft.com/project"
# P6 constraint -> MSPDI ConstraintType (0 ASAP, 1 ALAP, 2 MSO, 3 MFO, 4 SNET, 5 SNLT, 6 FNET, 7 FNLT)
CONSTRAINT = {"CS_ALAP": 1, "CS_MSO": 2, "CS_MEO": 3, "CS_MSOA": 4, "CS_MSOB": 5, "CS_MEOA": 6, "CS_MEOB": 7,
              "CS_MANDSTART": 2, "CS_MANDFIN": 3}
LINK_TYPE = {"PR_FF": 0, "PR_FS": 1, "PR_SF": 2, "PR_SS": 3}


# MSPDI is an xsd:sequence: the children of an element must come in the schema's order. Only what is written is listed.
ORDER = {
    "Project": ["SaveVersion", "Name", "ScheduleFromStart", "StartDate", "CalendarUID", "MinutesPerDay", "MinutesPerWeek",
                "StatusDate", "Calendars", "Tasks"],
    "Calendar": ["UID", "Name", "IsBaseCalendar", "WeekDays"],
    "WeekDay": ["DayType", "DayWorking", "TimePeriod", "WorkingTimes"],
    "Task": ["UID", "ID", "Name", "WBS", "OutlineNumber", "OutlineLevel", "Duration", "Milestone", "Summary",
             "ConstraintType", "CalendarUID", "ConstraintDate", "PercentComplete", "ActualStart", "ActualFinish",
             "RemainingDuration", "PredecessorLink"],
    "PredecessorLink": ["PredecessorUID", "Type", "LinkLag", "LagFormat"],
}


def _in_schema_order(el) -> None:
    order = ORDER.get(el.tag.rsplit("}", 1)[-1])
    for child in el:
        _in_schema_order(child)
    if order:
        rank = {name: i for i, name in enumerate(order)}
        el[:] = sorted(el, key=lambda c: rank.get(c.tag.rsplit("}", 1)[-1], len(order)))    # stable: repeats keep their order


def _iso(hrs: float) -> str:
    minutes = round(hrs * 60)
    return f"PT{minutes // 60}H{minutes % 60}M0S"


def _stamp(v: str) -> str:
    return datetime.strptime(v.strip(), "%Y-%m-%d %H:%M").strftime("%Y-%m-%dT%H:%M:%S")


def _sub(parent, tag, text=None):
    el = ET.SubElement(parent, f"{{{NS}}}{tag}")
    if text is not None:
        el.text = str(text)
    return el


def _times(parent, periods):
    wt = _sub(parent, "WorkingTimes")
    for p in periods:
        t = _sub(wt, "WorkingTime")
        _sub(t, "FromTime", p["start"] + ":00")
        _sub(t, "ToTime", ("24:00" if p["finish"] == "00:00" else p["finish"]) + ":00")


def to_mspdi(doc: model.Document) -> tuple:
    """(the XML text, the Loss)."""
    loss = translate.Loss()
    ET.register_namespace("", NS)
    root = ET.Element(f"{{{NS}}}Project")
    f = doc.project.fields
    _sub(root, "SaveVersion", 14)
    _sub(root, "Name", doc.project.name or "openCPM")
    _sub(root, "ScheduleFromStart", 1)
    default = next((c for c in doc.calendars if c.default), doc.calendars[0] if doc.calendars else None)
    uid_of_cal = {c.id: str(i + 1) for i, c in enumerate(doc.calendars)}
    if default:
        _sub(root, "CalendarUID", uid_of_cal[default.id])
    if f.get("last_recalc_date"):
        _sub(root, "StatusDate", _stamp(f["last_recalc_date"]))
    if f.get("plan_start_date"):
        _sub(root, "StartDate", _stamp(f["plan_start_date"]))
    # A working day's length in minutes: the default calendar's Monday (the day a week most often starts working).
    day = 0
    if default:
        for p in default.weekdays.get("2", []):
            end = 1440 if p["finish"] == "00:00" else int(p["finish"][:2]) * 60 + int(p["finish"][3:])
            day += end - (int(p["start"][:2]) * 60 + int(p["start"][3:]))
    _sub(root, "MinutesPerDay", day or 480)
    _sub(root, "MinutesPerWeek", (day or 480) * 5)
    cals = _sub(root, "Calendars")
    for c in doc.calendars:
        el = _sub(cals, "Calendar")
        _sub(el, "UID", uid_of_cal[c.id])
        _sub(el, "Name", c.name or f"Calendar {uid_of_cal[c.id]}")
        _sub(el, "IsBaseCalendar", 1)
        days = _sub(el, "WeekDays")
        for d in range(1, 8):
            periods = c.weekdays.get(str(d), [])
            wd = _sub(days, "WeekDay")
            _sub(wd, "DayType", d)
            _sub(wd, "DayWorking", 1 if periods else 0)
            if periods:
                _times(wd, periods)
        for e in c.exceptions:
            wd = _sub(days, "WeekDay")
            _sub(wd, "DayType", 0)
            _sub(wd, "DayWorking", 1 if e["periods"] else 0)
            tp = _sub(wd, "TimePeriod")
            _sub(tp, "FromDate", e["date"] + "T00:00:00")
            _sub(tp, "ToDate", e["date"] + "T23:59:00")
            if e["periods"]:
                _times(wd, e["periods"])

    tasks = _sub(root, "Tasks")
    uid = 0
    wbs_uid: dict = {}
    children: dict = {}
    for w in doc.wbs:
        children.setdefault(w.parent, []).append(w)
    by_wbs: dict = {}
    for a in doc.activities:
        by_wbs.setdefault(a.wbs, []).append(a)
    act_uid: dict = {}
    mapped_mandatory = []
    overrun: list = []
    second_dropped: list = []

    def task_el(name, level, outline_number, summary):
        nonlocal uid
        uid += 1
        t = _sub(tasks, "Task")
        _sub(t, "UID", uid)
        _sub(t, "ID", uid)
        _sub(t, "Name", name)
        _sub(t, "OutlineLevel", level)
        _sub(t, "OutlineNumber", outline_number)
        _sub(t, "Summary", 1 if summary else 0)
        return t, uid

    root_task, _ = task_el(doc.project.name or "Project", 0, "0", True)    # Project's own task 0

    def walk(parent, level, prefix, taken):
        """The child WBS elements of `parent`, numbered after the `taken` siblings its activities already hold, so
        an activity and a WBS element never share an outline number."""
        for i, w in enumerate(children.get(parent, []), start=taken + 1):
            number = f"{prefix}{i}"
            t, u = task_el(w.name or w.code, level, number, True)
            wbs_uid[w.id] = u
            _sub(t, "WBS", number)
            own = by_wbs.get(w.id, [])
            for k, a in enumerate(own, start=1):
                _activity(a, level + 1, f"{number}.{k}")
            walk(w.id, level + 1, number + ".", len(own))

    def _activity(a, level, number):
        t, u = task_el(f"{a.code} {a.name}".strip() if a.name else a.code, level, number, False)
        act_uid[a.id] = u
        row = a.fields
        status = row.get("status_code", "")
        remain = float(row.get("remain_drtn_hr_cnt") or 0)
        target = float(row.get("target_drtn_hr_cnt") or remain)
        _sub(t, "WBS", number)
        if a.calendar in uid_of_cal and (default is None or a.calendar != default.id):
            _sub(t, "CalendarUID", uid_of_cal[a.calendar])
        # What the document schedules is the remaining work: for work not started it is the duration; for work started,
        # the original duration (or the remaining, when that has grown past it) with the remaining beside it.
        total = remain if status == "TK_NotStart" else max(target, remain)
        _sub(t, "Duration", _iso(total))
        _sub(t, "RemainingDuration", _iso(remain))
        _sub(t, "Milestone", 1 if row.get("task_type") in ("TT_Mile", "TT_FinMile") else 0)
        ct, cd = row.get("cstr_type", ""), row.get("cstr_date", "")
        second = (row.get("cstr_type2", ""), row.get("cstr_date2", ""))
        if ct not in CONSTRAINT and second[0] in CONSTRAINT:      # a secondary alone governs the schedule too
            ct, cd, second = second[0], second[1], ("", "")
        if second[0] in CONSTRAINT:
            second_dropped.append(a.code)
        if ct in CONSTRAINT:
            _sub(t, "ConstraintType", CONSTRAINT[ct])
            if cd:
                _sub(t, "ConstraintDate", _stamp(cd))
            if ct in ("CS_MANDSTART", "CS_MANDFIN"):
                mapped_mandatory.append(a.code)
        if row.get("act_start_date"):
            _sub(t, "ActualStart", _stamp(row["act_start_date"]))
        if row.get("act_end_date"):
            _sub(t, "ActualFinish", _stamp(row["act_end_date"]))
        if status == "TK_Complete":
            _sub(t, "PercentComplete", 100)
        elif status == "TK_Active" and total > 0:
            _sub(t, "PercentComplete", min(99, max(0, int((1 - remain / total) * 100))))      # never 100 for unfinished work
            if remain > target:
                overrun.append(a.code)
        return t

    loose = by_wbs.get(None, [])          # activities under no WBS element come first, at the top level
    for k, a in enumerate(loose, start=1):
        _activity(a, 1, str(k))
    walk(None, 1, "", len(loose))
    task_of = {}
    for t in tasks.findall(f"{{{NS}}}Task"):
        task_of[t.findtext(f"{{{NS}}}UID")] = t
    external = 0
    for r in doc.relationships:
        if r.pred not in act_uid or r.succ not in act_uid:
            external += 1
            continue
        link = _sub(task_of[str(act_uid[r.succ])], "PredecessorLink")
        _sub(link, "PredecessorUID", act_uid[r.pred])
        _sub(link, "Type", LINK_TYPE.get(r.type, 1))
        _sub(link, "LinkLag", round(r.lag_hrs * 60 * 10))
        _sub(link, "LagFormat", 5)
    _in_schema_order(root)
    ET.indent(root)
    xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(root, encoding="unicode") + "\n"

    loss.dropped_tables.update(doc.dropped)
    loss.notes.append("no dates are written for the tasks: Microsoft Project calculates them when it opens the file, under its own "
                      "rules, and they can differ from the dates XERlock's engine calculates for the same logic; this file has "
                      "not been opened in Microsoft Project by openCPM's tests")
    loss.notes.append("elements are written in the order the published MSPDI schema gives; the file has not been validated against the "
                      "schema document itself")
    loss.notes.append("percent complete is derived from the remaining and original durations; resources, costs, codes and baselines "
                      "are not written")
    if mapped_mandatory:
        loss.notes.append(f"{len(mapped_mandatory)} mandatory constraint(s) are written as Must Start On / Must Finish On, "
                          f"the nearest MSPDI has ({', '.join(mapped_mandatory[:5])}{'…' if len(mapped_mandatory) > 5 else ''})")
    if overrun:
        loss.notes.append(f"{len(overrun)} started activit{'y has' if len(overrun) == 1 else 'ies have'} more work remaining than its original "
                          f"duration ({', '.join(overrun[:5])}{'…' if len(overrun) > 5 else ''}): the duration written is the remaining")
    if second_dropped:
        loss.notes.append(f"{len(second_dropped)} activit{'y has' if len(second_dropped) == 1 else 'ies have'} two constraints and MSPDI holds one: "
                          f"the secondary is not written ({', '.join(second_dropped[:5])}{'…' if len(second_dropped) > 5 else ''})")
    if external:
        loss.notes.append(f"{external} relationship(s) to an activity outside this project are not written")
    if any(a.fields.get("task_type") not in ("TT_Task", "TT_Mile", "TT_FinMile", "", None) for a in doc.activities):
        loss.notes.append("activity types other than task and milestone (level of effort, WBS summary, resource dependent) "
                          "are written as ordinary tasks")
    if any(date.fromisoformat(e["date"]) for c in doc.calendars for e in c.exceptions):
        loss.notes.append("calendar exceptions are written as single days; P6 recurrence is not modelled by the document")
    return xml, loss
