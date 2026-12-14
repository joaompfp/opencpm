"""Redundant logic: a relationship whose removal changes no date.

Delete the link, reschedule, and compare every early date, late date and float with the
schedule that has it. If nothing moves, the link constrains nothing the rest of the logic
does not already constrain. It is not a DCMA check; it matters forensically because
redundant logic hides which path really drives.

Two tests are offered. `redundant_links` is the exact one, a reschedule per link (cost: links x one
schedule). `logically_redundant` is the cheap one that needs no dates at all: a finish-to-start link
that another chain of finish-to-start links already forces, whatever the durations. Use the cheap one
on a big file and, if wanted, the exact one on what it finds.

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


@dataclass(frozen=True)
class LogicallyRedundant:
    link: tuple                      # (pred, succ, type)
    via: tuple                       # activities of one chain that already forces it, pred to succ
    basis: str = ("another chain of finish-to-start links through at least one other activity already holds the "
                  "successor back at least as long, for any durations: removing this link cannot change a date")


def logically_redundant(tasks, links) -> list:
    """Finish-to-start links implied by a chain of other finish-to-start links, whatever the durations
    and calendars: pred -> ... -> succ with at least one intermediate activity and total lag no smaller
    than this link's. Only non-negative lags count (a lead can undo the chain). Needs no dates.
    Other link types are never reported: their effect depends on durations."""
    ids = {t.id for t in tasks}
    fs = [l for l in links if l.type == "PR_FS" and l.pred in ids and l.succ in ids and l.lag_hrs >= 0
          and not l.lag_elapsed]
    out_of: dict = {}
    for l in fs:
        out_of.setdefault(l.pred, []).append(l)
    in_count: dict = {}
    for l in fs:
        in_count[l.succ] = in_count.get(l.succ, 0) + 1
    found = []
    for l in fs:
        # An alternative chain needs another way out of pred and another way into succ.
        if len(out_of.get(l.pred, ())) < 2 or in_count.get(l.succ, 0) < 2:
            continue
        # Longest total lag from pred to every reachable activity, by the chains that do not use this link.
        parent: dict = {}
        # Relax outward from pred until nothing improves: a DAG, so it settles, and the reachable sets of a
        # pruned candidate are small.
        frontier = {l.pred: 0.0}
        changed = True
        guard = 0
        while changed and guard < len(ids) + 2:
            changed = False
            guard += 1
            for a, lag_a in list(frontier.items()):
                for m in out_of.get(a, ()):
                    if m is l:
                        continue
                    v = lag_a + m.lag_hrs
                    if m.succ not in frontier or v > frontier[m.succ]:
                        frontier[m.succ] = v
                        parent[m.succ] = a
                        changed = True
        if l.succ in frontier and parent.get(l.succ) != l.pred and frontier[l.succ] >= l.lag_hrs:
            chain, x = [l.succ], l.succ
            while x != l.pred and x in parent:
                x = parent[x]
                chain.append(x)
            found.append(LogicallyRedundant((l.pred, l.succ, l.type), tuple(reversed(chain))))
    return found
