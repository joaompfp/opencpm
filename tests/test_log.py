"""The schedule log: the dates are unchanged and the rules applied are named."""

from datetime import datetime as dt

from opencpm.p6 import Link, Options, schedule, schedule_logged
from tests.test_cpm import CAL, CALS, DD, task


def test_the_dates_are_the_ones_schedule_gives():
    tasks, links, o = [task(1), task(2)], [Link(1, 2)], Options(data_date=DD)
    dates, _ = schedule_logged(tasks, links, CALS, CAL, o)
    plain = schedule(tasks, links, CALS, CAL, o)
    assert {i: (d.es, d.ef) for i, d in dates.items()} == {i: (d.es, d.ef) for i, d in plain.items()}


def test_an_actual_date_capped_at_the_data_date_is_recorded():
    done = task(1, 0, status="TK_Complete", act_start=dt(2026, 2, 27, 8), act_end=dt(2026, 3, 9, 16))
    _, log = schedule_logged([done, task(2)], [Link(1, 2)], CALS, CAL, Options(data_date=DD))
    assert log.counts() == {"actual_date_capped_at_data_date": 1}
    assert log.applied[0].task_id == 1


def test_work_held_to_the_planned_start_is_recorded():
    _, log = schedule_logged([task(1)], [], CALS, CAL, Options(data_date=DD, plan_start=dt(2026, 4, 1, 8)))
    assert log.counts() == {"held_to_planned_start": 1}


def test_options_warnings_and_refusal_are_in_the_log():
    _, log = schedule_logged([task(1, task_type="TT_Rsrc")], [], CALS, CAL, Options(data_date=DD, multiple_float_paths=True))
    assert log.options["data_date"] == "2026-03-02T08:00:00" and log.options["progress_mode"] == "retained"
    assert "resource-dependent" in log.refusal and "multiple float path" in log.warnings[0]
    assert log.engine == "p6" and log.applied == ()
