"""
CSV in and out of the native document: two plain tables, with what they cannot carry said.

    doc = translate_csv.from_csv(activities_text, relationships_text, data_date="2026-03-02 08:00")
    acts, rels, loss = translate_csv.to_csv(doc)

Two tables carry no calendar, no data date and no settings, so reading them needs the data date
and builds the one calendar a CSV can mean (Monday to Friday, `hours_per_day` hours from 08:00),
and the project's source says "csv", which `translate.to_xer` reports. Writing them says, in the Loss, everything the
document holds that two tables do not: constraints, calendars, WBS, settings, and every column
beyond the ones written.
"""

import csv
import io
from datetime import datetime

from opencpm import csvin, model, translate
from opencpm.opbase import OpError

ACTIVITY_COLUMNS = ("id", "code", "name", "duration_days", "status", "start", "finish")
RELATIONSHIP_COLUMNS = ("pred", "succ", "type", "lag_days")
_STATUS = {"": "TK_NotStart", "notstarted": "TK_NotStart", "active": "TK_Active", "complete": "TK_Complete", "completed": "TK_Complete"}
_STATUS_OUT = {"TK_NotStart": "", "TK_Active": "active", "TK_Complete": "complete"}
_TYPE_OUT = {"PR_FS": "FS", "PR_SS": "SS", "PR_FF": "FF", "PR_SF": "SF"}
_PERIODS = [{"start": "08:00", "finish": "12:00"}, {"start": "13:00", "finish": "17:00"}]


def _g(x: float) -> str:
    return f"{x:g}"


def from_csv(activities: str, relationships: str, data_date: str, hours_per_day: float = 8.0,
             name: str = "CSV import", new_id=None) -> model.Document:
    try:
        data_date = datetime.strptime(data_date, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")    # the one form the engine reads
    except (TypeError, ValueError):
        raise OpError("a CSV carries no data date: give one, as YYYY-MM-DD HH:MM") from None
    if not isinstance(hours_per_day, (int, float)) or isinstance(hours_per_day, bool) \
            or not 0 < hours_per_day <= 12 or abs(hours_per_day * 60 - round(hours_per_day * 60)) > 1e-6:
        raise OpError("hours per day must be above 0 and at most 12, in whole minutes")
    try:
        tasks = csvin.read_activities(activities, hours_per_day)       # these two read and refuse as the CSV reader does
        csvin.read_relationships(relationships, tasks, hours_per_day)
    except csvin.CsvError as e:
        raise OpError(str(e)) from None
    # A working day of exactly N hours: from 08:00 to a 12:00 lunch at most, then from 13:00. Monday to Friday, as P6
    # numbers days (2 = Monday).
    def clock(m: int) -> str:
        return f"{m // 60:02d}:{m % 60:02d}"

    total = round(hours_per_day * 60)
    first = min(total, 240)
    day = [{"start": "08:00", "finish": clock(480 + first)}]
    if total > first:
        day.append({"start": "13:00", "finish": clock(780 + total - first)})
    hrs = hours_per_day
    cal = {"1": [], "7": [], **{str(d): day for d in range(2, 7)}}
    blob = translate.calendar_blob(cal, [])
    # csvin compares ids as whole numbers ("01" is activity 1); the rows keep that one form so the links find them.
    rows = [{**r, "id": str(int(r["id"]))} for _, r in csvin._rows(activities, "activities", ("id", "duration_days"))]
    task_rows = []
    for r in rows:
        status = _STATUS[r.get("status", "").replace(" ", "").replace("_", "").lower()]
        # Completed work has nothing remaining, so the reader this validates with takes it without a duration.
        try:
            d = (csvin._num(r["duration_days"], "activities", 0) if r["duration_days"] or status != "TK_Complete" else 0.0) * hrs
        except csvin.CsvError:
            raise OpError(f"activity {r['id']}: {r['duration_days']!r} is not a number of days") from None
        row = {"task_id": r["id"], "proj_id": "1", "wbs_id": "1", "clndr_id": "1", "task_type": "TT_Task",
               "task_code": r.get("code") or r["id"], "task_name": r.get("name", ""), "status_code": status,
               "target_drtn_hr_cnt": _g(d), "remain_drtn_hr_cnt": "0" if status == "TK_Complete" else _g(d)}
        for col, field in (("start", "act_start_date"), ("finish", "act_end_date")):
            if r.get(col):
                row[field] = datetime.fromisoformat(r[col]).strftime("%Y-%m-%d %H:%M")
        task_rows.append(row)
    pred_rows = []
    for i, (_, r) in enumerate(csvin._rows(relationships, "relationships", ("pred", "succ")), start=1):
        lag = float(r["lag_days"]) * hrs if r.get("lag_days") else 0.0
        pred_rows.append({"task_pred_id": str(i), "task_id": str(int(r["succ"])), "pred_task_id": str(int(r["pred"])), "proj_id": "1",
                          "pred_proj_id": "1", "pred_type": csvin._TYPES[(r.get("type") or "FS").upper()],
                          "lag_hr_cnt": _g(lag)})
    tables = {
        "PROJECT": [{"proj_id": "1", "proj_short_name": name, "last_recalc_date": data_date}],
        "CALENDAR": [{"clndr_id": "1", "clndr_name": f"Mon-Fri {_g(hrs)} h", "default_flag": "Y", "clndr_data": blob}],
        "PROJWBS": [{"wbs_id": "1", "proj_id": "1", "wbs_short_name": name, "wbs_name": name, "parent_wbs_id": ""}],
        "TASK": task_rows, "TASKPRED": pred_rows, "SCHEDOPTIONS": [],
    }
    kw = {} if new_id is None else {"new_id": new_id}
    return model.from_tables(tables, "1", fmt="csv", **kw)


def to_csv(doc: model.Document, hours_per_day: float = 8.0) -> tuple:
    """(activities CSV, relationships CSV, Loss)."""
    loss = translate.Loss(dict(doc.dropped))
    code = {a.id: a.source.key for a in doc.activities}
    out_a = io.StringIO()
    w = csv.writer(out_a, lineterminator="\n")
    w.writerow(ACTIVITY_COLUMNS)
    for a in doc.activities:
        f = a.fields
        status = f.get("status_code", "")
        hrs = 0.0 if status == "TK_Complete" else float(f.get("remain_drtn_hr_cnt") or 0)
        w.writerow([a.source.key, a.code, a.name, _g(hrs / hours_per_day), _STATUS_OUT.get(status, ""),
                    (f.get("act_start_date") or "").replace(" ", "T"), (f.get("act_end_date") or "").replace(" ", "T")])
    out_r = io.StringIO()
    w = csv.writer(out_r, lineterminator="\n")
    w.writerow(RELATIONSHIP_COLUMNS)
    skipped = 0
    for r in doc.relationships:
        if r.pred not in code or r.succ not in code:
            skipped += 1
            continue
        w.writerow([code[r.pred], code[r.succ], _TYPE_OUT.get(r.type, r.type), _g(r.lag_hrs / hours_per_day)])
    loss.notes.append(f"durations are the remaining work, in days of {_g(hours_per_day)} h; the calendars, "
                      "WBS, constraints, settings and every other column are not in two tables")
    if skipped:
        loss.notes.append(f"{skipped} relationship(s) to an activity outside this project are not written")
    types = sorted({a.fields.get("task_type", "") for a in doc.activities} - {"TT_Task", ""})
    if types:
        loss.notes.append(f"activity types other than a task ({', '.join(types)}) are written as tasks")
    return out_a.getvalue(), out_r.getvalue(), loss
