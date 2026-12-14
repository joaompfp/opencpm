# openCPM

A critical path method engine with calendars, in pure Python (standard library only), that
follows the scheduling rules of **Primavera P6** and **Microsoft Project**. It started as a
prototype in 2026 and was replaced in December 2026 by the engine that
[XERlock](https://github.com/joaompfp/xerlock) had grown, which reproduces real P6 exports far
better. Because it has no dependencies it also runs in a browser under Pyodide, which is how
XERlock uses it.

**This repository is the canonical engine.** [XERlock](https://github.com/joaompfp/xerlock) consumes it,
pinned to a release tag, in both places it runs (its Python backend and, under Pyodide, the browser). A rule
change is made here, with a test and an entry in `CHANGELOG.md`, and XERlock moves its pin; nothing is
copied between the two by hand.

```
opencpm/
  worktime.py   working-time arithmetic on calendars (hours, never clock time)
  core.py       result and link types, comparison with stored values, DCMA 12 Critical Path Test
  p6.py         the P6 engine: forward and backward pass, float, constraints, progress, suspend/resume
  msp.py        the Microsoft Project engine
  xer.py        a .xer file in, the engine's dates out
  pmxml.py      Primavera P6 XML as the tables a .xer has, and its recalculation
  csvin.py      activities and relationships from CSV
  paths.py      float paths, numbered by proximity to critical
  drag.py       theoretical CPM drag (basis carried with the number)
  redundant.py  relationships whose removal changes no date
  halfstep.py   finish movement between two snapshots: progress versus replanning
  montecarlo.py criticality, sensitivity and uncertainty band per activity
docs/RULES.md              every rule, with the setting or convention it follows
docs/reference/            what P6 stores in a .xer, and how the engine compares with real exports
tests/                     one rule per test, on the smallest network that shows it
```

## Use

```python
from opencpm import xer

r = xer.recalculate(open("file.xer", encoding="cp1252").read())
r.dates[task_id].es, r.dates[task_id].tf      # the engine's early start and total float
r.differences                                 # where the file's stored values disagree
```

Or drive the engine directly: `opencpm.p6.schedule(tasks, links, calendars, default_calendar, options)`
with `Task`, `Link` and `Options` from the same module.

## Status

- Reproduces the three small bundled P6 samples (01, 02 and the XERlock sample) exactly; 03 differs only
  where P6 stored an empty float and the engine says 0. The 4,217-activity sample (04, not committed: see samples/README.md) agrees on all but
  106 activities, almost all the late dates of as-late-as-possible activities.
- On two real P6 exports it agrees with the stored dates on all but 3 of 564 and 9 of 542
  activities (docs/reference/04). Whether the rest is the engine or a stale file is not settled
  without an F9 in P6.
- Every rule is labelled as verified against P6/Project output or not (docs/RULES.md).

## Install

```
pip install https://github.com/joaompfp/opencpm/archive/refs/tags/v0.10.0.tar.gz
```

No dependencies, so under Pyodide the five modules can also be written into the file system
and imported as they are. Pin a tag; `CHANGELOG.md` says what changed in each.

## Test

```
python -m pytest
```

## Licence

AGPL-3.0-or-later (see LICENSE), the same as XERlock.
