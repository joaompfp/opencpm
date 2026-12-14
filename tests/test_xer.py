"""A .xer file in, the engine's dates out, compared with what the file stored."""

from pathlib import Path

from opencpm import p6, xer

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"


def read(path):
    return path.read_text(encoding="cp1252")


def test_the_sample_is_reproduced_exactly():
    r = xer.recalculate(read(SAMPLE))
    assert r.stored and r.differences == []


def test_every_stored_activity_gets_dates():
    r = xer.recalculate(read(SAMPLE))
    assert set(r.stored) <= set(r.dates)
    assert all(d.es is not None and d.ef is not None for d in r.dates.values())


def test_an_unknown_project_is_refused():
    import pytest
    with pytest.raises(ValueError):
        xer.recalculate(read(SAMPLE), project_id="no-such-project")


def test_the_tables_are_read_verbatim():
    tables = xer.parse_tables(read(SAMPLE))
    assert tables["TASK"] and "task_code" in tables["TASK"][0]
    assert p6.COMPLETE == "TK_Complete"


def test_the_default_project_is_the_one_with_the_activities():
    # An empty project in front of the real one must not be the one recalculated.
    lines = read(SAMPLE).split("\n")
    at = lines.index("%T\tPROJECT") + 2          # the project's own %R row
    empty = lines[at].split("\t")
    real_id = empty[1]
    empty[1] = "999999"
    lines.insert(at, "\t".join(empty))
    assert xer.recalculate("\n".join(lines)).project_id == real_id
