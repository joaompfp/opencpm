"""MSPDI read into the native document: what it reads, the round trip with the writer, and every named refusal."""

import itertools
from pathlib import Path

import pytest

from opencpm import model, p6, translate_mspdi, translate_mspdi_in, xer
from opencpm.opbase import OpError

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample-schedule.xer"


def fresh():
    n = itertools.count(1)
    return model.from_tables(xer.parse_tables(SAMPLE.read_text(encoding="cp1252")), new_id=lambda: f"u{next(n)}")


def mspdi(tasks="", calendars=None, extra="", status="2026-03-02T08:00:00"):
    cal = calendars if calendars is not None else (
        "<Calendars><Calendar><UID>1</UID><Name>Std</Name><IsBaseCalendar>1</IsBaseCalendar><WeekDays>"
        + "".join(f"<WeekDay><DayType>{d}</DayType><DayWorking>{1 if 2 <= d <= 6 else 0}</DayWorking>"
                  + ("<WorkingTimes><WorkingTime><FromTime>08:00:00</FromTime><ToTime>16:00:00</ToTime></WorkingTime></WorkingTimes>" if 2 <= d <= 6 else "")
                  + "</WeekDay>" for d in range(1, 8)) + "</WeekDays></Calendar></Calendars>")
    st = f"<StatusDate>{status}</StatusDate>" if status else ""
    return (f'<Project xmlns="http://schemas.microsoft.com/project"><Name>P</Name><ScheduleFromStart>1</ScheduleFromStart>'
            f"<CalendarUID>1</CalendarUID>{st}{extra}{cal}<Tasks>{tasks}</Tasks></Project>")


def task(uid, name, level=1, summary=0, dur="PT16H0M0S", extra="", links=()):
    return (f"<Task><UID>{uid}</UID><ID>{uid}</ID><Name>{name}</Name><OutlineLevel>{level}</OutlineLevel><Summary>{summary}</Summary>"
            f"<Duration>{dur}</Duration>{extra}"
            + "".join(f"<PredecessorLink><PredecessorUID>{p}</PredecessorUID><Type>{t}</Type><LinkLag>{lag}</LinkLag><LagFormat>7</LagFormat></PredecessorLink>"
                      for p, t, lag in links) + "</Task>")


OUTLINE = task(1, "All", 1, 1) + task(2, "A", 2) + task(3, "B", 2, links=[(2, 1, 4800)])


def test_a_small_file_is_read_with_its_logic_and_calendar():
    doc, loss = translate_mspdi_in.from_mspdi(mspdi(OUTLINE))
    assert [a.name for a in doc.activities] == ["A", "B"]
    assert [(r.type, r.lag_hrs) for r in doc.relationships] == [("PR_FS", 8.0)]       # 4800 tenths of a minute = 8 h
    assert doc.project.fields["last_recalc_date"] == "2026-03-02 08:00"
    assert doc.calendars[0].weekdays["2"] == [{"start": "08:00", "finish": "16:00"}] and doc.calendars[0].weekdays["1"] == []
    assert doc.activities[0].fields["remain_drtn_hr_cnt"] == "16"
    assert any("Primavera P6" in n for n in loss.notes), "the loss says whose rules the document schedules under"


def test_progress_and_constraints_are_read():
    t = task(1, "All", 1, 1) + task(2, "Done", 2, extra="<PercentComplete>100</PercentComplete><ActualStart>2026-03-02T08:00:00</ActualStart><ActualFinish>2026-03-03T16:00:00</ActualFinish>") \
        + task(3, "Going", 2, dur="PT40H0M0S", extra="<RemainingDuration>PT16H0M0S</RemainingDuration><PercentComplete>60</PercentComplete><ActualStart>2026-03-03T08:00:00</ActualStart>") \
        + task(4, "Held", 2, extra="<ConstraintType>4</ConstraintType><ConstraintDate>2026-04-01T08:00:00</ConstraintDate>")
    doc, _ = translate_mspdi_in.from_mspdi(mspdi(t))
    done, going, held = (a.fields for a in doc.activities)
    assert done["status_code"] == "TK_Complete" and done["remain_drtn_hr_cnt"] == "0"
    assert going["status_code"] == "TK_Active" and going["remain_drtn_hr_cnt"] == "16" and going["target_drtn_hr_cnt"] == "40"
    assert held["cstr_type"] == "CS_MSOA" and held["cstr_date"] == "2026-04-01 08:00"


def test_a_derived_calendar_inherits_its_base_and_dated_exceptions_expand():
    base = ("<Calendars><Calendar><UID>1</UID><Name>Base</Name><IsBaseCalendar>1</IsBaseCalendar><WeekDays>"
            + "".join(f"<WeekDay><DayType>{d}</DayType><DayWorking>1</DayWorking><WorkingTimes><WorkingTime><FromTime>08:00:00</FromTime><ToTime>16:00:00</ToTime></WorkingTime></WorkingTimes></WeekDay>" for d in range(2, 7))
            + "</WeekDays></Calendar><Calendar><UID>2</UID><Name>Site</Name><IsBaseCalendar>0</IsBaseCalendar><BaseCalendarUID>1</BaseCalendarUID><WeekDays>"
            "<WeekDay><DayType>0</DayType><DayWorking>0</DayWorking><TimePeriod><FromDate>2026-04-03T00:00:00</FromDate><ToDate>2026-04-05T23:59:00</ToDate></TimePeriod></WeekDay>"
            "<WeekDay><DayType>6</DayType><DayWorking>0</DayWorking></WeekDay></WeekDays></Calendar></Calendars>")
    doc, _ = translate_mspdi_in.from_mspdi(mspdi(OUTLINE, calendars=base))
    site = next(c for c in doc.calendars if c.name == "Site")
    assert site.weekdays["2"] == [{"start": "08:00", "finish": "16:00"}], "a weekday it does not state comes from the base"
    assert site.weekdays["6"] == [], "a weekday it states wins"
    assert [e["date"] for e in site.exceptions] == ["2026-04-03", "2026-04-04", "2026-04-05"]


@pytest.mark.parametrize("xml, message", [
    ("<nope/>", "not an MSPDI"),
    ("<Project", "not XML"),
    (mspdi(OUTLINE).replace("<ScheduleFromStart>1", "<ScheduleFromStart>0"), "scheduled from its finish"),
    (mspdi(OUTLINE, status=""), "no status date"),
    (mspdi(OUTLINE, calendars="<Calendars/>"), "no calendar"),
    (mspdi(task(1, "A", dur="P2D")), "not a working-time duration"),
    (mspdi(task(1, "A") + task(2, "B", links=[(1, 1, 0)]).replace("<LagFormat>7", "<LagFormat>8")), "elapsed or percent"),
    (mspdi(task(1, "A") + task(2, "B", links=[(9, 1, 0)])), "not a task in the file"),
    (mspdi(task(1, "All", 1, 1) + task(2, "A", 2) + task(3, "B", 2, links=[(1, 1, 0)])), "summary task"),
    (mspdi(task(1, "A") + task(1, "B")), "repeated"),
    (mspdi(task(1, "A", extra="<ConstraintType>4</ConstraintType>")), "needs a date"),
    (mspdi(task(1, "All", 1, 1)), "summary tasks only"),
    (mspdi(OUTLINE, calendars="<Calendars><Calendar><UID>1</UID><Name>X</Name><WeekDays><WeekDay><DayType>2</DayType><DayWorking>1</DayWorking></WeekDay></WeekDays></Calendar></Calendars>"), "gives no working times"),
    (mspdi(OUTLINE, calendars="<Calendars><Calendar><UID>1</UID><Name>X</Name><BaseCalendarUID>2</BaseCalendarUID></Calendar><Calendar><UID>2</UID><Name>Y</Name><BaseCalendarUID>1</BaseCalendarUID></Calendar></Calendars>"), "loop"),
])
def test_what_it_cannot_read_is_refused_by_name(xml, message):
    with pytest.raises(OpError, match=message):
        translate_mspdi_in.from_mspdi(xml)


def test_a_data_date_can_be_given_when_the_file_has_none():
    doc, _ = translate_mspdi_in.from_mspdi(mspdi(OUTLINE, status=""), data_date="2026-05-04 08:00")
    assert doc.project.fields["last_recalc_date"] == "2026-05-04 08:00"
    with pytest.raises(OpError, match="YYYY-MM-DD HH:MM"):
        translate_mspdi_in.from_mspdi(mspdi(OUTLINE, status=""), data_date="May")


def test_what_the_writer_writes_reads_back_to_the_same_schedule():
    """The round trip the writer promises: the same structure, and the engine, given each, places the work the same."""
    doc = fresh()
    xml, _ = translate_mspdi.to_mspdi(doc)
    back, _ = translate_mspdi_in.from_mspdi(xml)
    assert len(back.activities) == len(doc.activities) and len(back.wbs) == len(doc.wbs) and len(back.calendars) == len(doc.calendars)
    assert len(back.relationships) == len([r for r in doc.relationships if r.pred and r.succ])

    def placed(d):
        p = d.projection()
        dates = p6.schedule(p.tasks, p.links, p.calendars, p.default_calendar, p.options)
        return sorted((str(v.es), str(v.ef), v.tf) for t, v in dates.items() if v.es is not None and v.es != v.ef)      # milestones: see below

    # MSPDI holds none of P6's scheduling options, so the read document assumes the engine's defaults (and says so in
    # its Loss); with the same settings set on it the two place the work identically.
    assert placed(back) != placed(doc), "the sample's progress mode is not the assumed one, so the settings matter"
    back.settings = dict(doc.settings)
    assert placed(back) == placed(doc)


def test_every_milestone_is_read_as_a_start_milestone_and_the_loss_says_so():
    doc, loss = translate_mspdi_in.from_mspdi(mspdi(task(1, "All", 1, 1) + task(2, "M", 2, dur="PT0H0M0S", extra="<Milestone>1</Milestone>")))
    assert doc.activities[0].fields["task_type"] == "TT_Mile"
    assert any("start milestone" in n for n in loss.notes)


def test_damaged_files_are_refused_by_name_never_with_a_crash():
    """Fuzz: whatever a field is replaced by, the reader returns a document or raises OpError, nothing else."""
    import random
    import re
    xml, _ = translate_mspdi.to_mspdi(fresh())
    spots = list(re.finditer(r">([^<>\s][^<>]*)</", xml))
    rng = random.Random(7)
    junk = ["", "x", "-1", "PT", "P1D", "9999999999", "2026-13-45T00:00:00", "1e999", "24:00:00", "99:99:99", "NaN"]
    for _ in range(400):
        m = rng.choice(spots)
        bad = xml[:m.start(1)] + rng.choice(junk) + xml[m.end(1):]
        try:
            translate_mspdi_in.from_mspdi(bad)
        except OpError:
            pass


def _cal_with(exceptions_xml, legacy_xml=""):
    days = "".join(f"<WeekDay><DayType>{d}</DayType><DayWorking>1</DayWorking><WorkingTimes><WorkingTime><FromTime>08:00:00</FromTime><ToTime>16:00:00</ToTime></WorkingTime></WorkingTimes></WeekDay>" for d in range(2, 7))
    return (f"<Calendars><Calendar><UID>1</UID><Name>Std</Name><IsBaseCalendar>1</IsBaseCalendar><WeekDays>{days}{legacy_xml}</WeekDays>"
            f"{exceptions_xml}</Calendar></Calendars>")


def _exc(frm, to, working=0, type_="1", extra=""):
    return (f"<Exception><EnteredByOccurrences>0</EnteredByOccurrences><TimePeriod><FromDate>{frm}T00:00:00</FromDate><ToDate>{to}T23:59:00</ToDate></TimePeriod>"
            f"<Occurrences>1</Occurrences><Type>{type_}</Type><DayWorking>{working}</DayWorking>{extra}</Exception>")


def test_holidays_in_the_exceptions_collection_are_read():
    """Project 2007 and later write calendar exceptions under Calendar/Exceptions, not as DayType 0 week days."""
    cal = _cal_with("<Exceptions>" + _exc("2026-04-03", "2026-04-03") + _exc("2026-05-01", "2026-05-02") + "</Exceptions>")
    doc, _ = translate_mspdi_in.from_mspdi(mspdi(OUTLINE, calendars=cal))
    assert [(e["date"], e["periods"]) for e in doc.calendars[0].exceptions] == [("2026-04-03", []), ("2026-05-01", []), ("2026-05-02", [])]


def test_a_working_exception_carries_its_times_and_the_list_wins_over_the_legacy_entries():
    legacy = "<WeekDay><DayType>0</DayType><DayWorking>0</DayWorking><TimePeriod><FromDate>2026-07-01T00:00:00</FromDate><ToDate>2026-07-01T23:59:00</ToDate></TimePeriod></WeekDay>"
    times = "<WorkingTimes><WorkingTime><FromTime>08:00:00</FromTime><ToTime>12:00:00</ToTime></WorkingTime></WorkingTimes>"
    cal = _cal_with("<Exceptions>" + _exc("2026-04-04", "2026-04-04", working=1, extra=times) + "</Exceptions>", legacy)
    doc, _ = translate_mspdi_in.from_mspdi(mspdi(OUTLINE, calendars=cal))
    assert [(e["date"], e["periods"]) for e in doc.calendars[0].exceptions] == [("2026-04-04", [{"start": "08:00", "finish": "12:00"}])]


def test_a_recurring_exception_is_refused_not_dropped():
    cal = _cal_with("<Exceptions>" + _exc("2026-04-03", "2026-12-31", type_="6") + "</Exceptions>")
    with pytest.raises(OpError, match="recurring exception"):
        translate_mspdi_in.from_mspdi(mspdi(OUTLINE, calendars=cal))


def test_a_summary_task_with_predecessors_is_refused_not_silently_unlinked():
    xml = mspdi(task(1, "Before") + task(2, "Sum", 1, 1, links=[(1, 1, 0)]) + task(3, "Inside", 2))
    with pytest.raises(OpError, match="summary task 2 has predecessor links"):
        translate_mspdi_in.from_mspdi(xml)


@pytest.mark.parametrize("fmt", ["8", "6", "20"])
def test_an_elapsed_duration_is_refused_not_read_as_working_time(fmt):
    with pytest.raises(OpError, match="elapsed or percent units"):
        translate_mspdi_in.from_mspdi(mspdi(task(1, "A", extra=f"<DurationFormat>{fmt}</DurationFormat>")))


def test_a_daily_exception_every_second_day_is_refused_not_read_as_every_day():
    cal = _cal_with("<Exceptions>" + _exc("2026-03-02", "2026-03-06", extra="<Period>2</Period>") + "</Exceptions>")
    with pytest.raises(OpError, match="recurring exception"):
        translate_mspdi_in.from_mspdi(mspdi(OUTLINE, calendars=cal))


def test_xml_boolean_spellings_are_read_as_the_digits_are():
    """xsd:boolean accepts true/false as well as 1/0; a reader that only knew the digits would turn every working day into a
    non-working one without a word."""
    plain = translate_mspdi_in.from_mspdi(mspdi(OUTLINE))[0]
    words = mspdi(OUTLINE).replace("<DayWorking>1<", "<DayWorking>true<").replace("<DayWorking>0<", "<DayWorking>false<") \
        .replace("<Summary>1<", "<Summary>true<").replace("<Summary>0<", "<Summary>false<")
    assert translate_mspdi_in.from_mspdi(words)[0].calendars[0].weekdays == plain.calendars[0].weekdays
    assert [a.name for a in translate_mspdi_in.from_mspdi(words)[0].activities] == ["A", "B"]
    with pytest.raises(OpError, match="not a boolean"):
        translate_mspdi_in.from_mspdi(mspdi(OUTLINE).replace("<DayWorking>1<", "<DayWorking>yes<", 1))


def test_an_inactive_task_is_left_out_with_its_links_and_the_loss_says_so():
    """Project does not schedule an inactive task; reading it in would put work and logic in the schedule that Project has switched off."""
    xml = mspdi(task(1, "All", 1, 1) + task(2, "A", 2) + task(3, "Off", 2, extra="<Active>0</Active>", links=[(2, 1, 0)])
                + task(4, "C", 2, links=[(3, 1, 0), (2, 1, 0)]))
    doc, loss = translate_mspdi_in.from_mspdi(xml)
    assert [a.name for a in doc.activities] == ["A", "C"] and len(doc.relationships) == 1
    assert any("1 inactive task" in n for n in loss.notes)
    with pytest.raises(OpError, match="inactive summary"):
        translate_mspdi_in.from_mspdi(mspdi(task(1, "All", 1, 1, extra="<Active>0</Active>") + task(2, "A", 2)))


def test_the_internal_derived_marker_never_reaches_the_document_or_the_xer_it_writes():
    from opencpm import translate
    doc, loss = translate_mspdi_in.from_mspdi(mspdi(task(1, "All", 1, 1) + task(2, "A", 2) + task(3, "B", 2)))      # neither has RemainingDuration
    assert all("_derived_remaining" not in a.fields for a in doc.activities)
    assert "_derived_remaining" not in translate.to_xer(doc)[0]
    assert any("derived from its percent complete" in n for n in loss.notes)
