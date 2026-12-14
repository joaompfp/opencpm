# The rules the engine follows

One section per tool. Each rule says which setting or convention of the tool it reproduces, and
whether it has been checked against that tool's own output. P6 is the reference for `opencpm.p6`,
Microsoft Project for `opencpm.msp`. Tests pin each rule on the smallest network that shows it
(`tests/test_cpm.py`, `tests/test_cpm_msp.py`).

## Primavera P6 (`opencpm.p6`)

`opencpm/p6.py` is a CPM engine that reschedules the project from the file's own logic,
remaining durations, calendars, constraints, progress and scheduling options, the way P6
does. `opencpm/xer.py` feeds it the raw tables of a `.xer` and compares the result with what P6
stored. **P6 is the oracle**: a rule is in the engine because real exports show P6
behaving that way, and the comparison is reported, never smoothed over. Tolerances are one
minute on dates and 0.01 h on float, as the driving rule uses.

**What is compared.** For every activity that is not complete and not a WBS summary: the
remaining early dates (`restart_date`, `reend_date`; the early dates where a file does
not write those), the remaining late dates (`rem_late_start_date`, `rem_late_end_date`;
else the late dates), `total_float_hr_cnt` and `free_float_hr_cnt`. Completed work has no
remaining dates or float in P6, so it is excluded and the count of exclusions is shown.

**Inputs.** `TASK` (type, status, calendar, remaining duration, actual dates, primary and
secondary constraint, expected finish), `TASKPRED` (type, lag), `CALENDAR` (decoded as in
*Units and dates*), `PROJECT.last_recalc_date` (data date) and `plan_end_date` (must
finish by), and `SCHEDOPTIONS`: progress mode (`sched_retained_logic` /
`sched_progress_override`; neither set is *Actual Dates*), `sched_float_type`,
`sched_calendar_on_relationship_lag`, `sched_open_critical_flag`,
`sched_use_expect_end_flag`, `sched_lag_early_start_flag`. Without the table, P6's
defaults apply: Retained Logic, finish float, predecessor calendar for lags.

**Working time and snapping.** Every duration, lag and float is working time on a named
calendar. A date logic puts in non-working time is moved the way P6 moves it:

- An early *start* goes forward to the next working start; a period's end (Friday 16:00)
  is not a start, so it becomes Monday 08:00. An early *finish* may sit on a period's end,
  and when it falls in non-working time it also moves forward, to the next working start
  (a finish milestone driven from Saturday lands Monday 08:00, not Friday 16:00). A finish
  at a period's start (Monday 08:00) is kept as it is.
- A late *finish* goes back to the previous working end: Monday 08:00 becomes Friday
  16:00. A late *start* imposed by a successor is kept wherever it falls inside a period,
  its end included (a 16:00 start imposed from a calendar whose day ends later). A late
  start set by a constraint date is read like an early start.
- A link's lag is added (forward) or taken off (backward) on the lag calendar named in the
  options. In the backward pass, a lagged result is then read as a date of the
  successor's kind on the successor's calendar; a lag-free link passes the date through.

**Forward pass** (activities in dependency order; a loop is reported and nothing is
computed):

- Remaining work starts no earlier than the data date. FS and SS predecessors bound the
  start, FF and SF the finish; the latest bound wins. Early finish = early start plus
  remaining duration on the activity's calendar. When an FF/SF link or a finish-side
  constraint pushes the finish later than that, the start moves with it (P6 keeps the
  duration; it never stretches an activity).
- *Start milestones* (`TT_Mile`, `TT_StartMile`) have a start only; *finish milestones*
  (`TT_FinMile`) a finish only, which every incoming link bounds: an FS link from a task
  finishing Friday 16:00 puts a finish milestone at Friday 16:00 and a start milestone at
  Monday 08:00. A task with zero remaining duration is placed like a task (its start
  snaps forward).
- *Constraints.* Start On or After, Start On, Mandatory Start bound the early start;
  Finish On or After, Finish On, Mandatory Finish bound the early finish. Mandatory dates
  then override whatever logic gave, in both passes. As Late As Possible is applied after
  the backward pass: the early dates are delayed by the activity's free float, so it
  finishes exactly where its nearest successor needs it (P6 uses free float, not total
  float, for ALAP). Primary and secondary constraints both apply.
- *Progress.* Under **Retained Logic**, the remaining work of a started activity waits
  for its unfinished predecessors. Under **Progress Override** a started activity ignores
  its predecessors and its remaining work starts at the data date. Under **Actual Dates**
  the engine behaves as Retained Logic except that an actual start later than the data
  date is honoured as the start of the remaining work (this mode is not represented in
  the development corpus and is unverified against P6).
- *Completed work* is still placed: at the data date itself (not moved into working
  time), or later when Retained Logic holds it behind an unfinished predecessor. That
  held date is what its successors see, which is how P6 keeps out-of-sequence completion
  from releasing successors early. The lag of a link from completed work counts from the
  activity's actual finish (or start); a lag already spent before the data date holds
  nothing. An actual date *after* the data date (a status date that was not moved on
  after progress was entered) is treated as the data date: it holds nothing back beyond
  it. On two real P6 exports whose engine-versus-stored differences were 99 of 564 and
  243 of 542 activities, this one rule brought them to 3 and 9; ignoring the actual date
  altogether did not (303 and 326). SS lags from started work count from the early start,
  which P6 holds at the data date, unless `sched_lag_early_start_flag` says to count from
  the actual start. **Open:** on those same two files the flag says "early start", yet
  counting an SS lag from the actual start of the in-progress predecessor reproduces the
  stored dates of the one link where it matters; it is one link in one project, so the
  engine keeps the documented reading until a second file or an F9 in P6 settles it. What
  still differs on those files is the backward pass of two activities and the early dates
  of zero-duration ALAP milestones, which the engine places at the close of a working day
  where P6 stores the next opening.
- *Project planned start* (`plan_start_date`): work that has not started does not start
  before it, when it is later than the data date. A not-yet-started project is scheduled
  from it, not from the data date. On a real P6 export of an unstarted project whose planned
  start is three weeks after its data date, using the data date made all 4,217 activities
  disagree with the stored dates and using the planned start left 106 (the late dates of the
  as-late-as-possible activities). Started work is placed from the data date as before.
- *Expected finish* (`expect_end_date`, when `sched_use_expect_end_flag` is on) replaces
  the early finish when it is later than the early start (unverified on real files).
- *Level of effort* never drives. It starts with the earliest link from its predecessors
  and finishes with the latest link date from its predecessors' finishes or its
  successors' dates. WBS summaries are not placed (their dates come from their children,
  which the engine does not model) and are excluded from the comparison.

**Backward pass** (reverse order):

- The project finish is the latest early finish of any activity, or the must-finish-by
  date when the project has one. An activity with no successor, or only SS/SF ones, gets
  its late finish from there ("open finish"); with "make open-ended activities critical"
  it gets its own early finish instead.
- FS and FF successors bound the late finish, SS and SF the late start; the earliest
  bound wins. Late start = late finish less the remaining duration; when a start-side
  bound pulls the late start earlier, the late finish moves with it. Finish On or Before,
  Finish On and Mandatory Finish bound the late finish; Start On or Before, Start On and
  Mandatory Start the late start.
- A start milestone's late dates are a start: an FS successor's late start of Monday 08:00
  gives Monday 08:00, and an open-ended start milestone sits on the project finish as it
  is. A finish milestone's late dates are a finish, so an SS successor's Monday 08:00 gives
  Friday 16:00. A task with zero remaining duration is read as a finish here.
- Completed work carries late dates for its predecessors' sake: the earliest its
  successors allow, taken as it is. A lag into completed work is not taken off (it was
  spent with the work).

**Float.** Total float is late finish − early finish (`FT_FF`), late start − early start
(`FT_SF`) or the smaller, in working hours on the activity's calendar. Free float is the
least working time, on the activity's own calendar, from each successor link's implied
date to the successor's early date; never negative; for an activity without successors,
the time to the project finish. With a single project, "calculate float based on finish
date of each project" and "opened projects" are the same thing.

**Refused files.** The engine declines to model, and the Critical Path Test is withheld,
when the file has: resource-dependent activities (`TT_Rsrc`, which schedule on resource
calendars); activities with external relationship dates (`external_early_start_date`,
`external_late_end_date`); relationships to activities outside the project; a logic
loop; suspend or resume dates on work that has not started (P6 allows them only on work in
progress); or no data date. The reason is shown in place of the check. **Warnings, not refusals.** Some things change nothing the engine computes, and it says so
beside the result (`recalculation.warnings`) instead of declining the file. The multiple float
path option (`enable_multiple_longest_path_calc`, or `float_path` set on activities) changes
which paths P6 reports and never a date: dates and float are still compared and only the longest
path is reported. The engine never writes a file, so it does not refuse a file with `float_path` data (on activities or
relationships): a program that writes recalculated dates back has to decline one, because it would have to carry the
path numbers (XERlock's writer does). A suspend date with no resume date, or a resume
date with no suspend date, is ignored, as P6 ignores it (Ron Winter, *The Inner Workings of P6*),
and the warning names how many activities it concerns.

**Settings the engine does not model, or assumes.** None is silent; each is a warning naming it.
`sched_use_project_end_date_for_float` on: late dates anchor on the project's Must Finish By date when it is set
(verified: every export compared has it on, and the one with a Must Finish By date needs it: 0 differences with,
65 without). Off: **not modelled**, warned; no export with it off has been compared. An unknown float type or
lag calendar value is warned, and the engine's fallback (smaller of start and finish float; the predecessor's
calendar) is named. A setting absent from the file (no float type, no lag calendar, no scheduling options) is
recorded as an assumption and warned; for the lag calendar the sources disagree on P6's own default (Oracle:
successor when none is selected; forensic sources: predecessor), so the assumption is declared, not hidden.

**Suspend and resume.** Work in progress with both a suspend date and a resume date has its
remaining work start no earlier than the resume date, in every progress mode (it is a date the
activity itself carries, like the data date, not a link); a resume date at or before the data date
changes nothing, and one in non-working time moves to the next working start. The rule is from
Winter's description and probe-tested on synthetic networks; it is **unverified** against a real
P6 export, because no file received so far uses it (0 of the 609 activities in the files checked).
Until a probe file exists it stays labelled unverified, as the engine's other unverified rules are.

**Calendar inheritance.** A project calendar names its base in `base_clndr_id`. On a real export
(a project calendar over a global one, 27 exceptions in each) the child's `clndr_data` already
carries every date exception of its base, and overrides some of their working periods: P6
materialises the inheritance when it exports, so the engine reads each calendar as it is and needs
no inheritance logic. If a file ever arrives whose child calendar lacks its base's exceptions, the
recalculation will show it as differences, which is the right outcome until that case is probed.

Resource levelling leaves no flag in a `.xer`; a levelled schedule shows up as
differences, which is the right outcome: its dates are not reproducible from logic.

**Critical Path Test (DCMA 12).** Only on a file with zero differences. Take the first
incomplete activity on the Longest Path that has a duration to extend (milestones have
none) and whose *finish* carries the path onward: a driving FS or FF link to a later
Longest Path activity, or the project finish itself. Where the path leaves an activity by
its start (an SS or SF link), a longer activity is expected to move nothing, so delaying it
would report a break that is not one; the test is about the continuity of the path, and a
start-driven chain is valid logic (its untied finish is DCMA 01's business). Add the test
delay, **600 working days** on that activity's calendar (a common
DCMA practice value; the caller sets it); reschedule in
memory. The project finish activity is the one without successors that finishes last.
The test **passes** when its early finish moved by the full delay, measured in working
time on the delayed activity's calendar. On failure, the activity named is the first
along the path whose own finish moved less than the delay: a constraint, or a successor
tied only by an SS link, is usually found there. When the activities from the delayed one
to the finish use unlike calendars, the same span of clock time reads differently on each
(holidays, work periods), so the test allows one working week and says so; with one
calendar along the path the match must be exact. All twelve development files pass the test.

## Microsoft Project (`opencpm.msp`)

`opencpm/msp.py` is a second CPM engine, with Microsoft Project's rules, on the same
format-free core as the P6 one (`opencpm/core.py`: result and link types, ordering,
the comparison, the Critical Path Test). A reader builds its input from the MSPDI elements,
decides what must be refused, runs the engine and compares the result with the
`Start`, `Finish`, `LateStart`, `LateFinish`, `TotalSlack` and `FreeSlack` Project stored,
task by task: dates to the minute, slack to 0.01 h of working time on the task's calendar
(the file stores tenths of a minute). Completed tasks are compared too (their actual
dates, slack 0); summary tasks roll up and are not. **Project is the oracle**: the engine
is trusted on a file only when it reproduces every stored value, and a difference is a
finding (an edit without a recalculation, or a feature the engine does not model), never
a tolerance. The sources are cited by file and line below.

**Sources.** The rules were taken (rules, not code) from MPXJ 16.10.0's
`org.mpxj.cpm.MicrosoftScheduler` and `MicrosoftSlackCalculator`, read at tag v16.10.0,
which MPXJ's author built by observing Project and which reproduce 31 of the 33 corpus
files in scope; from Microsoft's field pages (*Total Slack*, *Start Slack*, *Free Slack*,
*Late Finish*, *Deadline*, *Task Calendar*, the *Predecessors tab* of the Task Information
dialog, the *Tasks aren't scheduled as expected* troubleshooting page, the *OptionsSchedule*
and *OptionsCalculation* VBA references); and, for three rules MPXJ's working-time
tolerance hides, from the oracle files themselves. Each rule below says which.

**Rules.** Scheduled tasks are the active, non-summary tasks; logic on a summary task is
expanded to its leaf descendants (a summary predecessor of an SS or SF link stands for its
earliest-starting leaf, of an FS or FF link for every leaf; a summary successor for every
leaf). There is no data date: Project's passes never read the status date, and the
"move completed/remaining parts to the status date" options act when actuals are entered.

| Rule | What the engine does | Source |
|---|---|---|
| Start | A task without predecessors starts at the first working moment at or after the project `StartDate` (SNET at its date; FNET a duration before it). With predecessors, at the latest instant any link allows, moved to the next working start on the task's calendar; a milestone may sit at the end of a period (the Friday 17:00 rule) | MPXJ MS L251, L260, L1403-1412 |
| Links | FS: predecessor finish + lag. SS: predecessor start + lag (a finished predecessor: its actual start). FF: predecessor finish minus the successor's remaining duration, + lag, never before the project start. SF: the successor's **finish** is fixed at the predecessor's start + lag, exactly where that lands (a Monday 08:00 finish for a task ending where its predecessor starts), and its start is a full duration earlier | MPXJ MS L538-667; SF finish from mpp9relations.mpp and twins |
| Lag | On the successor's task calendar, else the project calendar; an elapsed lag on the clock; a percentage lag that share of the predecessor's duration | Microsoft, Predecessors tab: "If a successor uses a task calendar, lag time duration is based on that calendar; otherwise ... the project calendar"; MPXJ MS L955-996 |
| Duration | `Duration` in working time on the task's effective calendar; an elapsed duration (`DurationFormat` in elapsed units) on the clock | MPXJ MS L1198-1206, ProjectCalendar.getDate |
| Constraints (forward) | Honoured over logic: SNET and FNET hold the task back, **SNLT and FNLT pull it earlier** than its logic, MSO and MFO set the date; the constraint date is taken as it is. `HonorConstraints` is not read: Project writes 0 in every XML it saves and 1 is read from every `.mpp`, and the behaviour on the corpus is the honouring one (`slack9.mpp`) | Microsoft, "the Tasks will always honor their constraint dates setting overrides the task relationship links"; MPXJ MS L262-321 |
| Progress | A started task keeps its actual start and its **full** duration (actual finish when complete); logic does not move it and no status date does. An FNET constraint raises a started task's finish to its date | Microsoft, "If you entered a percent complete on a task, and the task has already started, you can't change the Start Date automatically"; MPXJ MS L323-353 |
| Late finish | The project finish (the latest early finish) for a task with no unfinished successor; else the earliest a successor allows: FS, the successor's calculated late start minus lag; FF, its late finish minus lag; SF, its late finish plus the predecessor's duration minus lag; SS, its late start read as a next-work-start on the predecessor's calendar minus lag, plus the predecessor's duration; capped at the project finish. MSO: date + duration; MFO: the date; SNLT and FNLT cap it; a **deadline** caps it. A late finish at a period's start becomes the previous period's end, **except for a zero-duration or elapsed task**, which keeps it where its successor's late start is | Microsoft, Late Finish and Start Slack pages; MPXJ MS L380-493; the zero-duration exception from the confidential oracle file, sf259.mpp and every zero-duration task at a project start in the corpus |
| Late start | Late finish minus the **remaining** duration. A finished task has its actual dates as late dates; a started task shows its actual start as late start, while its FS predecessors read the calculated one | MPXJ MS L464-491, L847 |
| ALAP | After the backward pass a second forward pass runs in which an ALAP predecessor feeds a non-ALAP successor from its late dates; an ALAP task shows its late dates as Start/Finish and has slack 0 | MPXJ MS L106-119, L1431-1434; SC L51-54 |
| Total slack | The smaller of start slack (late minus early start) and finish slack (late minus early finish), in working time on the task's calendar (on the clock for an elapsed duration); the finish slack once the task has started. A Must Start/Finish On task shows its constraint date but measures its slack from where logic puts it when that is later: `slack9.mpp` shows a Must Finish On milestone with all four dates on its constraint date and a total slack of -1 day, its predecessor finishing a day after the date | Microsoft, "the smaller value of the Late Finish minus the Early Finish field, and the Late Start minus the Early Start field"; Start Slack page, "If a task has an actual start date and a deadline, the start slack is 0"; MPXJ SC L135-199; the MSO/MFO reading from slack9.mpp |
| Free slack | 0 once finished; else the smallest, over the task's **own** unfinished successors, of the working time from this task's date to the successor's (FS finish to start, SS start to start, FF finish to finish, SF start to finish) on **this** task's calendar, minus the lag; the total slack when no successor is left; never negative, and **never more than the total slack** (slack9.mpp, where MPXJ's uncapped value differs from Project's). Only links written on the task count: a link inherited through its parent summary's logic schedules the task but leaves its free slack at its total slack, and a link the task itself has to a summary task is measured against the summary's rolled-up start (its earliest leaf) or finish | Microsoft, Free Slack page, "If the task has no successor tasks, free slack is the same as total slack"; Start Slack page, "The smaller of the start slack and finish slack amounts determines the amount of free slack available"; MPXJ SC L92-133; the own-link reading from Microsoft's "Project 2003 deployment" template (250 tasks, 75 summary links): 78 tasks whose only successors come through their parent summary store free slack equal to total slack, and 5 tasks linked to a summary store the gap to its earliest leaf, while every date and total slack matches |
| Levelling delay | A task's `LevelingDelay` is elapsed time added to the early start its logic gives (then the next working start); its predecessors' late finish comes from its late start less the delay. Validated only for an unstarted, unconstrained task whose predecessors are FS without lag (or none) and whose delayed start lands on a working start; any other levelled task is an uncovered rule (below). An assignment's levelling delay, in regular duration units, is refused | Microsoft, Leveling Delay fields: "the amount of time that a task or assignment is to be delayed from its early start date", "Task leveling delay is expressed in elapsed duration units, while assignment leveling delay is expressed in regular duration units"; Early Start page, "a task's leveling delay is also figured into the early start date"; Late Finish page, "If there is a leveling delay on the successor task, this delay is also figured into the date in the Late Finish field"; MPXJ MS L913-935 (elapsed conversion). Validated by one oracle file: a coursework schedule with 22 tasks, 4 in progress, a status date and one task delayed 18.7 elapsed days, which reproduces exactly; and five corpus fixtures (`*barstyle*.mpp`) with delays on tasks without predecessors |
| Critical | Shown as stored (`Critical`); Project's own rule is total slack at or below `CriticalSlackLimit`, not complete, auto-scheduled | MPXJ Task.calculateCritical L6820-6839 |

**Refused files** (reported with the reason; nothing is approximated):

| Refusal | Reason given | Why |
|---|---|---|
| Scheduled from finish (`ScheduleFromStart` 0) | the project is scheduled from its finish date; only start-date scheduling is modelled | No rule (MPXJ: unsupported); 6 corpus files, none with logic |
| Incomplete manually scheduled tasks | N manually scheduled tasks are incomplete: their dates are typed, not computed, so the schedule cannot be recalculated | MPXJ's pass-through rule reproduces 0 of the 6 corpus files refused only for this |
| Levelling delay on an assignment | N assignments carry a levelling delay in regular duration units, which the oracle has not validated | A task's delay is honoured (above); an assignment's is in working units on the assignment's calendar, with no oracle file |
| Split or contoured tasks | N tasks are split or contoured: the stored dates span more working time than the duration | Splits live in timephased data the reader does not keep; the longer span gives them away (an in-progress split also as `Resume` after `Stop` with working time between) |
| Recurring tasks | N recurring tasks: Project generates and constrains their occurrences itself | MPXJ: unsupported, though it reproduces the 3 corpus files refused only for this; revisited when a real file turns up |
| Inserted or external projects, cross-project links | N tasks or relationships belong to inserted or external projects: their dates come from another file | Dates from another file |
| Summary-task constraints | N summary tasks carry a constraint | MPXJ: unsupported; none in the corpus |
| `MultipleCriticalPaths` on | the project calculates multiple critical paths, a rule the oracle has not validated | MPXJ does not implement it, Microsoft's page names the option only, no corpus file with logic uses it |
| Resource-driven tasks | N tasks are scheduled by resource assignments on other working time than the task's, or with delayed or contoured assignments | A work resource (units > 0) whose calendar defines other working time than the task's effective calendar, an assignment levelling delay, or assignment dates off the task's. A resource on the same working time changes nothing: the stored `Duration` already embodies work and units. MPXJ reproduces none of the 7 corpus files refused only for this and all the files on the near side of the rule |
| No project `StartDate`; a logic loop | the project has no start date; logic loop through N tasks | Nothing to schedule from |

Not refusals: `HonorConstraints` (uninformative, above), a missing `StatusDate` (the passes
do not use it; the checks that need it stay "not checkable"), inactive tasks (ignored, as
Project ignores them).

**Uncovered rules.** Deadlines, ALAP, SNLT, FNLT, FNET and MSO constraints, constraints
on started tasks, elapsed durations, elapsed and percentage lags, relationships across
two calendars, and a levelling delay outside its validated case (a started or constrained
task, non-FS or lagged predecessors, or a delayed start off a working start) have a
documented rule (above) but no example in the oracle files. A file
that uses one is still recalculated and compared, since the comparison validates the rule
on that file, and the report lists the rules under `uncovered`; the Critical Path Test,
which applies the rules to a schedule the file never stored, is **withheld** until an
oracle file for the rule reproduces.

**Local oracle files** (`examples/*.mpp`, gitignored and never committed: two of
Microsoft's own Project templates and a third party's coursework schedule;
XERlock's development repository checks them when present and skips otherwise): *Commercial construction project plan*
(126 tasks, 176 links with lags), *Microsoft Office Project 2003 deployment* (250 tasks,
75 summary links) and the coursework file (22 tasks, 4 in progress, a status date, a
levelling delay) all reproduce with 0 differences and pass the Critical Path Test
exactly. The coursework file is the first oracle with both progress and a status date:
its started tasks keep their actual start and full duration, with `Stop`/`Resume` at
the status date and no working time between, exactly as the progress rule above says.

**What the oracle proved.** The coverage analysis in XERlock's development repository found
the corpus a thin oracle: 54 of its 749 Project files carry any relationship, and after
the refusals **33 files, 397 tasks and 237 links** are in scope (135 FS, 24 SS, 24 FF, 24
SF; 126 lagged links in days and weeks, 6 of them leads; 129 SNET and 3 MFO constraints; 8
milestones; 5 progressed files; Project 98 to 2019 in both formats). The engine reproduces
**32 of the 33** with 0 differences and passes the Critical Path Test on 31 (the other,
`slack9.mpp`, has no activity whose finish drives its Must-Finish-On milestone, so there
is nothing to delay). The one exception, `bug1.mpp`, a Project 2003 file, stores late
dates on two tasks three days later than any rule gives, which MPXJ misses too; it is
reported as a difference, as the product would, and excluded from the acceptance
criterion by name. The confidential real-world `.mpp` (51 tasks, 50 FS links, one
relationship on a summary task) reproduces with 0 differences and passes the test
exactly. Across the whole corpus the recalculation matches 554 files (32 with logic),
differs on 10 (bug1, a Project 2002 file whose started task stores late dates equal to its
early ones, the seven elapsed-duration fixtures whose working tasks store late finishes
two days before the project finish, and a cost-resource timephased file whose task starts
at a period's end), and refuses 185 with a reason (five files once refused for a task
levelling delay now match). What the corpus **cannot** prove is the
uncovered list above, progress beyond three tasks per file, and any file with both
progress and a status date. The per-file result is kept with the corpus, not in this library.

## Analyses on top of the engine

These read a computed schedule, or run the engine more than once. None changes a date the engine
computes. Each result carries a `basis` string saying what it is, and a program that shows the
number must show the basis with it. **Oracle status: none of them has an oracle**: P6 does not
store these quantities for comparison, except where a row says otherwise.

| Primitive | What it computes | Oracle |
|---|---|---|
| `paths.float_paths` | Driving chains numbered by lowest total float. Path 1 ends at the lowest-float activity with no unassigned driving successor (latest finish on a tie) and takes every driving predecessor back from it; path 2 does the same on what is left; up to a limit (P6 shows 20). Driving is the engine's own `driving_preds`. | Not verified: the numbering follows P6's published description of multiple float paths; no export with `float_path` data has been compared. |
| `drag.drag` | **Theoretical CPM drag**: the project finish's movement, in working hours of the default calendar, when one activity's remaining duration is set to zero (or to a declared crashed duration) and nothing else changes. Unlimited resources; **not a realisable saving**, because shortening an activity costs resources the engine refuses to model. | None: a counterfactual. The basis string is part of the result. |
| `redundant.redundant_links` | A relationship whose removal changes no early date, late date or float anywhere. A link that only gives a predecessor float is therefore *not* redundant. True of this schedule as it stands: other durations or constraints could make it bite. | None. |
| `redundant.logically_redundant` | The cheap, date-free test: a finish-to-start link that another chain of finish-to-start links (through at least one other activity, total lag at least this link's, no leads, no elapsed lags) already forces, whatever the durations. Other link types are never reported. What it reports, `redundant_links` agrees is date-neutral (a test pins this). 4,217 activities / 7,586 links: 371 found in about 2 s. | None. Sound by construction (durations are non-negative), not compared with P6. |
| `p6.schedule_logged` | The dates `schedule` gives, plus a `ScheduleLog`: engine, options in effect, refusal reason, warnings, and every place a rule moved a date (`actual_date_capped_at_data_date`, `held_to_planned_start`, `held_to_resume_date`). | The rules logged are the ones in the P6 section; the log only reports them. |
| `halfstep.half_step` | Splits the finish movement between two snapshots into **progress** (the earlier network with the later data date, status and actual dates) and **replanning** (revised remaining durations, logic, constraints, calendars, added and removed activities), the AACE half-step method with progress applied first. The intermediate input is returned. The other order splits differently. | None: a method's answer, not a measurement of cause. |
| `montecarlo.simulate` | Per activity: criticality index (share of iterations with float <= 0), sensitivity (Pearson correlation of its sampled duration with the finish) and a P10-P90 finish band. Independent triangular factors, seeded. | None: statistics under stated assumptions, not P6's QSRA. |
| `csvin` | Activities and relationships from two CSV tables. Refuses unreadable rows by name. | n/a |
