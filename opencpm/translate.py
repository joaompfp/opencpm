"""
Translators: a .xer in and out of the native document, with what is lost said in words.

A .xer is a relational dump; the document holds the six tables the engine and an editor need
(calendars, project, WBS, activities, relationships, schedule options) and declares the
rest of the file as dropped on the way in. Writing a .xer from the document therefore never
claims more than it has: the `Loss` that comes with the text lists what the file will not
contain.

    doc = translate.from_xer(open("a.xer", encoding="cp1252").read())
    text, loss = translate.to_xer(doc)
    loss.notes              # what is not in `text`
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from opencpm import model, xer

_EPOCH = date(1899, 12, 30)
# Table order a .xer is written in; CALENDAR first because activities point at it.
WRITTEN = ("CALENDAR", "PROJECT", "PROJWBS", "TASK", "SCHEDOPTIONS", "TASKPRED")


@dataclass
class Loss:
    """What a translation does not carry."""
    dropped_tables: dict = field(default_factory=dict)    # tables the source had and the document never held
    notes: list = field(default_factory=list)             # in words

    def __bool__(self) -> bool:
        return bool(self.dropped_tables or self.notes)


def from_xer(text: str, project_id: Optional[str] = None, **kw) -> model.Document:
    return model.from_tables(xer.parse_tables(text), project_id, **kw)


def calendar_blob(weekdays: dict, exceptions: list) -> str:
    """The `clndr_data` text for a calendar given as a working pattern (the inverse of
    xer.parse_calendar_data), for a calendar that came from a format that has no such text."""
    def periods(ps):
        inner = "".join(f"(0||{i}(s|{p['start']}|f|{p['finish']})())" for i, p in enumerate(ps))
        return f"({inner})"

    days = "".join(f"(0||{d}()({periods(weekdays.get(str(d), [])) [1:-1]}))" for d in range(1, 8))
    exc = "".join(f"(0||{i}(d|{(date.fromisoformat(e['date']) - _EPOCH).days})({periods(e['periods'])[1:-1]}))"
                  for i, e in enumerate(exceptions))
    return f"(0||CalendarData()((0||DaysOfWeek()({days}))(0||Exceptions()({exc}))))"


def _clean(value, changed: list) -> str:
    text = str(value)
    flat = text.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    if flat != text:
        changed.append(1)
    return flat


def _table(name: str, rows: list, changed: list) -> list:
    fields: list = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    out = [f"%T\t{name}", "%F\t" + "\t".join(fields)]
    out += ["%R\t" + "\t".join(_clean(r.get(k, ""), changed) for k in fields) for r in rows]
    return out


def to_xer(doc: model.Document) -> tuple:
    """(the .xer text, the Loss). Rows are written as the document holds them, so a file read
    in and written out keeps every column of the six tables; calendars that came without a
    `clndr_data` get one generated from their working pattern."""
    loss = Loss(dict(doc.dropped))
    generated = 0
    cal_rows = []
    for c in doc.calendars:
        row = dict(c.fields)
        if not row.get("clndr_data"):
            row["clndr_data"] = calendar_blob(c.weekdays, c.exceptions)
            generated += 1
        cal_rows.append(row)
    if generated:
        loss.notes.append(f"{generated} calendar(s) had no stored text (P6 XML keeps the working pattern apart, and an edit empties the text): "
                          "the text is generated from the pattern")
    native = sum(1 for a in doc.activities if a.source.format == "native")
    if native:
        loss.notes.append(f"{native} activit{'y was' if native == 1 else 'ies were'} created here, not read from a file: "
                          "columns the document does not know are left empty")
    if doc.project.source.format not in ("xer",):
        loss.notes.append(f"the project was read from {doc.project.source.format}: columns that format has no "
                          "counterpart for are empty")
    tables = {"CALENDAR": cal_rows, "PROJECT": [doc.project.fields],
              "PROJWBS": [w.fields for w in doc.wbs], "TASK": [a.fields for a in doc.activities],
              "SCHEDOPTIONS": [doc.settings] if doc.settings else [],
              "TASKPRED": [r.fields for r in doc.relationships]}
    changed: list = []
    lines = ["ERMHDR\t15.2\t" + date.today().isoformat() + "\tProject\tADMIN\topencpm\tdbxDatabaseNoName\tProject Management\tEUR"]
    for name in WRITTEN:
        if tables[name]:
            lines += _table(name, tables[name], changed)
    if changed:
        loss.notes.append(f"{len(changed)} value(s) held a tab or line break, which a .xer cannot carry: written as a space")
    lines.append("%E")
    return "\n".join(lines) + "\n", loss
