# Changelog

A rule change always gets an entry here, so a program that pins a tag can read what moves when it
upgrades.

## 0.7.0

Settings the engine ignored or assumed are now named (XERlock#139, Phase 0). No date changes.

- `Options.use_project_end_for_float`: the flag was read and never reached the engine. On is what the engine does
  (verified on every export compared); off is warned by name, not modelled.
- Unknown float type and lag calendar values are warned, not defaulted in silence. `Options.assumed` records what a
  file did not state (float type, lag calendar, progress mode) and `warnings` says it.
- `float_path_data` is true when the numbers sit on activities or relationships; the doc now says the engine does
  not refuse, the writer does (it said "see refusal_reason", which never checked it).
- `msp.schedule_logged`, the Project engine's counterpart of `p6.schedule_logged`.
- `montecarlo.triangular` and `montecarlo.percentile` are public: the one sampling and percentile definition
  XERlock's risk simulation now shares.

## 0.6.0

- `pmxml`: Primavera P6 XML in. `read_tables` maps the XML onto the tables a .xer has (the mapping XERlock's
  reader had, now here and used by it), `recalculate` runs the engine on it. `xer.recalculate_tables` is the shared
  step for both formats. Not yet: SDEF.

## 0.5.0

- `redundant.logically_redundant`: finish-to-start links already forced by another chain, whatever the durations;
  needs no dates and runs in about 2 s on 4,217 activities (the exact `redundant_links` reschedules once per link).

## 0.4.0

Phase 1 of the roadmap (#2). New modules, no change to any date the engine computes.

- `paths`: multiple float paths, numbered by proximity to critical, with their driving links.
- `drag`: theoretical CPM drag, optionally to a declared crashed duration; every result carries its basis
  (no resources, not a realisable saving).
- `redundant`: relationships whose removal changes no date.
- `p6.schedule_logged` and `core.ScheduleLog`: the options in effect, refusal, warnings and the rules applied,
  as data.
- `halfstep`: split of finish movement between two snapshots into progress and replanning.
- `montecarlo`: criticality index, sensitivity and uncertainty band per activity.
- `csvin`: activities and relationships from CSV.
- Not yet: the P6 XML reader (XERlock's `pmxml.py` still lives there), SDEF.

## 0.3.0

- The library is now the canonical engine: XERlock deletes its own copies of `p6`, `msp`, `core` and
  `worktime` and imports these. No rule changed in this release.
- `py.typed`, so a consumer's type checker reads the annotations.
- `docs/RULES.md` rewritten for this repository's layout (it still pointed at XERlock's paths).
  Every rule keeps its label of verified against the tool's output, or not.

## 0.2.0

- Replaced the prototype with the engine XERlock had grown (P6 and Microsoft Project), with the tests,
  the rules document and the findings against real exports.
- P6: an actual date after the data date counts as the data date; unstarted work waits for the
  project's planned start.
