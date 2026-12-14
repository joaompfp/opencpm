"""The document at rest: canonical, versioned, migratable."""

import itertools
from pathlib import Path

import pytest

from opencpm import model, store, xer

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"


def doc():
    n = itertools.count(1)
    t = xer.parse_tables(SAMPLE.read_text(encoding="cp1252"))
    return model.from_tables(t, new_id=lambda: f"u{next(n)}")


def test_a_document_survives_a_round_trip_whole():
    d = doc()
    assert store.loads(store.dumps(d)) == d


def test_the_same_document_writes_the_same_bytes():
    assert store.dumps(doc()) == store.dumps(doc())
    assert store.dumps(doc()).endswith("}\n")


def test_what_the_file_held_that_the_document_does_not_is_recorded():
    t = xer.parse_tables(SAMPLE.read_text(encoding="cp1252"))
    t["RSRC"] = [{"rsrc_id": "1"}] * 3
    assert model.from_tables(t).dropped == {"RSRC": 3}


def test_a_newer_schema_is_refused_not_half_read():
    d = store.to_dict(doc())
    d["schema_version"] = model.SCHEMA_VERSION + 1
    import json
    with pytest.raises(ValueError, match="reads up to"):
        store.loads(json.dumps(d))


def test_a_version_1_document_is_migrated_to_the_current_schema():
    import json
    d = store.to_dict(doc())
    del d["libraries"]
    d["schema_version"] = 1
    out = store.loads(json.dumps(d))
    assert out.schema_version == model.SCHEMA_VERSION and out.libraries == {}


def test_migrations_run_one_step_at_a_time(monkeypatch):
    import json
    d = store.to_dict(doc())
    monkeypatch.setattr(model, "SCHEMA_VERSION", model.SCHEMA_VERSION + 1)
    monkeypatch.setitem(store.MIGRATIONS, model.SCHEMA_VERSION - 1, lambda x: {**x, "dropped": {"migrated": 1}})
    out = store.loads(json.dumps(d))
    assert out.schema_version == model.SCHEMA_VERSION and out.dropped == {"migrated": 1}


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"schema_version": 1}', '{"schema_version": "x"}', "not json"])
def test_what_is_not_a_document_is_named(text):
    with pytest.raises(ValueError, match="not an openCPM document"):
        store.loads(text)
