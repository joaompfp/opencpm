"""P6 XML in: the same engine input a .xer gives, from the readable elements."""

import pytest

from opencpm import pmxml

DAY = "<StandardWorkWeek>" + "".join(
    f"<StandardWorkHours><DayOfWeek>{d}</DayOfWeek><WorkTime><Start>08:00:00</Start><Finish>15:59:00</Finish></WorkTime></StandardWorkHours>"
    for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")) + "</StandardWorkWeek>"
XML = f"""<?xml version="1.0"?>
<APIBusinessObjects xmlns="http://xmlns.oracle.com/Primavera/P6/V8.3/API/BusinessObjects">
 <Calendar><ObjectId>1</ObjectId><Name>5 day</Name><Type>Global</Type><IsDefault>1</IsDefault><HoursPerDay>8</HoursPerDay><HoursPerWeek>40</HoursPerWeek>{DAY}</Calendar>
 <Project><ObjectId>10</ObjectId><Id>P</Id><Name>P</Name><DataDate>2026-03-02T08:00:00</DataDate><ActivityDefaultCalendarObjectId>1</ActivityDefaultCalendarObjectId>
  <WBS><ObjectId>20</ObjectId><Code>W</Code><Name>W</Name></WBS>
  <Activity><ObjectId>100</ObjectId><Id>A</Id><Name>A</Name><WBSObjectId>20</WBSObjectId><CalendarObjectId>1</CalendarObjectId><Status>Not Started</Status><Type>Task Dependent</Type><RemainingDuration>16</RemainingDuration><PlannedDuration>16</PlannedDuration></Activity>
  <Activity><ObjectId>101</ObjectId><Id>B</Id><Name>B</Name><WBSObjectId>20</WBSObjectId><CalendarObjectId>1</CalendarObjectId><Status>Not Started</Status><Type>Task Dependent</Type><RemainingDuration>8</RemainingDuration><PlannedDuration>8</PlannedDuration></Activity>
  <Relationship><ObjectId>1</ObjectId><PredecessorActivityObjectId>100</PredecessorActivityObjectId><SuccessorActivityObjectId>101</SuccessorActivityObjectId><Type>Finish to Start</Type><Lag>0</Lag></Relationship>
 </Project>
</APIBusinessObjects>""".encode()


def test_the_elements_become_the_tables_a_xer_has():
    r = pmxml.read_tables(XML)
    assert [t["task_code"] for t in r.tables["TASK"]] == ["A", "B"]
    assert r.tables["TASKPRED"][0]["pred_type"] == "PR_FS" and r.tables["TASK"][0]["status_code"] == "TK_NotStart"
    assert r.tables["PROJECT"][0]["last_recalc_date"] == "2026-03-02 08:00"
    assert r.calendars[0]["weekdays"]["2"] == [{"start": "08:00", "finish": "16:00"}]


def test_the_engine_schedules_it():
    r = pmxml.recalculate(XML)
    assert str(r.dates[100].es) == "2026-03-02 08:00:00" and str(r.dates[101].es) == "2026-03-04 08:00:00"


@pytest.mark.parametrize("bad, message", [(b"<a><b></a>", "not well-formed"), (b"<Foo/>", "not a Primavera P6 XML")])
def test_files_that_are_not_p6_xml_are_named(bad, message):
    with pytest.raises(ValueError, match=message):
        pmxml.read_tables(bad)


def test_a_file_with_no_project_is_refused():
    with pytest.raises(ValueError, match="No projects"):
        pmxml.read_tables(b'<APIBusinessObjects xmlns="x"/>')
