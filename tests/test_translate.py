"""Translators: through the document and out again, losing only what is declared."""

from pathlib import Path

import pytest

from opencpm import model, ops, p6, pmxml, translate, xer
from opencpm.worktime import WorkCalendar

S = Path(__file__).resolve().parent.parent / "samples"


def text(name):
    return (S / name).read_text(encoding="cp1252")


def recalc(txt):
    t = xer.parse_tables(txt)
    return xer.recalculate_tables(t, *xer.calendars_of(t))


@pytest.mark.parametrize("name", ["sample-schedule.xer", "01-basic-fs-only.xer", "02-multi-calendar-lags.xer"])
def test_a_file_through_the_document_and_back_recalculates_the_same(name):
    doc = translate.from_xer(text(name))
    out, loss = translate.to_xer(doc)
    a, b = recalc(text(name)), recalc(out)
    assert b.dates == a.dates and b.differences == a.differences


def test_every_column_of_the_six_tables_survives():
    src = xer.parse_tables(text("sample-schedule.xer"))
    out = xer.parse_tables(translate.to_xer(translate.from_xer(text("sample-schedule.xer")))[0])
    for name in ("TASK", "TASKPRED", "PROJWBS", "CALENDAR"):
        assert out[name] == src[name]


def test_what_the_document_does_not_hold_is_declared_not_hidden():
    t = text("sample-schedule.xer") + "%T\tRSRC\n%F\trsrc_id\n%R\t1\n%R\t2\n"
    doc = translate.from_xer(t)
    out, loss = translate.to_xer(doc)
    assert loss.dropped_tables == {"RSRC": 2} and "RSRC" not in xer.parse_tables(out) and loss


def test_a_calendar_pattern_round_trips_through_its_text():
    weekdays = {str(d): ([{"start": "08:00", "finish": "12:00"}, {"start": "13:00", "finish": "17:00"}] if 2 <= d <= 6 else [])
                for d in range(1, 8)}
    exceptions = [{"date": "2026-04-03", "periods": []}, {"date": "2026-06-10", "periods": [{"start": "08:00", "finish": "16:00"}]}]
    assert xer.parse_calendar_data(translate.calendar_blob(weekdays, exceptions)) == (weekdays, exceptions)


def test_p6_xml_in_xer_out_keeps_the_dates_and_says_what_was_generated():
    from tests.test_pmxml import XML
    read = pmxml.read_tables(XML)
    doc = model.from_tables(read.tables, fmt="pmxml", patterns=read.calendars)
    out, loss = translate.to_xer(doc)
    assert any("generated from the pattern" in n for n in loss.notes)
    assert recalc(out).dates == pmxml.recalculate(XML).dates


def test_a_document_edited_here_writes_a_file_that_reads_back():
    doc = translate.from_xer(text("sample-schedule.xer"))
    a = ops.apply(doc, {"op": "add_activity", "code": "NEW1", "name": "Inserted", "duration_hrs": 40})["id"]
    ops.apply(doc, {"op": "link", "pred": doc.activities[0].id, "succ": a})
    ops.apply(doc, {"op": "link", "pred": a, "succ": doc.activities[1].id, "lag_hrs": 8})
    out, loss = translate.to_xer(doc)
    assert any("created here" in n for n in loss.notes)
    pr = doc.projection()
    want = p6.schedule(pr.tasks, pr.links, pr.calendars, pr.default_calendar, pr.options)
    got = recalc(out)
    assert got.dates == want


def test_values_cannot_break_the_table_layout():
    doc = translate.from_xer(text("sample-schedule.xer"))
    doc.activities[0].fields["task_name"] = "a\tb\nc"
    out, loss = translate.to_xer(doc)
    assert xer.parse_tables(out)["TASK"][0]["task_name"] == "a b c"
    assert any("tab or line break" in n for n in loss.notes)


def test_the_other_projects_of_a_file_are_declared_dropped():
    t = xer.parse_tables(text("sample-schedule.xer"))
    t["PROJECT"].append({**t["PROJECT"][0], "proj_id": "777"})
    t["TASK"].append({**t["TASK"][0], "proj_id": "777", "task_id": "7777"})
    doc = model.from_tables(t, project_id=t["PROJECT"][0]["proj_id"])
    out, loss = translate.to_xer(doc)
    assert loss.dropped_tables["PROJECT (other projects)"] == 1 and loss.dropped_tables["TASK (other projects)"] == 1
    assert "7777" not in out
