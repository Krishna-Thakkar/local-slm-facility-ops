"""Read-only access to buildings and sensor readings."""
import csv
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
UNITS = {
    "energy_kwh": "kWh",
    "water_kl": "kl",
    "chw_supply_temp_c": "°C",
    "pm25_ugm3": "µg/m³",
}
FILLER = {"the", "building", "at", "in", "our"}


class ToolError(Exception):
    """A problem the model can read and correct."""


def words(text: str) -> set[str]:
    text = re.sub(r"(?<=\w{3})s\b", "", text.lower().replace("center", "centre"))  # plurals
    return set(re.findall(r"[a-z]+\d*|\d+", text))


def stamp(when: datetime) -> str:
    return f"{when:%a} {when.day} {when:%b %Y %H:%M}"


class FacilityData:
    def __init__(self, data_dir: Path):
        rows = json.loads((data_dir / "buildings.json").read_text())
        self.buildings = {b["building_id"]: b for b in rows}
        self.series: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        with open(data_dir / "readings.csv", newline="") as f:
            for row in csv.DictReader(f):
                point = (datetime.fromisoformat(row["timestamp"]), float(row["value"]))
                self.series.setdefault((row["building_id"], row["metric"]), []).append(point)
        for points in self.series.values():
            points.sort()
        times = [t for points in self.series.values() for t, _ in points]
        self.first, self.last = min(times), max(times)

    def matching(self, text: str) -> list[dict]:
        """Every building whose ID, name or type contains all the words given."""
        wanted = words(text) - FILLER
        return [
            b
            for b in self.buildings.values()
            if wanted and wanted <= words(f"{b['building_id']} {b['name']} {b['type']}")
        ]

    def resolve(self, text: str) -> dict:
        """Find exactly one building. Never guess."""
        matches = self.matching(text)
        if len(matches) == 1:
            return matches[0]
        known = ", ".join(f"{b['building_id']} ({b['name']})" for b in self.buildings.values())
        problem = "matches more than one building" if matches else "does not exist"
        raise ToolError(f"Building '{text}' {problem}. Known buildings: {known}.")

    def window(self, start: str | None, end: str | None) -> tuple[datetime, datetime]:
        """Parse an inclusive range. A bare end date covers that whole day."""
        begin = self._parse(start, time(0)) if start else self.first
        finish = self._parse(end, time(23)) if end else self.last
        if begin > finish:
            raise ToolError("start is after end.")
        if begin < self.first or finish >= self.last + timedelta(hours=1):
            raise ToolError(
                f"No data for all of {stamp(begin)} to {stamp(finish)}. "
                f"Readings only cover {stamp(self.first)} to {stamp(self.last)}."
            )
        return begin, finish

    @staticmethod
    def _parse(text: str, default: time) -> datetime:
        try:
            if len(text.strip()) == 10:
                return datetime.combine(date.fromisoformat(text.strip()), default, IST)
            when = datetime.fromisoformat(text.strip())
            return when if when.tzinfo else when.replace(tzinfo=IST)
        except ValueError:
            raise ToolError(f"'{text}' is not a date. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM.")

    def readings(self, building_id: str, metric: str, begin: datetime, finish: datetime):
        return [(t, v) for t, v in self.series[building_id, metric] if begin <= t <= finish]
