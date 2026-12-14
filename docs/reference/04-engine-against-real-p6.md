# The engine against real P6 exports

**Status:** findings from comparing the engine's recalculation with the dates and float that two
real P6 15.2 exports stored. Both are drafts of one programme (about 560 activities, retained
logic, float type FT_FF, data date on a Friday). The files stay private; what is recorded here is
what they showed.

## Read this first: a stored date is not always what a P6 run would give

The `TASK` columns are a snapshot (see 03-xer-date-storage.md): an export does not recalculate, and
a file can mix dates from different runs. A difference between the engine and a file is therefore
three possible things: the file is stale, the engine has a rule P6 does not, or P6 does something
the engine does not know yet. Only an F9 in P6 on a copy of the file separates the first from the
other two. The finding below is a case of the second kind, which is why it could be fixed.

## Finding 1: an actual date after the data date holds nothing back (fixed)

Before: the engine and the stored dates disagreed on **99 of 564** and **243 of 542** activities,
mostly by one working day, and the files looked stale.

Cause: a handful of completed activities had an actual finish *after* the data date (here the
actual finish was 16:00 of the data-date day, the data date itself being 00:00: progress had been
entered through the end of the day without the data date being moved on). The engine counted that
actual finish as the earliest the successors could start, so the first in-progress or not-started
successor moved to the next working day, and everything behind it moved with it. Of 89 differing
early dates in one file, **2 were roots** and the other 87 followed from them.

P6 stored the successors' dates as if the completed activity finished on the data date. The rule the
engine now follows: **an actual date later than the data date counts as the data date**. Dates at or
before the data date are unchanged.

After: **3 of 564** and **9 of 542** activities differ. Ignoring completed activities' actual dates
altogether was tried and is worse (303 and 326), so the actual date still counts, capped.

## Finding 2: unstarted work waits for the project's planned start (fixed)

The 4,217-activity sample (04) is a project with nothing started whose planned start (4 June) is three
weeks after its data date (10 May). The engine scheduled from the data date and disagreed with the
stored dates on **all 4,217**. P6 stores dates from the planned start. The rule: unstarted work does not
start before the project's planned start when that is later than the data date; started work is still
placed from the data date. After: **106** differ, almost all late dates of as-late-as-possible
activities.

## Open: start-to-start lag from in-progress work

On both files the option "calculate start-to-start lag from" is *early start*. Yet the one SS link
with a lag from an in-progress predecessor is reproduced exactly only if the lag is counted from
the predecessor's **actual start**, as the other setting would. It is one link in one project, so the
engine keeps the documented reading. A second file, or an F9, would settle it.

## What still differs

- The backward pass of two activities (late dates a few working days earlier than stored). Not
  explained.
- Zero-duration milestones with an as-late-as-possible constraint: the engine puts the early date at
  the close of a working day (16:00), P6 stores the next opening (08:00 of the next working day).
  The two are the same instant on the calendar; only the stored representation differs.

## How to repeat the comparison

```python
from opencpm import xer
r = xer.recalculate(open("file.xer", encoding="cp1252").read())
print(len(r.stored), len(r.differences))
```
