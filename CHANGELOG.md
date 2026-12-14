# Changelog

A rule change always gets an entry here, so a program that pins a tag can read what moves when it
upgrades.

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
