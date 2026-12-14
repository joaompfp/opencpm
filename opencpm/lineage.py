"""
Compare by identity: what changed between two states of the same document.

A UUID never changes while a document lives, so two states that share a project UUID (a stored
document and what became of it, or a replay and its base) can be compared object by object with
no matching by code or name. Two documents with different project UUIDs have no lineage, and the
comparison is refused: matching them would be a guess, and Compare by code is the way to do it.

    d = lineage.diff(before, after)
    d.added, d.removed          # uuids
    d.changed                   # {uuid: {field: (was, now)}}
"""

from dataclasses import dataclass, field

from opencpm import model
from opencpm.opbase import OpError

KINDS = ("calendars", "wbs", "activities", "relationships")


@dataclass
class Diff:
    added: dict = field(default_factory=dict)       # kind -> [uuid]
    removed: dict = field(default_factory=dict)
    changed: dict = field(default_factory=dict)     # kind -> {uuid: {field: (was, now)}}
    settings: dict = field(default_factory=dict)    # {field: (was, now)}
    project: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(any(self.added.values()) or any(self.removed.values()) or any(self.changed.values())
                    or self.settings or self.project)


def _fields(a: dict, b: dict) -> dict:
    return {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}


def diff(before: model.Document, after: model.Document) -> Diff:
    if before.project.id != after.project.id:
        raise OpError("these documents are not states of the same document (their project ids differ): "
                      "there is no identity to compare by")
    d = Diff()
    for kind in KINDS:
        old = {o.id: o for o in getattr(before, kind)}
        new = {o.id: o for o in getattr(after, kind)}
        d.added[kind] = [u for u in new if u not in old]
        d.removed[kind] = [u for u in old if u not in new]
        d.changed[kind] = {u: f for u in new if u in old and (f := _fields(old[u].fields, new[u].fields))}
        # What lives beside the row: a relationship's ends and a calendar's pattern are not columns.
        for u in new:
            if u in old and u not in d.changed[kind]:
                extra = _beside(old[u], new[u])
                if extra:
                    d.changed[kind][u] = extra
            elif u in old:
                d.changed[kind][u].update(_beside(old[u], new[u]))
    d.settings = _fields(before.settings, after.settings)
    d.project = _fields(before.project.fields, after.project.fields)
    return d


def _beside(a, b) -> dict:
    out = {}
    for attr in ("pred", "succ", "type", "lag_hrs", "weekdays", "exceptions", "parent", "wbs", "calendar"):
        if hasattr(a, attr) and getattr(a, attr) != getattr(b, attr):
            out[f"({attr})"] = (getattr(a, attr), getattr(b, attr))
    return out
