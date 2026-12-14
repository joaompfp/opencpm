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


def test_a_file_without_scheduling_options_names_every_assumption():
    from opencpm.xer import engine_input
    tasks, links, opts = engine_input([], [], {"proj_id": "1", "last_recalc_date": "2026-03-02 08:00"}, {})
    assumed = dict(opts.assumed)
    assert set(assumed) == {"float type", "relationship lag calendar", "progress mode"}


def test_the_float_path_flag_reads_activities_and_relationships():
    from opencpm.xer import engine_input
    proj = {"proj_id": "1", "last_recalc_date": "2026-03-02 08:00"}
    on_task = engine_input([{"proj_id": "1", "task_id": "1", "float_path": "2"}], [], proj, {"sched_float_type": "FT_FF"})[2]
    on_pred = engine_input([{"proj_id": "1", "task_id": "1"}], [{"proj_id": "1", "float_path": "1", "pred_task_id": "1", "task_id": "1"}], proj, {})[2]
    assert on_task.float_path_data and on_pred.float_path_data
