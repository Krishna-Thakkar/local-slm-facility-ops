import pytest

from app.data import ToolError


@pytest.mark.parametrize("text,expected", [
    ("GIFT-T2", "GIFT-T2"), ("tower 1", "GIFT-T1"), ("T1", "GIFT-T1"),
    ("the data center", "GIFT-D1"), ("Riverfront Residences", "GIFT-R1"),
])
def test_resolves_building(data, text, expected):
    assert data.resolve(text)["building_id"] == expected


@pytest.mark.parametrize("text", ["GIFT-X9", "Tower 12", "Data Centre 2", "tower", ""])
def test_never_guesses_a_building(data, text):
    with pytest.raises(ToolError, match="Known buildings"):
        data.resolve(text)


def test_date_only_range_covers_the_whole_day(data):
    begin, finish = data.window("2026-12-11", "2026-12-11")
    assert len(data.readings("GIFT-T2", "water_kl", begin, finish)) == 24


def test_range_may_end_anywhere_inside_the_last_hour(data):
    begin, finish = data.window("2026-12-07T00:00", "2026-12-13T23:59")
    assert len(data.readings("GIFT-T2", "water_kl", begin, finish)) == 168


@pytest.mark.parametrize("start,end,message", [
    ("2026-12-01", "2026-12-01", "Readings only cover"),
    ("1 December", None, "not a date"),
    ("2026-12-12", "2026-12-10", "start is after end"),
])
def test_bad_ranges_are_explained(data, start, end, message):
    with pytest.raises(ToolError, match=message):
        data.window(start, end)
