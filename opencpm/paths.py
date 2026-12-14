"""Float paths: the schedule's driving chains, numbered by how close to critical they are.

Path 1 is the longest path (the chain that drives the lowest-float finish); path 2 is the
chain driving the lowest-float activity left over, and so on. The engine already knows
which predecessors drive each activity (`Dates.driving_preds`); this module only walks
that, so it works on the result of either engine and costs one pass.

The numbering rule is the documented behaviour of P6's "multiple float paths" option as
far as it is public (Ron Winter, *The Inner Workings of P6*); it is NOT verified against
a P6 export that stores `float_path`, and `FloatPaths.basis` says so.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class FloatPath:
    number: int
    ends_at: int                    # the activity the chain is traced back from
    activities: tuple               # ids, in schedule order (earliest start first)
    driving_links: tuple            # (pred, succ) pairs inside this path
    total_float: float              # the lowest total float on the path, in hours


@dataclass(frozen=True)
class FloatPaths:
    paths: tuple
    unassigned: int                 # incomplete activities not on any returned path
    basis: str = ("driving chains from the engine's own driving predecessors, numbered by lowest total "
                  "float; the numbering follows P6's published description and is not verified against "
                  "a P6 export that stores float_path")


def float_paths(tasks, dates: dict, limit: Optional[int] = 20, is_complete=None) -> FloatPaths:
    """Number the driving chains of a computed schedule. `dates` is the engine's result
    ({id: Dates}); completed activities carry no float and join no path. `limit` caps how
    many paths are returned (P6 shows up to 20); None returns every chain."""
    is_complete = is_complete or (lambda t: t.status == "TK_Complete")
    live = {t.id for t in tasks if not is_complete(t) and dates[t.id].tf is not None and dates[t.id].es is not None}
    # successors that a predecessor drives, restricted to live activities
    drives = {i: set() for i in live}
    for s in live:
        for p in dates[s].driving_preds:
            if p in live:
                drives[p].add(s)
    assigned: set = set()
    out = []
    while len(out) < (limit if limit is not None else len(live) + 1):
        open_ids = live - assigned
        if not open_ids:
            break
        # An end of chain has no still-unassigned activity downstream of it on a driving link.
        ends = [i for i in open_ids if not (drives[i] - assigned)]
        end = min(ends, key=lambda i: (dates[i].tf, -dates[i].ef.timestamp(), i))
        members, links, stack = {end}, set(), [end]
        while stack:
            s = stack.pop()
            for p in dates[s].driving_preds:
                if p in live and p not in assigned:
                    links.add((p, s))
                    if p not in members:
                        members.add(p)
                        stack.append(p)
        assigned |= members
        ordered = tuple(sorted(members, key=lambda i: (dates[i].es, dates[i].ef, i)))
        out.append(FloatPath(len(out) + 1, end, ordered, tuple(sorted(links)),
                             min(dates[i].tf for i in members)))
    return FloatPaths(tuple(out), len(live - assigned))
