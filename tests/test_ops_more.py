"""Progress, constraint, WBS and calendar operations; lineage; libraries; CSV."""

import copy
import itertools
from pathlib import Path

import pytest

from opencpm import lineage, library, model, ops, p6, store, translate, translate_csv, xer
from opencpm.ops import OpError

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"


def fresh():
    n = itertools.count(1)
    return model.from_tables(xer.parse_tables(SAMPLE.read_text(encoding="cp1252")), new_id=lambda: f"u{next(n)}")


def dates(doc):
    pr = doc.projection()
    return pr.by_uuid(p6.schedule(pr.tasks, pr.links, pr.calendars, pr.default_calendar, pr.options))


def not_started(doc):
    return next(a for a in doc.activities if a.fields["status_code"] == "TK_NotStart")


# ── progress ─────────────────────────────────────────────────────────────────

def test_an_actual_start_puts_the_work_in_progress_and_is_undone_by_its_record():
    doc = fresh()
    a = not_started(doc)
    dd = doc.project.fields["last_recalc_date"]
    rec = ops.apply(doc, {"op": "set_actual_start", "activity": a.id, "date": dd})
    assert a.fields["status_code"] == "TK_Active" and a.fields["act_start_date"] == dd
    assert rec["was"]["status_code"] == "TK_NotStart"


def test_an_actual_date_after_the_data_date_is_refused_and_changes_nothing():
    doc = fresh()
    a = not_started(doc)
    before = copy.deepcopy(doc)
    with pytest.raises(OpError, match="after the data date"):
        ops.apply(doc, {"op": "set_actual_start", "activity": a.id, "date": "2099-01-01 08:00"})
    assert doc == before


def test_finishing_needs_a_start_and_sets_the_rest_of_the_row():
    doc = fresh()
    a = not_started(doc)
    dd = doc.project.fields["last_recalc_date"]
    with pytest.raises(OpError, match="no actual start"):
        ops.apply(doc, {"op": "set_actual_finish", "activity": a.id, "date": dd})
    ops.apply(doc, {"op": "set_actual_finish", "activity": a.id, "date": dd, "start": dd})
    assert a.fields["status_code"] == "TK_Complete" and a.fields["remain_drtn_hr_cnt"] == "0"


def test_percent_complete_rules():
    doc = fresh()
    a = not_started(doc)
    with pytest.raises(OpError, match="no actual start"):
        ops.apply(doc, {"op": "set_percent_complete", "activity": a.id, "pct": 50})
    ops.apply(doc, {"op": "set_actual_start", "activity": a.id, "date": doc.project.fields["last_recalc_date"]})
    for bad in (0, 100, "x"):
        with pytest.raises(OpError):
            ops.apply(doc, {"op": "set_percent_complete", "activity": a.id, "pct": bad})
    a.fields["complete_pct_type"] = "CP_Drtn"
    a.fields["target_drtn_hr_cnt"] = "80"
    ops.apply(doc, {"op": "set_percent_complete", "activity": a.id, "pct": 25})
    assert a.fields["remain_drtn_hr_cnt"] == "60"
    a.fields["complete_pct_type"] = "CP_Units"
    with pytest.raises(OpError, match="by units"):
        ops.apply(doc, {"op": "set_percent_complete", "activity": a.id, "pct": 30})


def test_the_data_date_cannot_move_before_an_actual_date():
    doc = fresh()
    latest = max(a.fields["act_start_date"] for a in doc.activities if a.fields.get("act_start_date"))
    with pytest.raises(OpError, match="cannot be in the future"):
        ops.apply(doc, {"op": "set_data_date", "date": "1990-01-01 08:00"})
    assert latest


def test_a_constraint_moves_the_dates_and_a_bad_one_is_named():
    doc = fresh()
    a = not_started(doc)
    base = dates(doc)[a.id].es
    ops.apply(doc, {"op": "set_constraint", "activity": a.id, "type": "cs_msoa", "date": "2099-01-04 08:00"})
    assert a.fields["cstr_type"] == "CS_MSOA" and dates(doc)[a.id].es > base
    for op, msg in (({"type": "CS_XX", "date": "2099-01-04 08:00"}, "unknown constraint"),
                    ({"type": "CS_MSO"}, "needs a date"), ({"type": "CS_ALAP", "date": "2099-01-04 08:00"}, "takes no date"),
                    ({"type": "CS_MSO", "date": "2099-01-04"}, "YYYY-MM-DD HH:MM")):
        with pytest.raises(OpError, match=msg):
            ops.apply(doc, {"op": "set_constraint", "activity": a.id, **op})


def test_a_start_constraint_on_started_work_is_recorded_as_ignored_by_p6():
    doc = fresh()
    a = next(a for a in doc.activities if a.fields["status_code"] == "TK_Active")
    rec = ops.apply(doc, {"op": "set_constraint", "activity": a.id, "type": "CS_MSO", "date": "2020-01-01 08:00"})
    assert rec["ignored_by_p6"] is True


# ── structure ────────────────────────────────────────────────────────────────

def test_wbs_and_moving_an_activity_under_it():
    doc = fresh()
    w = ops.apply(doc, {"op": "add_wbs", "code": "NEW", "name": "New area", "parent": doc.wbs[0].id})["id"]
    a = doc.activities[0]
    ops.apply(doc, {"op": "move_activity", "activity": a.id, "wbs": w})
    assert a.wbs == w and a.fields["wbs_id"] == next(x for x in doc.wbs if x.id == w).source.key
    with pytest.raises(OpError, match="already exists"):
        ops.apply(doc, {"op": "add_wbs", "code": "NEW", "parent": doc.wbs[0].id})
    with pytest.raises(OpError, match="no such WBS"):
        ops.apply(doc, {"op": "move_activity", "activity": a.id, "wbs": "zz"})


def test_a_calendar_exception_changes_the_dates_and_the_written_text():
    doc = fresh()
    cal = next(c for c in doc.calendars if c.default)
    base = dates(doc)
    # Every working day of the first fortnight after the data date becomes a holiday.
    import datetime as dt
    dd = dt.date.fromisoformat(doc.project.fields["last_recalc_date"][:10])
    for i in range(1, 15):
        ops.apply(doc, {"op": "add_exception", "calendar": cal.id, "date": (dd + dt.timedelta(days=i)).isoformat()})
    assert dates(doc) != base
    text, loss = translate.to_xer(doc)
    assert any("had no stored text" in n for n in loss.notes)
    back = translate.from_xer(text)
    c2 = next(c for c in back.calendars if c.default)
    assert c2.exceptions == cal.exceptions and c2.weekdays == cal.weekdays


def test_calendar_edits_are_checked():
    doc = fresh()
    cal = doc.calendars[0]
    for op, msg in (({"op": "add_exception", "date": "soon"}, "YYYY-MM-DD"),
                    ({"op": "add_exception", "date": "2030-01-01", "periods": [{"start": "09:00", "finish": "08:00"}]}, "finish after"),
                    ({"op": "add_exception", "date": "2030-01-01", "periods": [{"start": "08:00", "finish": "12:00"}, {"start": "11:00", "finish": "13:00"}]}, "overlap"),
                    ({"op": "remove_exception", "date": "2030-01-01"}, "no exception"),
                    ({"op": "set_weekday", "weekday": "9", "periods": []}, r"1 \(Sunday\)"),
                    ({"op": "set_weekday", "weekday": "2", "periods": [{"start": "8", "finish": "12:00"}]}, "HH:MM")):
        with pytest.raises(OpError, match=msg):
            ops.apply(doc, {**op, "calendar": cal.id})
    with pytest.raises(OpError, match="no such calendar"):
        ops.apply(doc, {"op": "set_weekday", "calendar": "zz", "weekday": "2", "periods": []})


def test_every_new_operation_replays_to_the_same_document():
    base = fresh()
    doc = copy.deepcopy(base)
    a = not_started(doc)
    cal = doc.calendars[0]
    w = ops.apply(doc, {"op": "add_wbs", "code": "NEW"})["id"]
    ops.apply(doc, {"op": "move_activity", "activity": a.id, "wbs": w})
    ops.apply(doc, {"op": "set_constraint", "activity": a.id, "type": "CS_MSOA", "date": "2099-01-04 08:00"})
    ops.apply(doc, {"op": "set_actual_start", "activity": a.id, "date": doc.project.fields["last_recalc_date"]})
    ops.apply(doc, {"op": "set_percent_complete", "activity": a.id, "pct": 40})
    ops.apply(doc, {"op": "add_exception", "calendar": cal.id, "date": "2031-05-05"})
    ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "7", "periods": [{"start": "08:00", "finish": "12:00"}]})
    ops.apply(doc, {"op": "remove_exception", "calendar": cal.id, "date": "2031-05-05"})
    assert ops.replay(base, doc.log) == doc
    assert store.loads(store.dumps(doc)) == doc


# ── lineage ──────────────────────────────────────────────────────────────────

def test_the_difference_between_two_states_is_by_identity():
    base = fresh()
    doc = copy.deepcopy(base)
    a = doc.activities[0]
    ops.apply(doc, {"op": "set", "activity": a.id, "field": "task_name", "value": "Renamed"})
    new = ops.apply(doc, {"op": "add_activity", "code": "NEW1", "duration_hrs": 8})["id"]
    link = ops.apply(doc, {"op": "link", "pred": a.id, "succ": new})["id"]
    gone = doc.activities[-2]
    ops.apply(doc, {"op": "delete_activity", "activity": gone.id})
    ops.apply(doc, {"op": "set_setting", "field": "sched_float_type", "value": "FT_TF"})
    d = lineage.diff(base, doc)
    assert d.added["activities"] == [new] and d.added["relationships"] == [link]
    assert d.removed["activities"] == [gone.id]
    assert d.changed["activities"][a.id]["task_name"][1] == "Renamed"
    assert d.settings["sched_float_type"][1] == "FT_TF"
    assert not lineage.diff(base, copy.deepcopy(base))


def test_a_rename_is_one_change_not_a_removal_and_an_addition():
    base = fresh()
    doc = copy.deepcopy(base)
    ops.apply(doc, {"op": "set", "activity": doc.activities[0].id, "field": "task_code", "value": "ZZZ"})
    d = lineage.diff(base, doc)
    assert not d.added["activities"] and not d.removed["activities"] and doc.activities[0].id in d.changed["activities"]


def test_a_relationship_that_changed_type_or_ends_shows_up():
    base = fresh()
    doc = copy.deepcopy(base)
    r = doc.relationships[0]
    r.type = "PR_SS"
    d = lineage.diff(base, doc)
    assert d.changed["relationships"][r.id]["(type)"][1] == "PR_SS"


def test_unrelated_documents_are_refused_not_matched_by_guess():
    with pytest.raises(OpError, match="not states of the same document"):
        lineage.diff(fresh(), model.from_tables(xer.parse_tables(SAMPLE.read_text(encoding="cp1252"))))


# ── library ──────────────────────────────────────────────────────────────────

def test_a_library_is_adopted_by_identity_and_only_forward():
    a = fresh()
    lib = library.publish(a, "shop", 1)
    b = fresh()
    b.calendars.clear()          # a document that has none of these calendars
    ops.apply(b, {"op": "adopt_library", "library": lib})
    assert [c.id for c in b.calendars] == [c["id"] for c in lib["calendars"]] and b.libraries == {"shop": 1}
    assert all(not c.default for c in b.calendars)
    with pytest.raises(OpError, match="already holds library shop at version 1"):
        ops.apply(b, {"op": "adopt_library", "library": lib})
    # Version 2 changes the pattern of the calendar that has the same identity: nothing is added.
    lib2 = copy.deepcopy(lib)
    lib2["version"] = 2
    lib2["calendars"][0]["weekdays"]["7"] = [{"start": "08:00", "finish": "12:00"}]
    rec = ops.apply(b, {"op": "adopt_library", "library": lib2})
    assert rec["updated"] == [lib2["calendars"][0]["id"]] and not rec["added"]
    assert b.calendars[0].weekdays["7"] == [{"start": "08:00", "finish": "12:00"}] and b.libraries == {"shop": 2}


def test_adopting_keeps_what_points_at_the_calendar():
    doc = fresh()
    lib = library.publish(doc, "shop", 1)
    cal = doc.calendars[0]
    lib["version"] = 2
    lib["calendars"][0]["weekdays"]["7"] = [{"start": "08:00", "finish": "16:00"}]
    users = [a.calendar for a in doc.activities]
    ops.apply(doc, {"op": "adopt_library", "library": lib})
    assert [a.calendar for a in doc.activities] == users and doc.calendars[0] is cal


def test_a_bad_library_is_named_and_changes_nothing():
    doc = fresh()
    before = copy.deepcopy(doc)
    lib = library.publish(doc, "shop", 1)
    lib["version"] = 2
    for mutate, msg in ((lambda l: l.pop("id"), "not a library"), (lambda l: l["calendars"].clear(), "distinct id"),
                        (lambda l: l["calendars"].append(l["calendars"][0]), "distinct id"),
                        (lambda l: l["calendars"][0]["weekdays"].update({"9": []}), "weekday")):
        bad = copy.deepcopy(lib)
        mutate(bad)
        with pytest.raises(OpError, match=msg):
            ops.apply(doc, {"op": "adopt_library", "library": bad})
        assert doc == before
    with pytest.raises(OpError, match="no such calendar"):
        library.publish(doc, "x", 1, names=["nope"])


def test_a_library_adoption_replays():
    base = fresh()
    doc = copy.deepcopy(base)
    lib = library.publish(base, "shop", 3)
    ops.apply(doc, {"op": "adopt_library", "library": {**lib, "version": 4}})
    assert ops.replay(base, doc.log) == doc


# ── CSV ──────────────────────────────────────────────────────────────────────

ACTS = "id,code,name,duration_days,status,start\n1,A,Alpha,2,,\n2,B,Beta,1,,\n3,C,Gamma,3,active,2026-03-02T08:00\n"
RELS = "pred,succ,type,lag_days\n1,2,FS,1\n"
DD = "2026-03-03 08:00"


def test_csv_reads_into_a_document_the_engine_schedules_and_back():
    doc = translate_csv.from_csv(ACTS, RELS, DD)
    d = dates(doc)
    assert len(d) == 3 and all(v.es is not None for v in d.values())
    a, r, loss = translate_csv.to_csv(doc)
    assert a.splitlines()[0] == "id,code,name,duration_days,status,start,finish"
    assert r.splitlines()[1] == "1,2,FS,1"
    assert "calendars" in " ".join(loss.notes)
    again = translate_csv.from_csv(a, r, DD)
    assert [x.code for x in again.activities] == ["A", "B", "C"]
    pr1, pr2 = doc.projection(), again.projection()
    s1 = p6.schedule(pr1.tasks, pr1.links, pr1.calendars, pr1.default_calendar, pr1.options)
    s2 = p6.schedule(pr2.tasks, pr2.links, pr2.calendars, pr2.default_calendar, pr2.options)
    assert {k: (v.es, v.ef) for k, v in s1.items()} == {k: (v.es, v.ef) for k, v in s2.items()}


def test_a_csv_document_is_edited_and_written_as_xer_with_the_loss_said():
    doc = translate_csv.from_csv(ACTS, RELS, DD)
    ops.apply(doc, {"op": "link", "pred": doc.activities[1].id, "succ": doc.activities[2].id})
    text, loss = translate.to_xer(doc)
    assert any("csv" in n for n in loss.notes)
    assert len(translate.from_xer(text).activities) == 3


@pytest.mark.parametrize("acts, rels, dd, msg", [
    (ACTS, RELS, "yesterday", "no data date"),
    ("id\n1\n", RELS, DD, "missing column"),
    (ACTS, "pred,succ\n1,9\n", DD, "not in the activities"),
])
def test_csv_refusals_are_named(acts, rels, dd, msg):
    with pytest.raises(OpError, match=msg):
        translate_csv.from_csv(acts, rels, dd)


def test_what_two_tables_cannot_carry_is_said():
    doc = fresh()
    _, _, loss = translate_csv.to_csv(doc)
    assert any("constraints" in n for n in loss.notes)


# ── a refusal changes nothing, whatever the arguments ────────────────────────

def test_no_operation_half_applies_whatever_it_is_given():
    import random
    rnd = random.Random(7)
    doc = fresh()
    a, c, w = doc.activities[0], doc.calendars[0], doc.wbs[0]
    junk = [None, "", "x", "2030-01-01", "2026-01-05 08:00", 0, -1, 1.5, 50, "50", [], {}, [{"start": "08:00", "finish": "12:00"}],
            [{"start": "x"}], a.id, c.id, w.id, "CS_MSO", "CS_ALAP", "PR_FS", "2", "9", True]
    fields = {"activity": a.id, "calendar": c.id, "wbs": w.id}
    names = [n for n in ops.OPERATIONS if n != "adopt_library"]
    for _ in range(3000):
        op = {"op": rnd.choice(names)}
        for k in ("activity", "calendar", "wbs", "date", "type", "pct", "weekday", "periods", "code", "name", "parent",
                  "pred", "succ", "field", "value", "start", "duration_hrs", "relationship"):
            if rnd.random() < 0.5:
                op[k] = fields.get(k) if rnd.random() < 0.4 and k in fields else rnd.choice(junk)
        before = copy.deepcopy(doc)
        try:
            ops.apply(doc, op)
        except OpError:
            assert doc == before, op
        except Exception as e:   # a crash is a bug: the contract is OpError or success
            raise AssertionError(f"{op} raised {type(e).__name__}: {e}")
        else:
            doc = copy.deepcopy(doc)


# ── Codex findings on the 0.10.0 PR, each pinned ─────────────────────────────

def _day_hours(doc):
    cal = next(c for c in doc.calendars if c.default)
    spans = cal.weekdays["2"]
    return sum((int(p["finish"][:2]) * 60 + int(p["finish"][3:])) - (int(p["start"][:2]) * 60 + int(p["start"][3:])) for p in spans) / 60


@pytest.mark.parametrize("hrs", [7.5, 8, 10, 4, 2.25, 12])
def test_the_csv_calendar_has_exactly_the_hours_the_durations_assume(hrs):
    doc = translate_csv.from_csv("id,duration_days\n1,1\n", "pred,succ\n", DD, hours_per_day=hrs)
    assert _day_hours(doc) == hrs
    # One day of work from the data date (a Tuesday 08:00) ends the same day, not the next.
    pr = doc.projection()
    r = p6.schedule(pr.tasks, pr.links, pr.calendars, pr.default_calendar, pr.options)
    assert r[1].es.date() == r[1].ef.date()


@pytest.mark.parametrize("hrs", [0, -1, 13, 24, 7.333])
def test_hours_that_cannot_be_a_working_day_are_refused(hrs):
    with pytest.raises(OpError, match="hours per day"):
        translate_csv.from_csv("id,duration_days\n1,1\n", "pred,succ\n", DD, hours_per_day=hrs)


def test_an_id_written_with_a_leading_zero_is_the_same_activity_in_the_links():
    doc = translate_csv.from_csv("id,duration_days\n01,2\n2,1\n", "pred,succ\n1,02\n", DD)
    r = doc.relationships[0]
    assert r.pred == doc.activities[0].id and r.succ == doc.activities[1].id
    assert "1,2,FS,0" in translate_csv.to_csv(doc)[1]
    ops.apply(doc, {"op": "delete_activity", "activity": doc.activities[0].id})
    assert doc.relationships == []


def test_a_calendar_running_to_midnight_can_be_edited_and_shared():
    doc = fresh()
    cal = doc.calendars[0]
    around = [{"start": "00:00", "finish": "00:00"}]       # P6's 24-hour day
    ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "7", "periods": around})
    ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "6", "periods": [{"start": "20:00", "finish": "00:00"}]})
    with pytest.raises(OpError, match="overlap"):
        ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "5",
                        "periods": [{"start": "20:00", "finish": "00:00"}, {"start": "23:00", "finish": "23:30"}]})
    with pytest.raises(OpError, match="finish after"):
        ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "4", "periods": [{"start": "09:00", "finish": "08:00"}]})
    lib = library.publish(doc, "round-the-clock", 1)
    other = fresh()
    other.calendars.clear()
    ops.apply(other, {"op": "adopt_library", "library": lib})
    assert other.calendars[0].weekdays["7"] == around


def test_a_time_past_the_end_of_the_day_is_refused_but_24_00_is_the_end_of_it():
    doc = fresh()
    cal = doc.calendars[0]
    for bad in ("24:30", "25:00", "8:00", "08:60", "ab:cd"):
        with pytest.raises(OpError, match="HH:MM"):
            ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "2", "periods": [{"start": "08:00", "finish": bad}]})
    ops.apply(doc, {"op": "set_weekday", "calendar": cal.id, "weekday": "2", "periods": [{"start": "08:00", "finish": "24:00"}]})


def test_a_library_that_is_wrong_in_its_second_calendar_changes_nothing():
    doc = fresh()
    lib = library.publish(doc, "shop", 1)
    lib["version"] = 2
    good = copy.deepcopy(lib["calendars"][0])
    good["id"] = "other-calendar"
    before = copy.deepcopy(doc)
    for broken in ({"id": "x"}, {"id": "x", "name": "n"}, {"id": "x", "name": "n", "weekdays": {}},
                   {"id": "x", "name": 5, "weekdays": {}, "exceptions": []}, "text",
                   {"id": "x", "name": "n", "weekdays": {}, "exceptions": [{"date": "soon", "periods": []}]},
                   {"id": "x", "name": "n", "weekdays": {}, "exceptions": [{"periods": []}]},
                   {"id": "x", "name": "n", "weekdays": {}, "exceptions": ["2030-01-01"]}):
        with pytest.raises(OpError):
            ops.apply(doc, {"op": "adopt_library", "library": {**lib, "calendars": [good, broken]}})
        assert doc == before


def test_adopting_a_library_given_anything_either_works_whole_or_refuses_whole():
    import random
    rnd = random.Random(11)
    base = fresh()
    lib = library.publish(base, "shop", 1)
    lib["version"] = 2
    junk = [None, 0, "x", [], {}, "2030-01-01", [{"start": "08:00", "finish": "12:00"}], [{"start": 1}], True, -1]
    for _ in range(1500):
        bad = copy.deepcopy(lib)
        node = bad
        for _ in range(rnd.randint(1, 4)):       # walk to a random place and damage it
            keys = list(node) if isinstance(node, dict) else list(range(len(node)))
            if not keys:
                break
            k = rnd.choice(keys)
            if rnd.random() < 0.4 or not isinstance(node[k], (dict, list)):
                if rnd.random() < 0.3 and isinstance(node, dict):
                    del node[k]
                else:
                    node[k] = rnd.choice(junk)
                break
            node = node[k]
        doc = copy.deepcopy(base)
        before = copy.deepcopy(doc)
        try:
            ops.apply(doc, {"op": "adopt_library", "library": bad})
        except OpError:
            assert doc == before, bad
        except Exception as e:
            raise AssertionError(f"{bad} raised {type(e).__name__}: {e}")


def test_completed_work_needs_no_duration_in_a_csv():
    doc = translate_csv.from_csv("id,duration_days,status,start,finish\n1,,complete,2026-03-02T08:00,2026-03-02T16:00\n2,3,\n",
                                 "pred,succ\n1,2\n", DD)
    done = doc.activities[0]
    assert done.fields["status_code"] == "TK_Complete" and done.fields["remain_drtn_hr_cnt"] == "0"
    assert done.fields["target_drtn_hr_cnt"] == "0"


@pytest.mark.parametrize("hrs", ["x", None, True])
def test_hours_per_day_that_is_not_a_number_is_refused_not_a_crash(hrs):
    with pytest.raises(OpError, match="hours per day"):
        translate_csv.from_csv("id,duration_days\n1,1\n", "pred,succ\n", DD, hours_per_day=hrs)


def test_a_duration_that_is_not_a_number_is_named_even_on_completed_work():
    with pytest.raises(OpError, match="not a number of days"):
        translate_csv.from_csv("id,duration_days,status\n1,FS,complete\n", "pred,succ\n", DD)


def test_an_unpadded_data_date_is_stored_in_the_form_the_engine_reads():
    doc = translate_csv.from_csv("id,duration_days\n1,1\n", "pred,succ\n", "2026-3-3 8:00")
    assert doc.project.fields["last_recalc_date"] == "2026-03-03 08:00"
    assert dates(doc)[doc.activities[0].id].es is not None


@pytest.mark.parametrize("hrs", [8.2, 8.3, 7.1, 6.7])
def test_whole_minute_days_are_not_refused_for_float_noise(hrs):
    assert _day_hours(translate_csv.from_csv("id,duration_days\n1,1\n", "pred,succ\n", DD, hours_per_day=hrs)) == pytest.approx(hrs)
