"""Half-step decomposition: how much of a finish movement between two updates is progress and
how much is replanning (the AACE half-step method).

Given an earlier and a later snapshot of the same programme, build the intermediate schedule
the method needs: **the earlier network, with the later update's progress applied**. Its
finish sits between the two:

    earlier finish  --progress-->  intermediate finish  --replanning-->  later finish

* Progress: the data date moves to the later one, and each activity that exists in both takes
  its status and actual dates from the later snapshot. Remaining durations, logic,
  constraints and calendars stay as the earlier snapshot had them (a started activity keeps
  its earlier remaining duration, a completed one has none).
* Replanning: everything else the later update changed, which is revisions of remaining
  duration, logic, constraints and calendars, activities added, and activities removed.

The split depends on that order of steps. Taken the other way round (revisions first) the
parts differ, and the method is open to that criticism. `HalfStep.basis` says which order was
used and what counts as which; it is a method's answer, not a measurement of cause.
Movements are in working hours on `measure_cal` (the project's default calendar); positive is
a later finish.
"""

from dataclasses import dataclass, replace
from typing import Optional

from opencpm.worktime import ALL_HOURS


@dataclass(frozen=True)
class Snapshot:
    tasks: tuple
    links: tuple
    calendars: dict
    default_cal: object
    opts: object


@dataclass(frozen=True)
class HalfStep:
    earlier_finish: object
    intermediate_finish: object
    later_finish: object
    progress_hrs: float
    replanning_hrs: float
    total_hrs: float
    intermediate: Snapshot           # the earlier network with the later progress, for the caller to inspect
    basis: str = ("half-step method, progress applied first: the earlier network with the later data date, "
                  "status and actual dates; durations, logic, constraints and calendars as revised later count "
                  "as replanning; taking revisions first would split the movement differently")


def half_step(earlier: Snapshot, later: Snapshot, project_finish, is_complete=None) -> Optional[HalfStep]:
    """Decompose the finish movement from `earlier` to `later`. `project_finish` is the engine's
    finish function (`opencpm.p6.project_finish`). None when either snapshot has no finish."""
    is_complete = is_complete or (lambda t: t.status == "TK_Complete")
    by_id = {t.id: t for t in later.tasks}
    stepped = []
    for t in earlier.tasks:
        n = by_id.get(t.id)
        if n is None:
            stepped.append(t)
            continue
        rem = 0.0 if is_complete(n) else t.remaining_hrs
        stepped.append(replace(t, status=n.status, act_start=n.act_start, act_end=n.act_end, remaining_hrs=rem))
    mid_opts = replace(earlier.opts, data_date=later.opts.data_date)
    mid = Snapshot(tuple(stepped), earlier.links, earlier.calendars, earlier.default_cal, mid_opts)

    def fin(s: Snapshot):
        return project_finish(list(s.tasks), list(s.links), s.calendars, s.default_cal, s.opts)

    a, m, b = fin(earlier), fin(mid), fin(later)
    if a is None or m is None or b is None:
        return None
    cal = later.default_cal or ALL_HOURS

    def hrs(x, y):  # signed working hours from x to y
        return cal.working_hours_between(x, y) if y >= x else -cal.working_hours_between(y, x)
    return HalfStep(a, m, b, hrs(a, m), hrs(m, b), hrs(a, b), mid)
