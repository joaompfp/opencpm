"""Per-activity simulation statistics, on minimal networks."""

from opencpm.montecarlo import pearson, simulate
from opencpm.p6 import Link, schedule
from tests.test_cpm import CAL, CALS, opts, task


def sim(tasks, links, **kw):
    return simulate(tasks, list(links), CALS, CAL, opts(), schedule, iterations=60, **kw)


def test_a_chain_is_critical_in_every_iteration():
    r = sim([task(1, 16), task(2, 16)], [Link(1, 2)])
    assert r.activities[1].criticality == 1 and r.activities[2].criticality == 1


def test_a_branch_with_a_large_margin_is_never_critical():
    # 1 (80 h) beside 2 (8 h), both into 3: with +30 % on 2 it still never catches 1.
    r = sim([task(1, 80), task(2, 8), task(3, 8)], [Link(1, 3), Link(2, 3)])
    assert r.activities[1].criticality == 1 and r.activities[2].criticality == 0


def test_the_finish_follows_the_driving_activity_and_not_the_other():
    r = sim([task(1, 80), task(2, 8), task(3, 8)], [Link(1, 3), Link(2, 3)])
    assert r.activities[1].sensitivity > 0.9
    assert r.activities[2].sensitivity is None or abs(r.activities[2].sensitivity) < 0.5


def test_same_seed_same_answer_and_a_different_seed_differs():
    t, l = [task(1, 16), task(2, 16)], [Link(1, 2)]
    a, b, c = sim(t, l, seed=3), sim(t, l, seed=3), sim(t, l, seed=4)
    assert a.finish_p50 == b.finish_p50 and a.activities[1].sensitivity == b.activities[1].sensitivity
    assert (a.finish_p10, a.finish_p90) != (c.finish_p10, c.finish_p90)


def test_a_fixed_duration_has_no_sensitivity_and_the_basis_states_the_assumptions():
    r = sim([task(1, 16)], [], ranges={1: (1, 1, 1)})
    assert r.activities[1].sensitivity is None and "independent" in r.basis


def test_the_band_brackets_the_finish():
    r = sim([task(1, 40)], [])
    a = r.activities[1]
    assert a.finish_p10 <= a.finish_p90


def test_pearson_edge_cases():
    assert abs(pearson([1, 2, 3], [2, 4, 6]) - 1) < 1e-9 and pearson([1, 1, 1], [1, 2, 3]) is None
