"""Redundant logic, on minimal networks."""

from opencpm.p6 import Link, schedule
from opencpm.redundant import redundant_links
from tests.test_cpm import CAL, CALS, opts, task


def red(tasks, links, **kw):
    return [r.link for r in redundant_links(tasks, links, CALS, CAL, opts(), schedule, **kw)]


def test_a_shortcut_around_a_longer_chain_is_redundant():
    # 1 -> 2 -> 3, plus 1 -> 3 directly: the direct link adds nothing.
    assert red([task(1), task(2), task(3)], [Link(1, 2), Link(2, 3), Link(1, 3)]) == [(1, 3, "PR_FS")]


def test_a_chain_with_no_shortcut_has_nothing_redundant():
    assert red([task(1), task(2), task(3)], [Link(1, 2), Link(2, 3)]) == []


def test_a_link_that_gives_a_predecessor_its_float_is_not_redundant():
    # 2 is long; without 1 -> 3 task 3 would start earlier.
    # 1 (40 h) drives 3. 2 -> 3 does not drive, but it still gives 2 its late dates and float, which
    # removing it would change: that is a constraint, not redundancy.
    assert red([task(1, 40), task(2, 8), task(3)], [Link(1, 3), Link(2, 3)]) == []


def test_the_scan_can_be_limited_to_some_activities():
    links = [Link(1, 2), Link(2, 3), Link(1, 3)]
    assert red([task(1), task(2), task(3)], links, ids={2}) == []


def test_the_basis_is_carried():
    r = redundant_links([task(1), task(2), task(3)], [Link(1, 2), Link(2, 3), Link(1, 3)], CALS, CAL, opts(), schedule)
    assert "moves no early date" in r[0].basis
