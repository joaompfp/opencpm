"""Calendar decoding.

P6 packs work patterns and holiday exceptions into a single `clndr_data` blob.
Decoding it is what lets a reviewer see stripped holidays and invented workdays —
findings that are invisible to date-based checks — so the parser is pinned here,
including the nested-group shape that once silently produced empty weekdays.
"""

from datetime import date

from opencpm.xer import calendars_of, parse_calendar_data

# The real shape P6 emits: a params group, then a *children group* holding nodes.
BLOB = (
    "(0||CalendarData()("
    "  (0||DaysOfWeek()("
    "    (0||1()())"
    "    (0||2()((0||0(s|08:00|f|12:00)())(0||1(s|13:00|f|17:00)())))"
    "    (0||3()((0||0(s|08:00|f|16:00)())))"
    "    (0||4()())"
    "    (0||5()())"
    "    (0||6()())"
    "    (0||7()())))"
    "  (0||Exceptions()("
    "    (0||0(d|46115)())"
    "    (0||1(d|46183)((0||0(s|08:00|f|16:00)())))))))"
)


def test_weekday_patterns_survive_the_nested_child_group():
    """Regression: the children of a weekday sit inside their own parenthesised
    group after the params. A parser that treats that group as a leaf returns
    zero periods for every day and silently reports a 0-day working week."""
    weekdays, _ = parse_calendar_data(BLOB)
    assert weekdays["1"] == []                       # Sunday, non-working
    assert weekdays["4"] == []                       # explicitly empty
    assert weekdays["2"] == [{"start": "08:00", "finish": "12:00"},
                             {"start": "13:00", "finish": "17:00"}]
    assert weekdays["3"] == [{"start": "08:00", "finish": "16:00"}]
    assert sum(1 for p in weekdays.values() if p) == 2


def test_exception_serials_decode_against_the_p6_epoch():
    """Exception dates are day serials from 1899-12-30 (the Excel epoch)."""
    _, exceptions = parse_calendar_data(BLOB)
    assert [e["date"] for e in exceptions] == ["2026-04-03", "2026-06-10"]
    assert (date.fromisoformat("2026-04-03") - date(1899, 12, 30)).days == 46115


def test_working_exception_is_distinguishable_from_a_holiday():
    """A holiday has no periods; a *working* exception carries them. That
    distinction is the whole point — it exposes a public holiday marked to be
    worked through."""
    _, exceptions = parse_calendar_data(BLOB)
    holiday, worked = exceptions
    assert holiday["periods"] == []
    assert worked["periods"] == [{"start": "08:00", "finish": "16:00"}]


def test_all_weekday_keys_present_even_for_a_blank_blob():
    """Downstream code indexes weekdays 1..7 directly; missing keys would raise."""
    weekdays, exceptions = parse_calendar_data("")
    assert sorted(weekdays) == ["1", "2", "3", "4", "5", "6", "7"]
    assert all(v == [] for v in weekdays.values())
    assert exceptions == []


def test_malformed_blob_degrades_instead_of_raising():
    weekdays, exceptions = parse_calendar_data("(0||CalendarData()((0||DaysOfWeek(")
    assert sorted(weekdays) == ["1", "2", "3", "4", "5", "6", "7"]
    assert exceptions == []
