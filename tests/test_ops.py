"""Operations: checked whole, logged as applied, replayable."""

import copy
import itertools
from pathlib import Path

import pytest

from opencpm import model, ops, p6, xer
from opencpm.ops import OpError

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"


def fresh():
    n = itertools.count(1)
    t = xer.parse_tables(SAMPLE.read_text(encoding="cp1252"))
    return model.from_tables(t, new_id=lambda: f"u{next(n)}")


def dates(doc):
    pr = doc.projection()
    return pr.by_uuid(p6.schedule(pr.tasks, pr.links, pr.calendars, pr.default_calendar, pr.options))


def test_an_added_activity_linked_in_moves_what_follows_it():
    doc = fresh()
    first, last = doc.activities[0], doc.activities[-1]
    before = dates(doc)
    a = ops.apply(doc, {"op": "add_activity", "code": "NEW1", "name": "Inserted", "duration_hrs": 80})["id"]
    ops.apply(doc, {"op": "link", "pred": first.id, "succ": a})
    ops.apply(doc, {"op": "link", "pred": a, "succ": last.id})
    after = dates(doc)
    assert a in after and after[a].es is not None
    assert after[last.id].es >= before[last.id].es


def test_replay_gives_the_same_document():
    base = fresh()
    doc = copy.deepcopy(base)
    a = ops.apply(doc, {"op": "add_activity", "code": "NEW1", "duration_hrs": 8})["id"]
    ops.apply(doc, {"op": "link", "pred": doc.activities[0].id, "succ": a, "lag_hrs": 4})
    ops.apply(doc, {"op": "set", "activity": doc.activities[1].id, "field": "task_name", "value": "Renamed"})
    ops.apply(doc, {"op": "set_setting", "field": "sched_float_type", "value": "FT_TF"})
    assert ops.replay(base, doc.log) == doc
    assert dates(ops.replay(base, doc.log)) == dates(doc)


def test_the_log_records_what_a_change_replaced():
    doc = fresh()
    a = doc.activities[0]
    old = a.fields["task_name"]
    rec = ops.apply(doc, {"op": "set", "activity": a.id, "field": "task_name", "value": "X"})
    assert rec["was"] == old and a.name == "X" and doc.log == [rec]


@pytest.mark.parametrize("op, message", [
    ({"op": "nope"}, "unknown operation"),
    ({"op": "set", "activity": "zz", "field": "task_name", "value": "x"}, "no such activity"),
    ({"op": "set", "field": "task_id", "value": "9"}, "no such activity"),
    ({"op": "add_activity", "code": "", "duration_hrs": 1}, "needs a code"),
    ({"op": "add_activity", "code": "A", "duration_hrs": -1}, "duration"),
    ({"op": "add_activity", "code": "A", "duration_hrs": 1, "wbs": "zz"}, "no such WBS"),
])
def test_refusals_are_named(op, message):
    doc = fresh()
    snapshot = copy.deepcopy(doc)
    with pytest.raises(OpError, match=message):
        ops.apply(doc, op)
    assert doc == snapshot


def test_fixed_fields_and_tabs_are_refused():
    doc = fresh()
    a = doc.activities[0].id
    with pytest.raises(OpError, match="ties the activity"):
        ops.apply(doc, {"op": "set", "activity": a, "field": "task_id", "value": "9"})
    with pytest.raises(OpError, match="tabs"):
        ops.apply(doc, {"op": "set", "activity": a, "field": "task_name", "value": "a\tb"})
    assert doc.log == []


def test_links_that_cannot_stand_are_refused():
    doc = fresh()
    r = doc.relationships[0]
    with pytest.raises(OpError, match="already linked"):
        ops.apply(doc, {"op": "link", "pred": r.pred, "succ": r.succ})
    with pytest.raises(OpError, match="logic loop"):
        ops.apply(doc, {"op": "link", "pred": r.succ, "succ": r.pred})
    with pytest.raises(OpError, match="itself"):
        ops.apply(doc, {"op": "link", "pred": r.pred, "succ": r.pred})
    with pytest.raises(OpError, match="unknown relationship type"):
        ops.apply(doc, {"op": "link", "pred": r.pred, "succ": doc.activities[-1].id, "type": "FS"})


def test_deleting_an_activity_takes_its_links_with_it():
    doc = fresh()
    r = doc.relationships[0]
    ops.apply(doc, {"op": "delete_activity", "activity": r.pred})
    assert all(r.pred not in (x.pred, x.succ) for x in doc.relationships)
    ops.apply(doc, {"op": "unlink", "relationship": doc.relationships[0].id})


def test_a_new_activity_never_takes_the_id_a_predecessor_in_another_project_has():
    doc = fresh()
    top = max(int(a.source.key) for a in doc.activities)
    doc.relationships.append(model.Relationship("x1", model.Source("xer", "TASKPRED", "9999"),
        {"task_pred_id": "9999", "task_id": doc.activities[0].source.key, "pred_task_id": str(top + 1),
         "proj_id": doc.project.fields["proj_id"], "pred_proj_id": "other", "pred_type": "PR_FS", "lag_hr_cnt": "0"},
        None, doc.activities[0].id, "PR_FS", 0.0))
    a = ops.apply(doc, {"op": "add_activity", "code": "NEW", "duration_hrs": 8})["id"]
    new = next(x for x in doc.activities if x.id == a)
    assert int(new.source.key) == top + 2


def test_the_first_setting_of_a_file_without_options_keeps_its_progress_mode_and_its_project():
    t = xer.parse_tables(SAMPLE.read_text(encoding="cp1252"))
    t["SCHEDOPTIONS"] = []
    doc = model.from_tables(t)
    assert doc.projection().options.progress_mode == "retained"
    ops.apply(doc, {"op": "set_setting", "field": "sched_float_type", "value": "FT_TF"})
    assert doc.projection().options.progress_mode == "retained"
    assert doc.settings["proj_id"] == doc.project.fields["proj_id"]
    # and the setting survives the file: written, read back
    from opencpm import translate
    back = translate.from_xer(translate.to_xer(doc)[0])
    assert back.settings["sched_float_type"] == "FT_TF" and back.projection().options.progress_mode == "retained"


def test_a_new_activity_can_be_given_a_constraint_and_actual_dates():
    doc = fresh()
    a = ops.apply(doc, {"op": "add_activity", "code": "NEW", "duration_hrs": 8})["id"]
    ops.apply(doc, {"op": "set", "activity": a, "field": "cstr_type", "value": "CS_MSO"})
    ops.apply(doc, {"op": "set", "activity": a, "field": "cstr_date", "value": "2026-02-02 08:00"})
    task = next(t for t in doc.projection().tasks if doc.projection().uuid_of[t.id] == a)
    assert task.cstr_type == "CS_MSO" and str(task.cstr_date) == "2026-02-02 08:00:00"
    with pytest.raises(OpError, match="no field"):
        ops.apply(doc, {"op": "set", "activity": a, "field": "made_up", "value": "x"})


def test_the_log_does_not_follow_a_dict_the_caller_reuses():
    base = fresh()
    doc = copy.deepcopy(base)
    a, b = doc.activities[2].id, doc.activities[3].id
    op = {"op": "delete_activity", "activity": a}
    ops.apply(doc, op)
    op["activity"] = b
    ops.apply(doc, op)
    assert [x["activity"] for x in doc.log] == [a, b]
    assert ops.replay(base, doc.log) == doc
