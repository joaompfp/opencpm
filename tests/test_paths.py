"""Float paths, on the smallest networks that show the numbering.

8-hour, five-day calendar, Monday 2026-03-02 data date (as test_cpm.py)."""

from opencpm.p6 import Link, schedule
from opencpm.paths import float_paths
from tests.test_cpm import CAL, CALS, opts, task


def paths(tasks, links, limit=20):
    d = schedule(tasks, list(links), CALS, CAL, opts())
    return float_paths(tasks, d, limit)


def test_a_single_chain_is_path_one_and_nothing_is_left():
    r = paths([task(1, 8), task(2, 8)], [Link(1, 2)])
    assert [(p.number, p.activities, p.driving_links) for p in r.paths] == [(1, (1, 2), ((1, 2),))]
    assert r.unassigned == 0


def test_the_chain_with_float_is_path_two_and_joins_the_longest_at_the_merge():
    # 1(24h) -> 3 is the longest; 2(8h) -> 3 has 16h of float.
    r = paths([task(1, 24), task(2, 8), task(3, 8)], [Link(1, 3), Link(2, 3)])
    assert r.paths[0].activities == (1, 3)
    assert r.paths[1].number == 2 and r.paths[1].activities == (2,)
    assert r.paths[1].total_float == 16
    assert r.paths[1].ends_at == 2


def test_two_ties_for_longest_stay_on_the_same_path():
    r = paths([task(1, 16), task(2, 16), task(3, 8)], [Link(1, 3), Link(2, 3)])
    assert len(r.paths) == 1 and set(r.paths[0].activities) == {1, 2, 3}


def test_the_limit_caps_the_paths_and_counts_what_is_left():
    r = paths([task(1, 40), task(2, 8), task(3, 16), task(4, 8)], [Link(1, 4), Link(2, 4), Link(3, 4)], limit=2)
    assert len(r.paths) == 2 and r.unassigned == 1


def test_completed_activities_join_no_path():
    done = task(1, 0, status="TK_Complete")
    r = paths([done, task(2, 8)], [Link(1, 2)])
    assert [p.activities for p in r.paths] == [(2,)]


def test_the_result_says_the_numbering_is_not_verified_against_p6():
    assert "not verified" in paths([task(1, 8)], []).basis
