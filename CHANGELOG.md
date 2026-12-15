# Changelog

A rule change always gets an entry here, so a program that pins a tag can read what moves when it
upgrades.

## 0.12.0

MSPDI read into the native document (XERlock#139, section 3). No date changes.

- `opencpm.translate_mspdi_in.from_mspdi(xml, data_date=None)` returns `(document, loss)`. It reads calendars (a derived
  calendar inherits its base's weekdays and exceptions; dated exceptions expand to single days), the outline as WBS
  elements, tasks with duration, remaining work, actual dates and constraints, and links with type and lag.
- What it cannot read it refuses by name (`OpError`) and never approximates: a project scheduled from its finish, a
  duration or lag in elapsed or percent units, a link to a summary task or to a task not in the file, a working day with
  no working times, calendars that inherit from each other in a loop, a constraint without its date, a file with no
  status date and none given, elapsed or percent duration formats, a recurring calendar exception, a summary task with
  predecessor links.
- An inactive task (`Active 0`) is left out with its links, and the Loss counts them: Microsoft Project does not schedule it.
- Calendar exceptions are read from `Calendar/Exceptions/Exception` (what Project 2007 and later write; when the list holds
  anything it is the one read, as MPXJ does) and from the legacy `DayType 0` week days.
- The `Loss` says what the document is not: it schedules under the rules the library models for **Primavera P6, not
  Microsoft Project's own**, so a date calculated from it can differ from Project's; the file carries none of P6's
  scheduling options, so the engine's assumed defaults apply and are named; Project's calculated dates and slack are not
  read; every milestone is read as a start milestone (MSPDI does not tell them apart).
- Checked by reading back what `to_mspdi` writes (same structure; the same placement once the same settings are set) and by
  a fuzz that replaces any field with junk: the reader returns a document or raises `OpError`, nothing else.

## 0.11.0

The document written as MSPDI (XERlock#139, section 3). No date changes.

- `opencpm.translate_mspdi.to_mspdi(doc)` writes the XML Microsoft Project opens: calendars with their exceptions, the
  WBS as summary tasks, tasks with durations, constraints and actual dates, links with type and lag, the data date as the
  status date. Written, not read: reading a Project file stays XERlock's reader, which is how the output is checked.
- The `Loss` says what the file does not claim: **no calculated dates are written** (Microsoft Project calculates them
  when it opens the file, under its own rules, and they can differ from XERlock's), nothing here has been opened in
  Microsoft Project, mandatory constraints are written as Must Start/Finish On (the nearest MSPDI has), percent complete
  is derived from the remaining and original durations, and what is outside the project, unrepresentable or dropped.

## 0.10.0

The rest of the editing and the other translators (XERlock#139, sections 2 and 3). No date changes: the engine is
untouched; what is new edits the document it is fed from.

- `opencpm.ops` gains the operations an editor needs. Progress: `set_data_date`, `set_actual_start`,
  `set_actual_finish`, `set_percent_complete`, `set_constraint`, with P6's rules (an actual date cannot lie after the
  data date; no percent by units; a start constraint on started work is allowed and the log marks it
  `ignored_by_p6`). Structure: `add_wbs`, `move_activity`. Calendars: `add_exception`, `remove_exception`,
  `set_weekday`; an edited calendar's stored text is emptied and `to_xer` writes it again from the pattern, saying so.
  Every operation is checked whole and refused by name before it changes anything (a 3000-call fuzz holds that).
- `opencpm.lineage.diff(before, after)`: Compare by identity. What was added, removed and changed between two states
  of one document, by UUID, so a rename is a change and not a removal plus an addition. Documents with different
  project ids have no lineage and the comparison is refused.
- `opencpm.library` and the `adopt_library` operation: calendars published once with an id and a version and adopted
  by UUID. Adopting replaces a calendar's pattern, never the calendar, so what points at it keeps pointing; it never
  deletes a calendar or moves the default, and is refused when the document already holds that version or a newer one.
- `opencpm.translate_csv`: `from_csv` (two tables plus the data date a CSV does not carry) and `to_csv`, with a `Loss`
  naming what two tables cannot hold.
- Schema 2: `Document.libraries` records the library versions adopted. A schema 1 document migrates to it.

## 0.9.0

The rest of the native document (XERlock#139, section 2). No date changes.

- `opencpm.store`: the document at rest as canonical JSON (same document, same bytes), with a schema version and
  step-by-step migrations. A document from a newer schema is refused, not half-read.
- `opencpm.ops`: the only way a document is edited. `set`, `add_activity`, `delete_activity`, `link`, `unlink`,
  `set_setting`; each is checked whole and refused by name (OpError) before it changes anything, and is logged as
  applied, with the value a change replaced. `replay(base, log)` gives the same document. A link that would close a
  loop is refused.
- `opencpm.translate`: `.xer` in and out of the document. `to_xer` returns the text and a `Loss`: tables the source had
  and the document never held, calendars whose text had to be generated from a working pattern (P6 XML), activities
  created here, values whose tab or line break had to become a space. Every column of the six tables survives a round
  trip, and a P6 XML file written as .xer recalculates to the same dates.
- `Document.log` and `Document.dropped` (rows of other projects of a file are counted too, as `TASK (other projects)`).
- `set` may give a created activity the optional columns the engine reads (constraints, actual dates, expected finish).

## 0.8.0

The native document, read-only first step (XERlock#139, section 2). No date changes.

- `opencpm.model`: a schedule as objects with their own UUID (project, WBS, activity, relationship, calendar). The
  file's keys (`task_id`, `wbs_id`) are kept as provenance (`source`) and the file's row stays on each object
  verbatim (`fields`), so reading a file in loses nothing. A repeated activity code is two activities.
- `Document.projection()` derives the engine's input from the document, with the mapping between engine ids and
  UUIDs. It hands the kept rows to `xer.engine_input`, so there is one mapping from rows to engine input; every
  sample file recalculates identically from the document.
- `from_tables(..., patterns=read.calendars)` carries P6 XML calendar patterns into the document (they are not in the tables).
- `xer.pick_project` is the one place that chooses the project of a file (the one with most activities).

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
