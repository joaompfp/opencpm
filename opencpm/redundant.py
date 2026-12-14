"""Redundant logic: a relationship whose removal changes no date.

Delete the link, reschedule, and compare every early date, late date and float with the
schedule that has it. If nothing moves, the link constrains nothing the rest of the logic
does not already constrain. It is not a DCMA check; it matters forensically because
redundant logic hides which path really drives.

A link can be redundant only in this schedule: a different duration or constraint could
make it bite later. `Redundant.basis` says so. The test is a full reschedule per link, so
cost is links x one schedule; pass `ids` to limit it to the links of some activities.
"""

from dataclasses import dataclass
from typing import Optional

from opencpm.core import MINUTE_HRS


@dataclass(frozen=True)
class Redundant:
    link: tuple                      # (pred, succ, type)
    basis: str = ("removing this relationship moves no early date, late date or float in the schedule as it "
                  "stands; a change of durations or constraints could make it constrain something")


def _same(a, b, tol=MINUTE_HRS) -> bool:
    for x, y in ((a.es, b.es), (a.ef, b.ef), (a.ls, b.ls), (a.lf, b.lf)):
        if (x is None) != (y is None) or (x is not None and abs((x - y).total_seconds()) > 60):
            return False
    for x, y in ((a.tf, b.tf), (a.ff, b.ff)):
        if (x is None) != (y is None) or (x is not None and abs(x - y) > 0.01):
            return False
    return True


def redundant_links(tasks, links, calendars: dict, default_cal, opts, schedule, ids: Optional[set] = None) -> list:
    """Links (restricted to those touching `ids` when given) whose removal changes no date.
    `schedule` is the engine's schedule function (`opencpm.p6.schedule`)."""
    links = list(links)
    base = schedule(tasks, links, calendars, default_cal, opts)
    out = []
    for i, l in enumerate(links):
        if ids is not None and l.pred not in ids and l.succ not in ids:
            continue
        trial = schedule(tasks, links[:i] + links[i + 1:], calendars, default_cal, opts)
        if all(_same(base[t.id], trial[t.id]) for t in tasks if base[t.id].es is not None or trial[t.id].es is not None):
            out.append(Redundant((l.pred, l.succ, l.type)))
    return out
