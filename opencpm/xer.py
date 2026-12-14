"""
Reading a P6 .xer file into the engine: the file's own tables, its calendars, and the
engine's input (opencpm.p6.Task, Link and Options) built from them.

No third-party reader: a .xer is tab-separated `%T` table, `%F` fields and `%R` rows, and
the engine needs only a few columns of a few tables. Pure Python, so it runs under
Pyodide in a browser as well.

    from opencpm import xer
    result = xer.recalculate(open("file.xer", encoding="cp1252").read())
    result.dates[task_id].es        # the engine's early start
    result.differences              # where the file's stored dates disagree with the engine
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from opencpm import p6 as cpm
from opencpm.worktime import WorkCalendar

logger = logging.getLogger("opencpm")

# P6 stores calendar exception dates as day serials with this epoch (Excel-compatible).
_CAL_EPOCH = date(1899, 12, 30)


def parse_tables(text: str) -> dict:
    """{table name: [{field: value}, ...]} from the file's %T/%F/%R structure, verbatim."""
    tables: dict = {}
    fields: list = []
    rows = None
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if line.startswith("%T\t"):
            rows = tables.setdefault(line.split("\t", 1)[1].strip(), [])
        elif line.startswith("%F\t"):
            fields = line.split("\t")[1:]
        elif line.startswith("%R\t") and rows is not None:
            row = line.split("\t")[1:]
            rows.append(dict(zip(fields, (row + [""] * len(fields))[: len(fields)])))
    return tables


def _parse_cal_node(s: str, i: int):
    """Recursive-descent parser for one node of P6's CalendarData format:
    ``(0||name(params)(child child ...))`` — params contain no parentheses, and
    children (further nodes) are wrapped in their own paren *group* after the
    params, which may be empty: ``()``."""
    j = s.index("||", i)
    k = s.index("(", j + 2)
    name = s[j + 2 : k]
    p = s.index(")", k)
    params = s[k + 1 : p]
    i = p + 1
    children = []
    while i < len(s):
        c = s[i]
        if c in " \t\r\n":
            i += 1
        elif c == "(":
            # A child group: ( node* )
            i += 1
            while i < len(s):
                if s[i] in " \t\r\n":
                    i += 1
                elif s[i] == "(":
                    child, i = _parse_cal_node(s, i)
                    children.append(child)
                elif s[i] == ")":
                    i += 1
                    break
                else:
                    i += 1
        elif c == ")":
            return {"name": name, "params": params, "children": children}, i + 1
        else:
            i += 1
    return {"name": name, "params": params, "children": children}, i


def _periods_of(node):
    out = []
    for ch in node["children"]:
        parts = ch["params"].split("|")
        if len(parts) >= 4 and parts[0] == "s" and parts[2] == "f":
            out.append({"start": parts[1], "finish": parts[3]})
    return out


def parse_calendar_data(blob: str):
    """Decode clndr_data into weekday work patterns and dated exceptions.
    Weekday keys are P6's 1..7 = Sunday..Saturday; a day/exception with no work
    periods is non-working (a holiday, when it appears as an exception)."""
    weekdays: dict[str, list] = {str(d): [] for d in range(1, 8)}
    exceptions: list[dict] = []
    start = blob.find("(")
    if start == -1:
        return weekdays, exceptions
    try:
        root, _ = _parse_cal_node(blob, start)
    except (ValueError, IndexError):
        logger.warning("Unparseable clndr_data blob (len=%d)", len(blob))
        return weekdays, exceptions
    for section in root["children"]:
        if section["name"] == "DaysOfWeek":
            for day in section["children"]:
                if day["name"] in weekdays:
                    weekdays[day["name"]] = _periods_of(day)
        elif section["name"] == "Exceptions":
            for exc in section["children"]:
                parts = exc["params"].split("|")
                if len(parts) >= 2 and parts[0] == "d":
                    try:
                        d = _CAL_EPOCH + timedelta(days=int(parts[1]))
                    except (ValueError, OverflowError):
                        continue
                    exceptions.append({"date": d.isoformat(), "periods": _periods_of(exc)})
    exceptions.sort(key=lambda e: e["date"])
    return weekdays, exceptions




def _dt(s) -> Optional[datetime]:
    """Raw-table dates are 'YYYY-MM-DD HH:MM' strings, empty when unset."""
    try:
        return datetime.fromisoformat(s.strip()) if s and s.strip() else None
    except ValueError:
        return None


def _hrs(s) -> Optional[float]:
    try:
        return float(s) if s not in (None, "") else None
    except ValueError:
        return None


def engine_input(task_rows: list, pred_rows: list, project: dict, sched: dict):
    """(tasks, links, options) for cpm.schedule from the raw TASK, TASKPRED, PROJECT
    rows of one project and its SCHEDOPTIONS row."""
    pid = str(project.get("proj_id"))
    tasks = [cpm.Task(
        id=int(r["task_id"]),
        task_type=r.get("task_type", ""),
        status=r.get("status_code", ""),
        clndr_id=r.get("clndr_id", ""),
        remaining_hrs=_hrs(r.get("remain_drtn_hr_cnt")) or 0.0,
        act_start=_dt(r.get("act_start_date")),
        act_end=_dt(r.get("act_end_date")),
        cstr_type=r.get("cstr_type", ""),
        cstr_date=_dt(r.get("cstr_date")),
        cstr_type2=r.get("cstr_type2", ""),
        cstr_date2=_dt(r.get("cstr_date2")),
        expect_end=_dt(r.get("expect_end_date")),
        external_dates=bool(_dt(r.get("external_early_start_date")) or _dt(r.get("external_late_end_date"))),
        suspend_date=_dt(r.get("suspend_date")),
        resume_date=_dt(r.get("resume_date")),
    ) for r in task_rows if r.get("proj_id") == pid]
    # Every relationship touching this project, cross-project ones included: the
    # engine refuses those explicitly rather than dropping them.
    links = []
    for r in pred_rows:
        if r.get("proj_id") != pid and r.get("pred_proj_id") != pid:
            continue
        try:
            links.append(cpm.Link(int(r["pred_task_id"]), int(r["task_id"]), r.get("pred_type", ""),
                                  _hrs(r.get("lag_hr_cnt")) or 0.0))
        except (KeyError, ValueError):
            continue
    # P6 stores its three progress modes as two flags; neither set means Actual Dates.
    if sched.get("sched_progress_override") == "Y":
        mode = "override"
    elif sched.get("sched_retained_logic") == "Y" or not sched:
        mode = "retained"
    else:
        mode = "actual"
    # What the file does not state is named, not defaulted in silence (cpm.warnings says it).
    assumed = []
    if not sched.get("sched_float_type"):
        assumed.append(("float type", "finish float"))
    if not sched.get("sched_calendar_on_relationship_lag"):
        assumed.append(("relationship lag calendar", "the predecessor's calendar (sources disagree on P6's own default)"))
    if not sched:
        assumed.append(("progress mode", "Retained Logic"))
    flag = sched.get("sched_use_project_end_date_for_float")
    opts = cpm.Options(
        data_date=_dt(project.get("last_recalc_date")),
        progress_mode=mode,
        float_type=sched.get("sched_float_type") or "FT_FF",
        lag_calendar=sched.get("sched_calendar_on_relationship_lag") or "rcal_Predecessor",
        open_ends_critical=sched.get("sched_open_critical_flag") == "Y",
        use_expected_finish=sched.get("sched_use_expect_end_flag") == "Y",
        must_finish=_dt(project.get("plan_end_date")),
        plan_start=_dt(project.get("plan_start_date")),
        ss_lag_from_actual_start=sched.get("sched_lag_early_start_flag") == "N",
        multiple_float_paths=sched.get("enable_multiple_longest_path_calc") == "Y"
        or any(r.get("float_path") for r in task_rows if r.get("proj_id") == pid),
        float_path_data=any(r.get("float_path") for r in task_rows if r.get("proj_id") == pid)
        or any(r.get("float_path") for r in pred_rows if r.get("proj_id") == pid),
        use_project_end_for_float={"Y": True, "N": False}.get(flag),
        assumed=tuple(assumed),
    )
    return tasks, links, opts


def stored_dates(task_rows: list, pid: str) -> dict:
    """P6's own result per incomplete activity: the remaining early/late dates where
    P6 writes them (restart_date etc.), else the early/late dates, plus float.
    Completed work has no remaining dates or float and is not compared; neither are
    WBS summaries, which the engine does not place."""
    out = {}
    for r in task_rows:
        if r.get("proj_id") != pid or r.get("status_code") == cpm.COMPLETE or r.get("task_type") == "TT_WBS":
            continue
        out[int(r["task_id"])] = cpm.Dates(
            es=_dt(r.get("restart_date")) or _dt(r.get("early_start_date")),
            ef=_dt(r.get("reend_date")) or _dt(r.get("early_end_date")),
            ls=_dt(r.get("rem_late_start_date")) or _dt(r.get("late_start_date")),
            lf=_dt(r.get("rem_late_end_date")) or _dt(r.get("late_end_date")),
            tf=_hrs(r.get("total_float_hr_cnt")),
            ff=_hrs(r.get("free_float_hr_cnt")),
        )
    return out



def calendars_of(tables: dict):
    """({clndr_id: WorkCalendar}, the default calendar or None) from the CALENDAR table."""
    cals, default = {}, None
    for row in tables.get("CALENDAR", []):
        weekdays, exceptions = parse_calendar_data(row.get("clndr_data", ""))
        cal = WorkCalendar(weekdays, exceptions)
        cals[row.get("clndr_id", "")] = cal
        if row.get("default_flag") == "Y":
            default = cal
    return cals, default


@dataclass
class Recalculation:
    """The engine's answer for one project of a file, beside what the file stored."""
    project_id: str
    options: cpm.Options
    dates: dict
    stored: dict
    differences: list


def recalculate(text: str, project_id: Optional[str] = None) -> Recalculation:
    """Recalculate one project of a .xer file (the one with the most activities when none is named) and compare it
    with the dates and float the file stored. Raises opencpm.p6.LogicLoop when the logic loops;
    check `opencpm.p6.refusal_reason` first to learn whether a file uses what the engine does
    not carry."""
    tables = parse_tables(text)
    cals, default = calendars_of(tables)
    return recalculate_tables(tables, cals, default, project_id)


def pick_project(tables: dict, project_id: Optional[str] = None) -> dict:
    """The PROJECT row named, else the project that owns the most activities (a file often
    carries empty baseline projects first). ValueError when there is none."""
    projects = tables.get("PROJECT", [])
    if project_id is None:
        counts: dict = {}
        for r in tables.get("TASK", []):
            counts[r.get("proj_id")] = counts.get(r.get("proj_id"), 0) + 1
        projects = sorted(projects, key=lambda p: -counts.get(p.get("proj_id"), 0))
    project = next((p for p in projects if project_id is None or p.get("proj_id") == str(project_id)), None)
    if project is None:
        raise ValueError("no such project in the file")
    return project


def recalculate_tables(tables: dict, cals: dict, default, project_id: Optional[str] = None) -> Recalculation:
    """`recalculate` on tables already read (from a .xer or from P6 XML) with their calendars."""
    project = pick_project(tables, project_id)
    pid = project["proj_id"]
    sched = next((r for r in tables.get("SCHEDOPTIONS", []) if r.get("proj_id") == pid), {})
    tasks, links, opts = engine_input(tables.get("TASK", []), tables.get("TASKPRED", []), project, sched)
    dates = cpm.schedule(tasks, links, cals, default, opts)
    stored = stored_dates(tables.get("TASK", []), pid)
    return Recalculation(pid, opts, dates, stored, cpm.differences(dates, stored))
