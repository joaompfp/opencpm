"""
Shared libraries: calendars kept once, adopted by identity and version.

A library has a UUID of its own and a version. The calendars in it keep the UUIDs they were
published with, so an activity that points at a calendar keeps pointing at it when the library is
adopted again at a newer version: the pattern is replaced, never the calendar. Adopting is a
logged operation (`adopt_library`) carrying the whole library, so a replay needs nothing else.

Adopting never deletes a calendar, never changes which one is the default, and is refused when
the document already holds that version or a newer one.

    lib = library.publish(doc, "shop-calendars", 1, names=["5-day week"])
    ops.apply(other, {"op": "adopt_library", "library": lib})
"""

import copy

from opencpm import model
from opencpm.opbase import OpError, _next_key


def publish(doc: model.Document, library_id: str, version: int, names=None) -> dict:
    """A library of the document's calendars (all, or the named ones), as a plain dict."""
    if not isinstance(version, int) or version < 1:
        raise OpError("a library version is a whole number, from 1")
    picked = [c for c in doc.calendars if names is None or c.name in names]
    if names is not None and len(picked) != len(set(names)):
        missing = sorted(set(names) - {c.name for c in picked})
        raise OpError(f"no such calendar: {', '.join(missing)}")
    if not picked:
        raise OpError("a library needs at least one calendar")
    return {"id": library_id, "version": version, "calendars": [
        {"id": c.id, "name": c.name, "weekdays": copy.deepcopy(c.weekdays), "exceptions": copy.deepcopy(c.exceptions)}
        for c in picked]}


def _check(lib) -> None:
    if not isinstance(lib, dict) or not lib.get("id") or not isinstance(lib.get("version"), int) or lib["version"] < 1:
        raise OpError("not a library: it needs an id and a version")
    ids = [c.get("id") for c in lib.get("calendars") or []]
    if not ids or not all(ids) or len(set(ids)) != len(ids):
        raise OpError("a library's calendars each need a distinct id")


def adopt(doc: model.Document, op: dict, new_id=None) -> dict:
    lib = op.get("library")
    _check(lib)
    have = doc.libraries.get(lib["id"], 0)
    if lib["version"] <= have:
        raise OpError(f"the document already holds library {lib['id']} at version {have}; "
                      f"version {lib['version']} adds nothing")
    from opencpm.ops_structure import _periods     # the same checks a calendar edit gets
    for c in lib["calendars"]:
        if set(c.get("weekdays", {})) - set("1234567"):
            raise OpError(f"calendar {c.get('name')!r}: a weekday is 1 to 7")
        for ps in [*c.get("weekdays", {}).values(), *[e.get("periods", []) for e in c.get("exceptions", [])]]:
            _periods(ps)
    added, updated = [], []
    for c in lib["calendars"]:
        mine = next((x for x in doc.calendars if x.id == c["id"]), None)
        if mine is None:
            key = _next_key(doc.calendars)
            row = {"clndr_id": key, "clndr_name": c["name"], "default_flag": "N", "clndr_data": ""}
            doc.calendars.append(model.Calendar(c["id"], model.Source("library", "CALENDAR", key), row, c["name"],
                                                copy.deepcopy(c["weekdays"]), copy.deepcopy(c["exceptions"]), False))
            added.append(c["id"])
        else:
            mine.weekdays, mine.exceptions = copy.deepcopy(c["weekdays"]), copy.deepcopy(c["exceptions"])
            mine.name, mine.fields["clndr_name"], mine.fields["clndr_data"] = c["name"], c["name"], ""
            updated.append(c["id"])
    doc.libraries[lib["id"]] = lib["version"]
    return {**op, "was_version": have, "added": added, "updated": updated}
