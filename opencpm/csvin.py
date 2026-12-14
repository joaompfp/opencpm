"""CSV in: activities and relationships from people who have no P6 file.

Two tables, read with the standard `csv` module and nothing else:

    activities:     id, duration_days [, status, start, finish]   (start/finish ISO, actuals of started work)
    relationships:  pred, succ [, type, lag_days]                 (type FS, SS, FF or SF; default FS)

Column names are matched case-insensitively. Durations and lags are in working days of the calendar
passed in (`hours_per_day` converts to the engine's working hours). Status is `complete`, `active`
or empty for not started. The result is what `opencpm.p6.schedule` takes: tasks and links; the
caller supplies the calendar and the data date, as nothing in two plain tables carries them.
Anything unreadable raises `CsvError` naming the row, never a silent default.
"""

import csv
import io
from datetime import datetime

from opencpm.core import Link
from opencpm.p6 import ACTIVE, COMPLETE, Task

NOT_STARTED = "TK_NotStart"
_TYPES = {"FS": "PR_FS", "SS": "PR_SS", "FF": "PR_FF", "SF": "PR_SF"}
_STATUS = {"": NOT_STARTED, "notstarted": NOT_STARTED, "active": ACTIVE, "complete": COMPLETE, "completed": COMPLETE}


class CsvError(ValueError):
    pass


def _rows(text: str, what: str, required: tuple):
    reader = csv.DictReader(io.StringIO(text))
    names = {(n or "").strip().lower(): n for n in (reader.fieldnames or [])}
    missing = [c for c in required if c not in names]
    if missing:
        raise CsvError(f"{what}: missing column {', '.join(missing)}")
    for line, row in enumerate(reader, start=2):
        yield line, {k: (row[v] or "").strip() for k, v in names.items()}


def _num(value: str, what: str, line: int) -> float:
    try:
        return float(value)
    except ValueError:
        raise CsvError(f"{what}, line {line}: {value!r} is not a number") from None


def _when(value: str, what: str, line: int):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise CsvError(f"{what}, line {line}: {value!r} is not an ISO date") from None


def read_activities(text: str, hours_per_day: float = 8.0, calendar_id: str = "") -> list:
    seen, out = set(), []
    for line, r in _rows(text, "activities", ("id", "duration_days")):
        try:
            tid = int(r["id"])
        except ValueError:
            raise CsvError(f"activities, line {line}: id {r['id']!r} is not a whole number") from None
        if tid in seen:
            raise CsvError(f"activities, line {line}: id {tid} appears twice")
        seen.add(tid)
        status = _STATUS.get(r.get("status", "").replace(" ", "").replace("_", "").lower())
        if status is None:
            raise CsvError(f"activities, line {line}: status {r['status']!r} is not complete, active or empty")
        out.append(Task(id=tid, status=status, clndr_id=calendar_id,
                        remaining_hrs=0.0 if status == COMPLETE else _num(r["duration_days"], "activities", line) * hours_per_day,
                        act_start=_when(r.get("start", ""), "activities", line),
                        act_end=_when(r.get("finish", ""), "activities", line)))
    return out


def read_relationships(text: str, tasks, hours_per_day: float = 8.0) -> list:
    ids = {t.id for t in tasks}
    out = []
    for line, r in _rows(text, "relationships", ("pred", "succ")):
        try:
            pred, succ = int(r["pred"]), int(r["succ"])
        except ValueError:
            raise CsvError(f"relationships, line {line}: pred and succ must be whole numbers") from None
        for x in (pred, succ):
            if x not in ids:
                raise CsvError(f"relationships, line {line}: activity {x} is not in the activities table")
        kind = _TYPES.get((r.get("type") or "FS").upper())
        if kind is None:
            raise CsvError(f"relationships, line {line}: type {r['type']!r} is not FS, SS, FF or SF")
        lag = _num(r["lag_days"], "relationships", line) * hours_per_day if r.get("lag_days") else 0.0
        out.append(Link(pred, succ, kind, lag))
    return out
