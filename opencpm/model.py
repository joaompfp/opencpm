"""
The native document: a schedule as objects with an identity of their own.

A .xer file names things by keys that belong to the file (`task_id`, `wbs_id`) and by codes a
person typed, and both repeat across files and sometimes within one. The document gives every
project, WBS node, activity, relationship and calendar a UUID that never changes while the
document lives, and keeps what the file called it as provenance (`source`). Everything the file
said about an object stays on it verbatim (`fields`), so nothing is lost by reading a file in,
and what the engine is fed is derived from the document, never the other way round.

    doc = model.from_tables(xer.parse_tables(text))
    proj = doc.projection()                 # the engine's input, with the id mapping
    dates = cpm.schedule(proj.tasks, proj.links, proj.calendars, proj.default_calendar, proj.options)
    by_uuid = proj.by_uuid(dates)           # {activity uuid: Dates}

This is the read-only first step (XERlock#139, section 2): the translators out of the model,
the stored form and the operation log build on it.
"""

import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

from opencpm import p6 as cpm
from opencpm import xer
from opencpm.worktime import WorkCalendar

SCHEMA_VERSION = 2


@dataclass(frozen=True)
class Source:
    """Where an object came from: the format, the table and the file's own key."""
    format: str
    table: str
    key: str


@dataclass
class Obj:
    id: str
    source: Source
    fields: dict            # the file's row, verbatim


@dataclass
class Project(Obj):
    name: str = ""


@dataclass
class Wbs(Obj):
    code: str = ""
    name: str = ""
    parent: Optional[str] = None      # a WBS uuid


@dataclass
class Calendar(Obj):
    name: str = ""
    weekdays: dict = field(default_factory=dict)      # P6 weekday "1".."7" -> [{"start","finish"}]
    exceptions: list = field(default_factory=list)    # [{"date", "periods"}]
    default: bool = False


@dataclass
class Activity(Obj):
    code: str = ""
    name: str = ""
    wbs: Optional[str] = None         # a WBS uuid
    calendar: Optional[str] = None    # a calendar uuid


@dataclass
class Relationship(Obj):
    pred: Optional[str] = None        # an activity uuid; None when the predecessor is in another project
    succ: Optional[str] = None
    type: str = ""
    lag_hrs: float = 0.0


@dataclass
class Document:
    project: Project
    settings: dict = field(default_factory=dict)     # the SCHEDOPTIONS row, verbatim
    calendars: list = field(default_factory=list)
    wbs: list = field(default_factory=list)
    activities: list = field(default_factory=list)
    relationships: list = field(default_factory=list)
    schema_version: int = SCHEMA_VERSION
    log: list = field(default_factory=list)          # the operations applied since import (opencpm.ops)
    dropped: dict = field(default_factory=dict)      # table -> rows the file had that the document does not hold
    libraries: dict = field(default_factory=dict)    # library id -> the version adopted (opencpm.library)

    def projection(self) -> "Projection":
        return Projection.of(self)


@dataclass
class Projection:
    """The engine's input derived from a document, with the mapping between the engine's
    integer ids and the document's UUIDs."""
    tasks: list
    links: list
    options: cpm.Options
    calendars: dict
    default_calendar: object
    uuid_of: dict           # engine task id -> activity uuid
    id_of: dict             # activity uuid -> engine task id

    @staticmethod
    def of(doc: Document) -> "Projection":
        cals = {c.source.key: WorkCalendar(c.weekdays, c.exceptions) for c in doc.calendars}
        default = next((cals[c.source.key] for c in doc.calendars if c.default), None)
        # One mapping from rows to engine input (xer.engine_input): the document hands it
        # the rows it kept, so a second copy cannot drift from it.
        tasks, links, opts = xer.engine_input([a.fields for a in doc.activities],
                                              [r.fields for r in doc.relationships],
                                              doc.project.fields, doc.settings)
        uuid_of = {int(a.source.key): a.id for a in doc.activities}
        return Projection(tasks, links, opts, cals, default, uuid_of, {v: k for k, v in uuid_of.items()})

    def by_uuid(self, per_task: dict) -> dict:
        """A result keyed by engine task id, keyed by activity uuid instead."""
        return {self.uuid_of[k]: v for k, v in per_task.items() if k in self.uuid_of}


def from_tables(tables: dict, project_id: Optional[str] = None,
                new_id: Callable[[], str] = lambda: str(uuid.uuid4()), fmt: str = "xer",
                patterns: Optional[list] = None) -> Document:
    """The document for one project of a file's tables (the project with the most activities
    when none is named). `new_id` mints the UUIDs; tests pass a counter. A .xer keeps its
    calendar patterns in CALENDAR.clndr_data; P6 XML keeps them apart, and its reader's
    `PmxmlTables.calendars` goes in as `patterns`."""
    project = xer.pick_project(tables, project_id)
    pid = project["proj_id"]

    def src(table: str, key: str) -> Source:
        return Source(fmt, table, str(key))

    doc = Document(Project(new_id(), src("PROJECT", pid), project, project.get("proj_short_name", "")),
                   settings=next((r for r in tables.get("SCHEDOPTIONS", []) if r.get("proj_id") == pid), {}))
    cal_of = {}
    given = {c["clndr_id"]: c for c in patterns or []}
    for r in tables.get("CALENDAR", []):
        key = r.get("clndr_id", "")
        if key in given:
            weekdays, exceptions, default = given[key]["weekdays"], given[key]["exceptions"], bool(given[key]["default_flag"])
        else:
            weekdays, exceptions = xer.parse_calendar_data(r.get("clndr_data", ""))
            default = r.get("default_flag") == "Y"
        cal = Calendar(new_id(), src("CALENDAR", key), r, r.get("clndr_name", ""), weekdays, exceptions, default)
        doc.calendars.append(cal)
        cal_of[r.get("clndr_id", "")] = cal.id
    wbs_of = {}
    wbs_rows = [r for r in tables.get("PROJWBS", []) if r.get("proj_id") == pid]
    for r in wbs_rows:
        wbs_of[r.get("wbs_id", "")] = new_id()
    for r in wbs_rows:
        doc.wbs.append(Wbs(wbs_of[r.get("wbs_id", "")], src("PROJWBS", r.get("wbs_id", "")), r,
                           r.get("wbs_short_name", ""), r.get("wbs_name", ""), wbs_of.get(r.get("parent_wbs_id", ""))))
    act_of = {}
    for r in tables.get("TASK", []):
        if r.get("proj_id") != pid:
            continue
        a = Activity(new_id(), src("TASK", r["task_id"]), r, r.get("task_code", ""), r.get("task_name", ""),
                     wbs_of.get(r.get("wbs_id", "")), cal_of.get(r.get("clndr_id", "")))
        doc.activities.append(a)
        act_of[r["task_id"]] = a.id
    for r in tables.get("TASKPRED", []):
        # The same relationships the engine is given, cross-project ones included.
        if r.get("proj_id") != pid and r.get("pred_proj_id") != pid:
            continue
        lag = xer._hrs(r.get("lag_hr_cnt")) or 0.0
        doc.relationships.append(Relationship(
            new_id(), src("TASKPRED", r.get("task_pred_id", "")), r,
            act_of.get(r.get("pred_task_id", "")), act_of.get(r.get("task_id", "")), r.get("pred_type", ""), lag))
    held = {"CALENDAR", "PROJECT", "PROJWBS", "TASK", "SCHEDOPTIONS", "TASKPRED"}
    doc.dropped = {t: len(rows) for t, rows in tables.items() if t not in held and rows}
    # The six tables are held for one project: what belongs to the others is dropped too, and said.
    kept = {"PROJECT": 1, "PROJWBS": len(doc.wbs), "TASK": len(doc.activities),
            "SCHEDOPTIONS": 1 if doc.settings else 0, "TASKPRED": len(doc.relationships)}
    for t, n in kept.items():
        left = len(tables.get(t, [])) - n
        if left > 0:
            doc.dropped[f"{t} (other projects)"] = left
    return doc
