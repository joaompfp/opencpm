"""The document written as MSPDI: what is written, and what the loss says is not."""

import itertools
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from opencpm import model, ops, translate_mspdi, xer

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"
NS = {"m": "http://schemas.microsoft.com/project"}


def fresh():
    n = itertools.count(1)
    return model.from_tables(xer.parse_tables(SAMPLE.read_text(encoding="cp1252")), new_id=lambda: f"u{next(n)}")


def written(doc):
    xml, loss = translate_mspdi.to_mspdi(doc)
    return ET.fromstring(xml), xml, loss


def tasks(root):
    return root.findall("m:Tasks/m:Task", NS)


def text(el, tag):
    return el.findtext(f"m:{tag}", namespaces=NS)


def test_every_activity_wbs_element_and_link_is_written():
    doc = fresh()
    root, xml, _ = written(doc)
    assert xml.startswith("<?xml") and root.tag.endswith("Project")
    ts = tasks(root)
    summaries = [t for t in ts if text(t, "Summary") == "1"]
    leaves = [t for t in ts if text(t, "Summary") == "0"]
    assert len(leaves) == len(doc.activities) and len(summaries) == len(doc.wbs) + 1      # + Project's own task 0
    assert sum(len(t.findall("m:PredecessorLink", NS)) for t in ts) == len(doc.relationships)
    assert sorted(text(t, "UID") for t in ts) == sorted({text(t, "UID") for t in ts})      # unique uids


def test_links_carry_type_and_lag_in_tenths_of_a_minute():
    doc = fresh()
    a, b = doc.activities[0], doc.activities[1]
    for r in list(doc.relationships):
        if r.pred in (a.id, b.id) and r.succ in (a.id, b.id):
            doc.relationships.remove(r)
    ops.apply(doc, {"op": "link", "pred": a.id, "succ": b.id, "type": "PR_SS", "lag_hrs": 16})
    root, _, _ = written(doc)
    link = next(l for t in tasks(root) for l in t.findall("m:PredecessorLink", NS)
                if text(l, "Type") == "3" and text(l, "LinkLag") == str(16 * 60 * 10))
    assert link is not None


def test_no_calculated_dates_are_written_and_the_loss_says_why():
    root, xml, loss = written(fresh())
    assert not [t for t in tasks(root) if t.find("m:Start", NS) is not None or t.find("m:Finish", NS) is not None]
    assert any("calculates them when it opens the file" in n and "not been opened in Microsoft Project" in n for n in loss.notes)


def test_calendars_exceptions_and_the_data_date_are_written():
    doc = fresh()
    cal = next(c for c in doc.calendars if c.default)
    ops.apply(doc, {"op": "add_exception", "calendar": cal.id, "date": "2026-12-25"})
    root, _, loss = written(doc)
    c = root.find("m:Calendars/m:Calendar", NS)
    days = {text(d, "DayType"): d for d in c.findall("m:WeekDays/m:WeekDay", NS)}
    assert text(days["1"], "DayWorking") == "0" and text(days["2"], "DayWorking") == "1"
    assert text(days["2"].find("m:WorkingTimes/m:WorkingTime", NS), "FromTime") == "08:00:00"
    holiday = days["0"]
    assert text(holiday.find("m:TimePeriod", NS), "FromDate").startswith("2026-12-25") and text(holiday, "DayWorking") == "0"
    assert text(root, "StatusDate") == "2026-03-02T08:00:00"
    assert text(root, "MinutesPerDay") == "480" and text(root, "CalendarUID") == text(c, "UID")
    assert any("single days" in n for n in loss.notes)


def test_constraints_actuals_and_percent_are_written_and_mandatory_ones_are_reported():
    doc = fresh()
    a = next(x for x in doc.activities if x.fields["status_code"] == "TK_NotStart")
    ops.apply(doc, {"op": "set_constraint", "activity": a.id, "type": "CS_MANDSTART", "date": "2099-01-04 08:00"})
    b = next(x for x in doc.activities if x.fields["status_code"] == "TK_Active")
    ops.apply(doc, {"op": "set_constraint", "activity": b.id, "type": "CS_ALAP"})
    root, _, loss = written(doc)
    by_name = {text(t, "Name"): t for t in tasks(root) if text(t, "Summary") == "0"}
    ta = next(t for n, t in by_name.items() if n.startswith(a.code))
    assert text(ta, "ConstraintType") == "2" and text(ta, "ConstraintDate") == "2099-01-04T08:00:00"
    tb = next(t for n, t in by_name.items() if n.startswith(b.code))
    assert text(tb, "ConstraintType") == "1" and text(tb, "ActualStart") and 0 < int(text(tb, "PercentComplete")) < 100
    done = next(x for x in doc.activities if x.fields["status_code"] == "TK_Complete")
    td = next(t for n, t in by_name.items() if n.startswith(done.code))
    assert text(td, "PercentComplete") == "100" and text(td, "ActualFinish")
    assert any("mandatory constraint" in n and a.code in n for n in loss.notes)


def test_what_is_dropped_and_what_is_outside_the_project_is_said():
    doc = fresh()
    doc.dropped = {"RSRC": 3}
    doc.relationships[0].pred = None          # a predecessor in another project
    _, _, loss = written(doc)
    assert loss.dropped_tables == {"RSRC": 3}
    assert any("outside this project are not written" in n for n in loss.notes)


def test_the_same_document_writes_the_same_bytes():
    assert translate_mspdi.to_mspdi(fresh())[0] == translate_mspdi.to_mspdi(fresh())[0]


def test_a_document_with_no_wbs_and_no_calendar_still_writes():
    doc = fresh()
    doc.wbs.clear()
    for a in doc.activities:
        a.wbs = None
    root, _, _ = written(doc)
    assert len([t for t in tasks(root) if text(t, "Summary") == "0"]) == len(doc.activities)
    doc.calendars.clear()
    for a in doc.activities:
        a.calendar = None
    written(doc)


def test_the_duration_written_is_the_work_the_document_schedules():
    doc = fresh()
    a = next(x for x in doc.activities if x.fields["status_code"] == "TK_NotStart")
    ops.apply(doc, {"op": "set", "activity": a.id, "field": "remain_drtn_hr_cnt", "value": "160"})
    root, _, _ = written(doc)
    t = next(t for t in tasks(root) if (text(t, "Name") or "").startswith(a.code + " "))
    assert text(t, "Duration") == "PT160H0M0S" and text(t, "RemainingDuration") == "PT160H0M0S"


def test_started_work_keeps_remaining_beside_the_duration_and_never_goes_out_of_bounds():
    doc = fresh()
    a = next(x for x in doc.activities if x.fields["status_code"] == "TK_Active")
    for target, remain, pct in (("40", "80", "0"), ("1000", "1", "99"), ("40", "10", "75")):
        a.fields["target_drtn_hr_cnt"], a.fields["remain_drtn_hr_cnt"] = target, remain
        root, _, loss = written(doc)
        t = next(t for t in tasks(root) if (text(t, "Name") or "").startswith(a.code))
        assert text(t, "PercentComplete") == pct and text(t, "RemainingDuration") == f"PT{remain}H0M0S"
        assert (target, remain) != ("40", "80") or any("more work remaining" in n for n in loss.notes)


def test_no_two_tasks_share_an_outline_number_even_with_activities_beside_child_wbs():
    doc = fresh()
    root_wbs = next(w for w in doc.wbs if w.parent is None)
    for a in doc.activities[:3]:
        ops.apply(doc, {"op": "move_activity", "activity": a.id, "wbs": root_wbs.id})
    ops.apply(doc, {"op": "set", "activity": doc.activities[5].id, "field": "task_name", "value": "x"})
    root, _, _ = written(doc)
    numbers = [text(t, "OutlineNumber") for t in tasks(root)]
    assert len(numbers) == len(set(numbers))
    loose = fresh()
    for a in loose.activities[:2]:
        a.wbs = None
    r2, _, _ = written(loose)
    n2 = [text(t, "OutlineNumber") for t in tasks(r2)]
    assert len(n2) == len(set(n2))


def test_every_element_written_follows_the_schema_sequence():
    doc = fresh()
    cal = next(c for c in doc.calendars if c.default)
    ops.apply(doc, {"op": "add_exception", "calendar": cal.id, "date": "2026-12-25"})
    ops.apply(doc, {"op": "add_exception", "calendar": cal.id, "date": "2026-12-26",
                    "periods": [{"start": "08:00", "finish": "12:00"}]})
    a = next(x for x in doc.activities if x.fields["status_code"] == "TK_Active")
    ops.apply(doc, {"op": "set_constraint", "activity": a.id, "type": "CS_MEOB", "date": "2099-01-04 08:00"})
    root, _, _ = written(doc)
    checked = 0
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in translate_mspdi.ORDER:
            names = [c.tag.rsplit("}", 1)[-1] for c in el]
            rank = [translate_mspdi.ORDER[tag].index(n) for n in names]
            assert rank == sorted(rank), (tag, names)
            assert all(n in translate_mspdi.ORDER[tag] for n in names), (tag, names)   # nothing written is outside the list
            checked += 1
    assert checked > 50


def test_a_secondary_constraint_alone_is_written_and_a_second_one_is_reported():
    doc = fresh()
    a = next(x for x in doc.activities if x.fields["status_code"] == "TK_NotStart")
    a.fields["cstr_type"], a.fields["cstr_date"] = "", ""
    a.fields["cstr_type2"], a.fields["cstr_date2"] = "CS_MSOA", "2027-01-04 08:00"
    root, _, loss = written(doc)
    t = next(t for t in tasks(root) if (text(t, "Name") or "").startswith(a.code + " "))
    assert text(t, "ConstraintType") == "4" and text(t, "ConstraintDate") == "2027-01-04T08:00:00"
    a.fields["cstr_type"], a.fields["cstr_date"] = "CS_MEOB", "2028-01-04 08:00"
    root, _, loss = written(doc)
    assert any("holds one" in n and a.code in n for n in loss.notes)
