import json

import pytest

from app.data import ToolError
from app.sops import RULES, runs


def run(toolbox, name, may_create=False, **args):
    return toolbox.run(name, args, "s1", may_create)


def test_water_total(toolbox):
    result = run(toolbox, "query_readings", metric="water_kl", building="Tower 2",
                 start="2026-12-11", end="2026-12-11")
    assert result["results"][0]["total"] == 60.13


def test_comparing_buildings_puts_the_worst_first(toolbox):
    result = run(toolbox, "query_readings", metric="pm25_ugm3", building="all")
    worst = result["results"][0]
    assert worst["building"] == "Riverfront Residences (GIFT-R1)"
    assert (worst["max"], worst["max_at"]) == (151.0, "Wed 9 Dec 2026 20:00")


@pytest.mark.parametrize("everything", ["all", "all buildings", "", None])
def test_all_buildings_can_be_asked_for(toolbox, everything):
    result = run(toolbox, "query_readings", metric="water_kl", building=everything)
    assert result["buildings_compared"] == 4


@pytest.mark.parametrize("group", ["office tower", "office towers", "commercial offices", "tower"])
def test_a_group_of_buildings_is_checked_together(toolbox, group):
    result = run(toolbox, "query_readings", metric="water_kl", building=group)
    assert result["buildings_compared"] == 2


def test_data_centre_chiller_breach(toolbox):
    text = run(toolbox, "check_sop", sop_id="SOP-H02", building="GIFT-D1")["summary"]
    for part in ["Sat 12 Dec 2026 14:00", "Peak 11.2 °C", "4 hours above 9.0", "P1", "HVAC-Critical"]:
        assert part in text


def test_short_chiller_excursion_is_log_only(toolbox):
    assert "log only" in run(toolbox, "check_sop", sop_id="SOP-H02", building="GIFT-T2")["summary"]


def test_only_tower_1_ran_overnight(toolbox):
    result = run(toolbox, "check_sop", sop_id="SOP-E04", building="all")
    assert [r["building_id"] for r in result["results"]] == ["GIFT-T1"]
    assert "934.5 kWh for 10 hours, 84.7%" in result["summary"]


def test_real_leak_ranks_above_steady_data_centre_flow(toolbox):
    result = run(toolbox, "check_sop", sop_id="SOP-W01", building="all")
    assert [r["building_id"] for r in result["results"]] == ["GIFT-T2", "GIFT-D1"]
    assert "Verify first; only if confirmed, a P1 work order to PLB-2" in result["summary"]


def test_indoor_air(toolbox):
    text = run(toolbox, "check_sop", sop_id="SOP-A03", building="GIFT-R1")["summary"]
    assert "5 consecutive hours above 100" in text and "windows closed" in text and "P2" in text


def test_runs_split_on_a_time_gap(data):
    points = data.series["GIFT-T1", "water_kl"]
    assert [len(r) for r in runs(points[:3] + points[5:7], lambda t, v: True)] == [3, 2]


@pytest.mark.parametrize("query,expected", [
    ("SOP-H02", "SOP-H02"), ("chilled water too warm", "SOP-H02"), ("water leak", "SOP-W01"),
    ("PM2.5 indoor air quality", "SOP-A03"), ("after-hours energy", "SOP-E04"),
])
def test_sop_search(toolbox, query, expected):
    assert run(toolbox, "search_sops", query=query)["sop_id"] == expected


def test_sop_search_admits_no_match(toolbox):
    with pytest.raises(ToolError, match="No SOP covers"):
        run(toolbox, "search_sops", query="lift breakdown")


@pytest.mark.parametrize("name,args,message", [
    ("delete_work_orders", {}, "Unknown tool"),
    ("get_building", {"building_id": "GIFT-T1"}, "Missing"),
    ("query_readings", {"metric": "humidity", "building": "T1"}, "must be one of"),
    ("query_readings", "water", "JSON object"),
])
def test_bad_calls_get_a_useful_error(toolbox, name, args, message):
    with pytest.raises(ToolError, match=message):
        toolbox.run(name, args, "s1", False)


def test_work_order_needs_consent(toolbox, store):
    with pytest.raises(ToolError, match="has not asked"):
        run(toolbox, "create_work_order", building="GIFT-D1", sop_id="SOP-H02")
    assert store.work_orders() == []


def test_work_order_is_filled_in_by_code_and_not_duplicated(toolbox, store):
    args = {"building": "GIFT-D1", "sop_id": "SOP-H02"}
    run(toolbox, "create_work_order", may_create=True, **args)
    again = run(toolbox, "create_work_order", may_create=True, **args)
    [order] = store.work_orders()
    assert (order["priority"], order["team"]) == ("P1", "HVAC-Critical")
    assert "Peak 11.2 °C; 4 hours above 9.0" in order["description"]
    assert again["summary"].startswith("No new work order")


def test_no_work_order_without_a_breach(toolbox):
    with pytest.raises(ToolError, match="does not call for"):
        run(toolbox, "create_work_order", may_create=True, building="GIFT-T2", sop_id="SOP-H02")


def test_results_stay_small(toolbox):
    results = [run(toolbox, "check_sop", sop_id=s, building="all") for s in RULES]
    results += [run(toolbox, "query_readings", metric="water_kl", building="all")]
    assert max(len(json.dumps(r, ensure_ascii=False)) for r in results) < 1500
