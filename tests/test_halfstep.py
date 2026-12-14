"""Half-step: the earlier network with the later progress is the intermediate schedule."""

from dataclasses import replace
from datetime import datetime as dt

from opencpm.halfstep import Snapshot, half_step
from opencpm.p6 import Link, Options, project_finish
from tests.test_cpm import CAL, CALS, DD, task


def snap(tasks, links, data_date=DD):
    return Snapshot(tuple(tasks), tuple(links), CALS, CAL, Options(data_date=data_date))


def split(earlier, later):
    return half_step(earlier, later, project_finish)


def test_an_update_that_changes_nothing_moves_nothing():
    s = snap([task(1, 16), task(2, 8)], [Link(1, 2)])
    r = split(s, s)
    assert (r.progress_hrs, r.replanning_hrs, r.total_hrs) == (0, 0, 0)


def test_a_slip_from_a_late_start_is_progress():
    # 1 (16h) was due to start Monday; the update says it only started Wednesday.
    earlier = snap([task(1, 16), task(2, 8)], [Link(1, 2)])
    started = task(1, 16, status="TK_Active", act_start=dt(2026, 3, 4, 8))
    later = snap([started, task(2, 8)], [Link(1, 2)], data_date=dt(2026, 3, 4, 8))
    r = split(earlier, later)
    assert r.progress_hrs == 16 and r.replanning_hrs == 0 and r.total_hrs == 16


def test_a_revised_duration_is_replanning():
    earlier = snap([task(1, 16), task(2, 8)], [Link(1, 2)])
    later = snap([task(1, 32), task(2, 8)], [Link(1, 2)])
    r = split(earlier, later)
    assert r.progress_hrs == 0 and r.replanning_hrs == 16


def test_a_removed_link_that_shortens_the_finish_is_negative_replanning():
    earlier = snap([task(1, 16), task(2, 16)], [Link(1, 2)])
    later = snap([task(1, 16), task(2, 16)], [])
    r = split(earlier, later)
    assert r.replanning_hrs == -16 and r.total_hrs == -16


def test_the_parts_add_up_and_the_basis_names_the_order():
    earlier = snap([task(1, 16), task(2, 8)], [Link(1, 2)])
    started = task(1, 16, status="TK_Active", act_start=dt(2026, 3, 4, 8))
    later = snap([replace(started, remaining_hrs=24), task(2, 8)], [Link(1, 2)], data_date=dt(2026, 3, 4, 8))
    r = split(earlier, later)
    assert r.progress_hrs + r.replanning_hrs == r.total_hrs
    assert "progress applied first" in r.basis
