"""CSV readers: two plain tables into engine input, loud about anything unreadable."""

import pytest

from opencpm.csvin import CsvError, read_activities, read_relationships
from opencpm.p6 import Options, schedule
from tests.test_cpm import CAL, CALS, DD

ACTS = "id,duration_days,status\n1,2,\n2,1,\n3,0,complete\n"
RELS = "pred,succ,type,lag_days\n1,2,FS,1\n"


def test_two_tables_schedule():
    tasks = read_activities(ACTS, calendar_id="5d")
    links = read_relationships(RELS, tasks)
    d = schedule(tasks, links, CALS, CAL, Options(data_date=DD))
    # 2 days Mon-Tue, a 1-day lag, then 1 day: Thursday.
    assert d[2].es.day == 5 and d[3].es is not None


def test_status_and_actuals_are_read():
    t = read_activities("id,duration_days,status,start\n1,5,active,2026-03-02T08:00\n", calendar_id="5d")[0]
    assert t.status == "TK_Active" and t.act_start.hour == 8 and t.remaining_hrs == 40


@pytest.mark.parametrize("acts, rels, message", [
    ("id\n1\n", None, "missing column duration_days"),
    ("id,duration_days\nx,1\n", None, "line 2"),
    ("id,duration_days\n1,1\n1,2\n", None, "appears twice"),
    ("id,duration_days\n1,abc\n", None, "not a number"),
    ("id,duration_days,status\n1,1,paused\n", None, "status"),
    ("id,duration_days\n1,1\n", "pred,succ\n1,9\n", "not in the activities table"),
    ("id,duration_days\n1,1\n2,1\n", "pred,succ,type\n1,2,XX\n", "not FS, SS, FF or SF"),
])
def test_unreadable_input_is_named(acts, rels, message):
    with pytest.raises(CsvError, match=message):
        tasks = read_activities(acts)
        if rels:
            read_relationships(rels, tasks)
