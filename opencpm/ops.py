"""
Operations on a document: the only way an edit happens, and the log of what happened.

Every operation is a dict with an "op" name. `apply` checks the whole operation first and
changes nothing when it is refused (OpError names why); when it succeeds the operation is
appended to `doc.log` exactly as applied, with the ids it minted and, for a change, the value
it replaced. Replaying a log onto the document it started from gives the same document.

    ops.apply(doc, {"op": "add_activity", "code": "A100", "name": "Pour slab", "duration_hrs": 40})
    ops.apply(doc, {"op": "link", "pred": a, "succ": b, "type": "PR_FS", "lag_hrs": 0})
    ops.apply(doc, {"op": "set", "activity": a, "field": "remain_drtn_hr_cnt", "value": "80"})
    doc2 = ops.replay(base, doc.log)       # == doc
"""

import copy
import uuid
from typing import Callable, Optional

from opencpm import model
from opencpm.core import LogicLoop  # noqa: F401  (re-exported: the loop a link would close is refused with it)

LINK_TYPES = ("PR_FS", "PR_SS", "PR_FF", "PR_SF")
# What names an object in the file or ties it to the project: edited through its own operation or not at all.
FIXED_FIELDS = {"task_id", "proj_id", "task_pred_id", "pred_task_id", "pred_proj_id", "wbs_id", "clndr_id"}
# What the document keeps beside the row, so an edit to the row must reach it too.
# What a row may gain with `set` though the activity was created without it: the columns the engine and the
# progress edits read.
OPTIONAL_FIELDS = {"act_start_date", "act_end_date", "cstr_type", "cstr_date", "cstr_type2", "cstr_date2",
                   "expect_end_date", "suspend_date", "resume_date", "phys_complete_pct", "complete_pct_type",
                   "restart_date", "reend_date"}
MIRRORED = {"task_code": "code", "task_name": "name"}


class OpError(ValueError):
    """The operation is refused; the document is as it was."""


def _activity(doc, uid):
    a = next((a for a in doc.activities if a.id == uid), None)
    if a is None:
        raise OpError(f"no such activity: {uid}")
    return a


def _next_key(objs) -> str:
    keys = [int(o.source.key) for o in objs if o.source.key.isdigit()]
    return str(max(keys, default=0) + 1)


def _next_task_key(doc) -> str:
    """A task id no row of the document uses: an activity's, or one a relationship names (a
    predecessor in another project has an id here that no activity carries)."""
    keys = [int(a.source.key) for a in doc.activities if a.source.key.isdigit()]
    for r in doc.relationships:
        keys += [int(r.fields[f]) for f in ("task_id", "pred_task_id") if str(r.fields.get(f, "")).isdigit()]
    return str(max(keys, default=0) + 1)


def _reaches(doc, start, goal) -> bool:
    nxt: dict = {}
    for r in doc.relationships:
        if r.pred and r.succ:
            nxt.setdefault(r.pred, []).append(r.succ)
    seen, todo = set(), [start]
    while todo:
        n = todo.pop()
        if n == goal:
            return True
        if n not in seen:
            seen.add(n)
            todo.extend(nxt.get(n, []))
    return False


def _set(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    f = op.get("field")
    if f in FIXED_FIELDS:
        raise OpError(f"{f} is not edited with set: it ties the activity to the file")
    if not isinstance(f, str) or (f not in a.fields and f not in OPTIONAL_FIELDS):
        raise OpError(f"the activity has no field {f!r}")
    value = op.get("value")
    if not isinstance(value, str) or "\t" in value or "\n" in value:
        raise OpError("a value is text without tabs or line breaks")
    was = a.fields.get(f)
    a.fields[f] = value
    if f in MIRRORED:
        setattr(a, MIRRORED[f], value)
    return {**op, "was": was}


def _add_activity(doc, op, new_id):
    code, name = op.get("code"), op.get("name", "")
    if not code or not isinstance(code, str):
        raise OpError("an activity needs a code")
    hrs = op.get("duration_hrs")
    if not isinstance(hrs, (int, float)) or hrs < 0:
        raise OpError("an activity needs a duration in hours, zero or more")
    wbs = next((w for w in doc.wbs if w.id == op.get("wbs")), None) if op.get("wbs") else (doc.wbs[0] if doc.wbs else None)
    if op.get("wbs") and wbs is None:
        raise OpError(f"no such WBS element: {op['wbs']}")
    cal = next((c for c in doc.calendars if c.id == op.get("calendar")), None) if op.get("calendar") else \
        next((c for c in doc.calendars if c.default), None)
    if op.get("calendar") and cal is None:
        raise OpError(f"no such calendar: {op['calendar']}")
    uid = op.get("id") or new_id()
    if any(o.id == uid for o in doc.activities):
        raise OpError(f"id already in use: {uid}")
    key = _next_task_key(doc)
    row = {"task_id": key, "proj_id": doc.project.fields["proj_id"], "task_type": "TT_Task",
           "status_code": "TK_NotStart", "task_code": code, "task_name": name,
           "wbs_id": wbs.source.key if wbs else "", "clndr_id": cal.source.key if cal else "",
           "target_drtn_hr_cnt": f"{hrs:g}", "remain_drtn_hr_cnt": f"{hrs:g}"}
    doc.activities.append(model.Activity(uid, model.Source("native", "TASK", key), row, code, name,
                                         wbs.id if wbs else None, cal.id if cal else None))
    return {**op, "id": uid}


def _delete_activity(doc, op, new_id):
    a = _activity(doc, op.get("activity"))
    doc.activities.remove(a)
    doc.relationships[:] = [r for r in doc.relationships if a.id not in (r.pred, r.succ)]
    return op


def _link(doc, op, new_id):
    pred, succ = _activity(doc, op.get("pred")), _activity(doc, op.get("succ"))
    kind = op.get("type", "PR_FS")
    if kind not in LINK_TYPES:
        raise OpError(f"unknown relationship type {kind!r}")
    lag = op.get("lag_hrs", 0)
    if not isinstance(lag, (int, float)):
        raise OpError("a lag is a number of hours")
    if pred.id == succ.id:
        raise OpError("an activity cannot precede itself")
    if any(r.pred == pred.id and r.succ == succ.id for r in doc.relationships):
        raise OpError("these two activities are already linked")
    if _reaches(doc, succ.id, pred.id):
        raise OpError(f"this link would close a logic loop through {succ.code or succ.id}")
    uid = op.get("id") or new_id()
    if any(r.id == uid for r in doc.relationships):
        raise OpError(f"id already in use: {uid}")
    key = _next_key(doc.relationships)
    pid = doc.project.fields["proj_id"]
    row = {"task_pred_id": key, "task_id": succ.source.key, "pred_task_id": pred.source.key, "proj_id": pid,
           "pred_proj_id": pid, "pred_type": kind, "lag_hr_cnt": f"{lag:g}"}
    doc.relationships.append(model.Relationship(uid, model.Source("native", "TASKPRED", key), row,
                                                pred.id, succ.id, kind, float(lag)))
    return {**op, "id": uid, "type": kind, "lag_hrs": lag}


def _unlink(doc, op, new_id):
    r = next((r for r in doc.relationships if r.id == op.get("relationship")), None)
    if r is None:
        raise OpError(f"no such relationship: {op.get('relationship')}")
    doc.relationships.remove(r)
    return op


def _set_setting(doc, op, new_id):
    f, value = op.get("field"), op.get("value")
    if not isinstance(f, str) or not isinstance(value, str) or "\t" in value or "\n" in value:
        raise OpError("a setting is a field name and a text value")
    recorded = dict(op)
    if not doc.settings:
        # A file with no SCHEDOPTIONS row is scheduled under the engine's defaults, and a row
        # that exists says otherwise (an empty one means Actual Dates). The row this creates
        # belongs to the project and keeps the default the file had, so an unrelated setting
        # does not change how in-progress work is scheduled.
        doc.settings = {"proj_id": doc.project.fields["proj_id"], "sched_retained_logic": "Y"}
        recorded["created_row"] = dict(doc.settings)
    recorded["was"] = doc.settings.get(f)
    doc.settings[f] = value
    return recorded


OPERATIONS: dict[str, Callable] = {
    "set": _set, "add_activity": _add_activity, "delete_activity": _delete_activity,
    "link": _link, "unlink": _unlink, "set_setting": _set_setting,
}


def apply(doc: model.Document, op: dict, new_id: Callable[[], str] = lambda: str(uuid.uuid4())) -> dict:
    """Apply one operation, log it as applied and return that record. Refused with OpError,
    the document is unchanged: each operation checks everything before it changes anything."""
    fn = OPERATIONS.get(op.get("op") if isinstance(op, dict) else None)
    if fn is None:
        raise OpError(f"unknown operation {op.get('op') if isinstance(op, dict) else op!r}")
    recorded = copy.deepcopy(fn(doc, op, new_id))   # every operation checks everything before it changes anything
    doc.log.append(recorded)                         # a copy: the caller may reuse its dict for the next one
    return copy.deepcopy(recorded)


def replay(base: model.Document, log: list) -> model.Document:
    """A copy of `base` with every operation of `log` applied in order."""
    doc = copy.deepcopy(base)
    for op in log:
        apply(doc, op)
    return doc
