"""Monte Carlo statistics per activity: criticality index, sensitivity and an uncertainty band.

Each iteration samples a duration factor for every incomplete activity from a triangular
distribution (independent between activities, seeded), reschedules the whole network and
records, per activity, whether it was critical (total float <= 0), its finish, and the
project finish.

* **Criticality index**: the share of iterations in which the activity had no float.
* **Sensitivity**: Pearson correlation, across iterations, between the activity's sampled
  duration and the project finish. Near 1 means the finish follows this activity; near 0
  means it does not. An activity that never varies has no sensitivity (None).
* **Uncertainty band**: P10 and P90 of the activity's finish across iterations.

These are simulation statistics under stated assumptions (independent triangular durations,
no resource constraints, the logic as the file has it), not forecasts and not P6's QSRA.
`MonteCarlo.basis` carries the assumptions so a grid column can show them.
"""

import math
import random
from dataclasses import dataclass, replace
from typing import Optional

DEFAULT_RANGE = (0.9, 1.0, 1.3)


@dataclass(frozen=True)
class ActivityStats:
    task_id: int
    criticality: float               # 0..1
    sensitivity: Optional[float]     # -1..1, None when the activity's duration did not vary
    finish_p10: object
    finish_p90: object


@dataclass(frozen=True)
class MonteCarlo:
    iterations: int
    seed: int
    activities: dict                 # {task id: ActivityStats}
    finish_p10: object
    finish_p50: object
    finish_p90: object
    basis: str = ("independent triangular duration factors on remaining work, unlimited resources, the file's "
                  "own logic; seeded and reproducible; simulation statistics, not forecasts and not P6's QSRA")


def triangular(rng, low, mode, high):
    """Inverse-CDF sample from a triangular distribution, deterministic under the rng's seed."""
    if high <= low:
        return low
    u, c = rng.random(), (mode - low) / (high - low)
    if u < c:
        return low + math.sqrt(u * (high - low) * (mode - low))
    return high - math.sqrt((1 - u) * (high - low) * (high - mode))


def percentile(values, p):
    """Linear interpolation between order statistics (R-7, the numpy default)."""
    ordered = sorted(values)
    k = (len(ordered) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def pearson(xs, ys) -> Optional[float]:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def simulate(tasks, links, calendars: dict, default_cal, opts, schedule, iterations: int = 200,
             seed: int = 1, ranges: Optional[dict] = None, is_complete=None) -> Optional[MonteCarlo]:
    """Run the simulation. `schedule` is the engine's schedule function (`opencpm.p6.schedule`);
    `ranges` maps an activity id to its (low, mode, high) duration factors, else DEFAULT_RANGE
    applies. Returns None when the network has no finish."""
    is_complete = is_complete or (lambda t: t.status == "TK_Complete")
    ranges = ranges or {}
    rng = random.Random(seed)
    live = [t for t in tasks if not is_complete(t) and t.remaining_hrs > 0]
    crit = {t.id: 0 for t in tasks}
    samples = {t.id: [] for t in live}
    finishes, per_finish = [], {t.id: [] for t in tasks}
    for _ in range(iterations):
        factor = {t.id: triangular(rng, *ranges.get(t.id, DEFAULT_RANGE)) for t in live}
        trial = [replace(t, remaining_hrs=t.remaining_hrs * factor[t.id]) if t.id in factor else t for t in tasks]
        dates = schedule(trial, links, calendars, default_cal, opts)
        ends = [d.ef for d in dates.values() if d.ef is not None]
        if not ends:
            return None
        finishes.append(max(ends).timestamp())
        for tid, d in dates.items():
            if d.tf is not None and d.tf <= 0:
                crit[tid] += 1
            if d.ef is not None:
                per_finish[tid].append(d.ef.timestamp())
        for tid, f in factor.items():
            samples[tid].append(f)
    from datetime import datetime

    def when(ts):
        return datetime.fromtimestamp(ts)
    acts = {}
    for t in tasks:
        fin = per_finish[t.id]
        acts[t.id] = ActivityStats(
            t.id, crit[t.id] / iterations,
            pearson(samples[t.id], finishes) if t.id in samples else None,
            when(percentile(fin, 0.1)) if fin else None, when(percentile(fin, 0.9)) if fin else None)
    return MonteCarlo(iterations, seed, acts, when(percentile(finishes, 0.1)), when(percentile(finishes, 0.5)),
                      when(percentile(finishes, 0.9)))
