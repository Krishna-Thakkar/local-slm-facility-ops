"""SOP text search, and the four SOP rules written as plain code."""
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from statistics import mean, median

from app.data import FacilityData, ToolError, stamp, words

COMMON = {"what", "does", "say", "sop", "the", "a", "an", "about", "we", "should", "do", "it",
          "is", "for", "to", "of", "and", "in", "our", "if", "when", "how", "i", "s"}


@dataclass
class Incident:
    building_id: str
    sop_id: str
    start: datetime
    end: datetime  # time of the last affected hourly reading
    priority: str | None  # None means the SOP asks for no work order
    team: str | None
    evidence: str
    caution: str = ""

    def as_dict(self) -> dict:
        row = asdict(self) | {"start": stamp(self.start), "end": stamp(self.end)}
        return {k: v for k, v in row.items() if v}


def runs(points, matches) -> list[list]:
    """Group consecutive hourly readings for which matches(time, value) is true."""
    groups, current = [], []
    for t, v in points:
        if matches(t, v):
            if current and (t - current[-1][0]).total_seconds() != 3600:
                groups.append(current)
                current = []
            current.append((t, v))
        elif current:
            groups.append(current)
            current = []
    return groups + [current] if current else groups


def chiller(b: dict, data: FacilityData) -> list[Incident]:
    found = []
    for run in runs(data.series[b["building_id"], "chw_supply_temp_c"], lambda t, v: v > 7.5):
        peak, hot = max(v for _, v in run), sum(v > 9.0 for _, v in run)
        if hot:
            priority = "P1" if b["type"] == "data centre" else "P2"
        else:
            priority = "P3" if len(run) >= 3 else None
        text = f"Peak {peak} °C; {hot} hours above 9.0 °C; {len(run)} hours above 7.5 °C."
        if priority == "P1":
            text += f" Notify {b['facility_manager']} immediately and check the standby chiller."
        found.append(incident(b, "SOP-H02", run, priority, "hvac_team", text))
    return found


def indoor_air(b: dict, data: FacilityData) -> list[Incident]:
    found = []
    for run in runs(data.series[b["building_id"], "pm25_ugm3"], lambda t, v: v >= 60):
        peak_time, peak = max(run, key=lambda p: p[1])
        longest = max((len(r) for r in runs(run, lambda t, v: v > 100)), default=0)
        text = (f"Peak {peak} µg/m³ at {stamp(peak_time)}; "
                f"{longest} consecutive hours above 100 µg/m³.")
        if peak > 150:
            text += f" Notify {b['facility_manager']}; occupants should keep windows closed."
        found.append(incident(b, "SOP-A03", run, "P2" if longest >= 2 else None, "hvac_team", text))
    return found


def water_leak(b: dict, data: FacilityData) -> list[Incident]:
    if b["type"] == "residential":
        return []
    points = data.series[b["building_id"], "water_kl"]
    typical = median(v for _, v in points)
    found = []
    for run in runs(points, lambda t, v: t.hour < 6 and v > 1.0):
        if len(run) < 2:
            continue
        peak = max(v for _, v in run)
        text = f"Night flow above 1.0 kl/h for {len(run)} hours; peak {peak} kl/h."
        if peak > 3.0:
            text += " Flow is above 3.0 kl/h, so isolate riser valves floor by floor."
        item = incident(b, "SOP-W01", run, "P1", "plumbing_team", text)
        if typical > 1.0:
            item.caution = (f"This building's typical flow all week is {typical:.2f} kl/h, day and "
                            "night, so this may be normal use. Verify before raising a work order.")
        found.append(item)
    return found


def after_hours(b: dict, data: FacilityData) -> list[Incident]:
    if b["type"] != "commercial office":
        return []
    points = data.series[b["building_id"], "energy_kwh"]
    daytime = mean(v for t, v in points if t.weekday() < 5 and 8 <= t.hour < 20)
    found = []
    for run in runs(points, lambda t, v: (t.hour >= 20 or t.hour < 6) and v > 0.45 * daytime):
        if len(run) < 4:
            continue
        average = mean(v for _, v in run)
        text = (f"Average after-hours energy {average:.1f} kWh for {len(run)} hours, "
                f"{100 * average / daytime:.1f}% of the weekday daytime average "
                f"({daytime:.1f} kWh). The limit is 45%.")
        found.append(incident(b, "SOP-E04", run, "P3", "hvac_team", text))
    return found


def incident(b, sop_id, run, priority, team_field, text) -> Incident:
    return Incident(b["building_id"], sop_id, run[0][0], run[-1][0], priority,
                    b[team_field] if priority else None, text)


RULES = {"SOP-H02": chiller, "SOP-A03": indoor_air, "SOP-W01": water_leak, "SOP-E04": after_hours}


class SopLibrary:
    def __init__(self, data_dir: Path):
        self.texts = {}
        for path in sorted((data_dir / "sops").glob("*.md")):
            text = path.read_text().strip()
            self.texts[text.removeprefix("# ").split(":")[0]] = text

    def search(self, query: str) -> tuple[str, str]:
        """Return the best (sop_id, text). Title words count three times."""
        for sop_id, text in self.texts.items():
            if sop_id.lower() in query.lower():
                return sop_id, text
        wanted = words(query) - COMMON
        scores = {
            sop_id: 3 * len(wanted & words(text.split("\n")[0])) + len(wanted & words(text))
            for sop_id, text in self.texts.items()
        }
        best = max(scores, key=scores.get)
        if scores[best] == 0:
            titles = "; ".join(t.split("\n")[0].removeprefix("# ") for t in self.texts.values())
            raise ToolError(f"No SOP covers '{query}'. Available SOPs: {titles}.")
        return best, self.texts[best]
