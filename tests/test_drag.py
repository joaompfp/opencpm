"""Drag: how far the finish moves when one activity is shortened, nothing else changing."""

from opencpm.drag import drag
from opencpm.p6 import Link, project_finish
from tests.test_cpm import CAL, CALS, opts, task


def run(tasks, links, **kw):
    return {d.task_id: d for d in drag(tasks, list(links), CALS, CAL, opts(), project_finish, **kw)}


def test_an_activity_alone_on_the_path_carries_its_whole_duration():
    d = run([task(1, 16), task(2, 8)], [Link(1, 2)])
    assert d[1].hours == 16 and d[2].hours == 8


def test_drag_is_capped_by_the_parallel_path():
    # 1(24h) and 2(16h) both feed 3. Zeroing 1 saves only the 8h gap to the parallel path.
    d = run([task(1, 24), task(2, 16), task(3, 8)], [Link(1, 3), Link(2, 3)])
    assert d[1].hours == 8
    assert d[2].hours == 0          # not driving: shortening it moves nothing


def test_a_crashed_duration_replaces_zero():
    d = run([task(1, 24), task(2, 8)], [Link(1, 2)], crashed_hrs={1: 16})
    assert d[1].hours == 8 and d[1].to_hrs == 16


def test_every_result_carries_its_basis():
    d = run([task(1, 8)], [])
    assert "theoretical" in d[1].basis and "unlimited resources" in d[1].basis and "realised" in d[1].basis


def test_completed_and_zero_duration_activities_are_skipped():
    assert run([task(1, 0), task(2, 8, status="TK_Complete")], []) == {}
