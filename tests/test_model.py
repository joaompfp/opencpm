"""The native document: identity of its own, and the engine's input derived from it."""

import itertools
from pathlib import Path

import pytest

from opencpm import model, p6, pmxml, xer

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def tables_of(name):
    return xer.parse_tables((SAMPLES / name).read_text(encoding="cp1252"))


def counter():
    n = itertools.count(1)
    return lambda: f"u{next(n)}"


def test_every_object_has_its_own_identity():
    doc = model.from_tables(tables_of("sample-schedule.xer"))
    ids = [doc.project.id] + [o.id for o in doc.calendars + doc.wbs + doc.activities + doc.relationships]
    assert len(ids) == len(set(ids)) and doc.activities


def test_the_files_own_keys_are_kept_as_provenance_not_as_identity():
    doc = model.from_tables(tables_of("sample-schedule.xer"), new_id=counter())
    a = doc.activities[0]
    assert a.source == model.Source("xer", "TASK", a.fields["task_id"]) and a.id != a.source.key
    assert a.fields["task_code"] == a.code


def test_a_repeated_code_is_two_activities():
    t = tables_of("sample-schedule.xer")
    t["TASK"][1] = {**t["TASK"][1], "task_code": t["TASK"][0]["task_code"]}
    doc = model.from_tables(t)
    same = [a for a in doc.activities if a.code == t["TASK"][0]["task_code"]]
    assert len(same) == 2 and same[0].id != same[1].id


def test_relationships_and_wbs_point_at_uuids():
    doc = model.from_tables(tables_of("sample-schedule.xer"))
    acts = {a.id for a in doc.activities}
    assert all(r.pred in acts and r.succ in acts for r in doc.relationships)
    wbs = {w.id for w in doc.wbs}
    assert all(a.wbs in wbs for a in doc.activities if a.wbs)
    assert all(w.parent in wbs for w in doc.wbs if w.parent)


def test_a_predecessor_in_another_project_has_no_uuid_but_keeps_its_row():
    t = tables_of("sample-schedule.xer")
    row = dict(t["TASKPRED"][0], pred_task_id="999999", pred_proj_id="other")
    t["TASKPRED"][0] = row
    doc = model.from_tables(t)
    r = doc.relationships[0]
    assert r.pred is None and r.fields["pred_task_id"] == "999999"


@pytest.mark.parametrize("name", ["sample-schedule.xer", "01-basic-fs-only.xer", "02-multi-calendar-lags.xer",
                                  "03-all-rel-types-10h-cal.xer"])
def test_the_engine_gives_the_same_answer_from_the_document(name):
    """The projection is the same input the file gives: dates identical, activity by activity."""
    t = tables_of(name)
    direct = xer.recalculate_tables(t, *xer.calendars_of(t))
    doc = model.from_tables(t, project_id=direct.project_id)
    proj = doc.projection()
    dates = p6.schedule(proj.tasks, proj.links, proj.calendars, proj.default_calendar, proj.options)
    assert dates == direct.dates
    by_uuid = proj.by_uuid(dates)
    assert len(by_uuid) == len(dates)
    assert {proj.id_of[u] for u in by_uuid} == set(dates)


def test_an_unknown_project_is_refused():
    with pytest.raises(ValueError):
        model.from_tables(tables_of("sample-schedule.xer"), project_id="no-such-project")


def test_p6_xml_calendars_survive_into_the_document():
    """P6 XML has no clndr_data: its patterns come from the reader, and a document built
    without them would make every calendar non-working."""
    from tests.test_pmxml import XML
    read = pmxml.read_tables(XML)
    proj = model.from_tables(read.tables, fmt="pmxml", patterns=read.calendars).projection()
    dates = p6.schedule(proj.tasks, proj.links, proj.calendars, proj.default_calendar, proj.options)
    assert dates == pmxml.recalculate(XML).dates
    assert str(dates[101].es) == "2026-03-04 08:00:00"
