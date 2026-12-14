"""Critical path drag: how much of the project finish an activity carries.

Classic CPM drag (Devaux): shorten one activity to a crashed duration, reschedule, and
measure how far the project finish moves. With the duration set to zero this is the
activity's contribution to the finish.

**What the number is.** A theoretical counterfactual: the activity is made shorter and
nothing else changes, and resources are unlimited. It is not a saving a project can
realise, because making the activity shorter costs resources the engine does not model
(and refuses to). Every result therefore carries its `basis` as data, and a caller that
shows the number must show the basis with it.

Measured in working hours of `measure_cal` (the project's default calendar) between the
two finishes. Pure and deterministic: one forward pass per activity, no sampling.
"""

from dataclasses import dataclass, replace
from typing import Optional

from opencpm.worktime import ALL_HOURS


@dataclass(frozen=True)
class Drag:
    task_id: int
    hours: float                    # finish movement, working hours on the measuring calendar
    from_hrs: float                 # the remaining duration before
    to_hrs: float                   # the (crashed) remaining duration used
    basis: str


def drag(tasks, links, calendars: dict, default_cal, opts, schedule_finish, ids=None,
         crashed_hrs: Optional[dict] = None, is_complete=None) -> list:
    """Drag for each incomplete activity in `ids` (default: every activity with a positive
    remaining duration). `schedule_finish(tasks, links, calendars, default_cal, opts)` is the
    engine's project-finish function (`opencpm.p6.project_finish`). `crashed_hrs` maps an
    activity id to the remaining duration to test instead of zero."""
    is_complete = is_complete or (lambda t: t.status == "TK_Complete")
    crashed_hrs = crashed_hrs or {}
    measure = default_cal or ALL_HOURS
    base = schedule_finish(tasks, links, calendars, default_cal, opts)
    out = []
    if base is None:
        return out
    wanted = set(ids) if ids is not None else None
    for i, t in enumerate(tasks):
        if is_complete(t) or t.remaining_hrs <= 0 or (wanted is not None and t.id not in wanted):
            continue
        to = min(max(0.0, crashed_hrs.get(t.id, 0.0)), t.remaining_hrs)
        trial = list(tasks)
        trial[i] = replace(t, remaining_hrs=to)
        finish = schedule_finish(trial, links, calendars, default_cal, opts)
        moved = max(0.0, measure.working_hours_between(finish, base)) if finish else 0.0
        out.append(Drag(t.id, moved, t.remaining_hrs, to,
                        f"theoretical CPM drag: the activity's remaining duration set from {t.remaining_hrs:g} h to "
                        f"{to:g} h with unlimited resources; not a saving that can be realised"))
    return out
