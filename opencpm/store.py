"""
The document at rest: canonical JSON with a schema version and migrations.

Canonical means the same document always writes the same bytes (sorted keys, fixed indent,
objects in document order), so a stored document diffs cleanly under version control. A
document written by a newer schema is refused rather than half-read; an older one is
migrated step by step to the current schema.

    text = store.dumps(doc)
    doc = store.loads(text)
"""

import json
from dataclasses import asdict
from typing import Callable

from opencpm import model

# schema version n -> function turning a version-n dict into a version-(n+1) dict
def _v1_to_v2(d: dict) -> dict:
    return {**d, "libraries": {}}      # version 2 records the shared libraries a document adopted


MIGRATIONS: dict[int, Callable[[dict], dict]] = {1: _v1_to_v2}


def to_dict(doc: model.Document) -> dict:
    return asdict(doc)


def from_dict(d: dict) -> model.Document:
    def obj(cls, o):
        return cls(**{**o, "source": model.Source(**o["source"])})

    return model.Document(
        project=obj(model.Project, d["project"]),
        settings=d["settings"],
        calendars=[obj(model.Calendar, o) for o in d["calendars"]],
        wbs=[obj(model.Wbs, o) for o in d["wbs"]],
        activities=[obj(model.Activity, o) for o in d["activities"]],
        relationships=[obj(model.Relationship, o) for o in d["relationships"]],
        schema_version=d["schema_version"],
        log=d["log"],
        dropped=d["dropped"],
        libraries=d["libraries"],
    )


def dumps(doc: model.Document) -> str:
    return json.dumps(to_dict(doc), sort_keys=True, indent=1, ensure_ascii=False) + "\n"


def loads(text: str) -> model.Document:
    try:
        d = json.loads(text)
        version = d["schema_version"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("not an openCPM document") from None
    if not isinstance(version, int) or version < 1:
        raise ValueError("not an openCPM document")
    if version > model.SCHEMA_VERSION:
        raise ValueError(f"the document is schema {version}; this openCPM reads up to {model.SCHEMA_VERSION}")
    while version < model.SCHEMA_VERSION:
        d = MIGRATIONS[version](d)
        version += 1
        d["schema_version"] = version
    try:
        return from_dict(d)
    except (KeyError, TypeError):
        raise ValueError("not an openCPM document") from None
