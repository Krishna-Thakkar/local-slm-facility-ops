"""The five tools: schemas shown to the model, argument checks, and execution.

Every result has a "summary" sentence written by code. The model can repeat it, later turns
keep it as memory, and the agent falls back to it if the model's own answer fails checks.
"""
from statistics import mean

from app.data import UNITS, FacilityData, ToolError, stamp, words
from app.sops import RULES, SopLibrary
from app.store import Store


def schema(name: str, description: str, required: list[str], **params) -> dict:
    props = {
        key: {"type": "string", "description": value} if isinstance(value, str) else value
        for key, value in params.items()
    }
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required},
    }}


BUILDING = "The building in the user's own words: ID, name or type"
ONE_OR_ALL = ("The building in the user's own words (ID, name or type), or 'all'. "
              "Use 'all' unless the user names one building.")
START = "Start, YYYY-MM-DD or YYYY-MM-DDTHH:MM. Omit for the whole week."
END = "End (inclusive), same format. Omit for the whole week."
SOP = {"type": "string", "enum": list(RULES), "description":
       "SOP-H02 chilled water, SOP-A03 indoor air, SOP-W01 water leak, "
       "SOP-E04 equipment running after hours"}

SCHEMAS = [
    schema("get_building", "Look up a building's type, size, facility manager and teams.",
           ["building"], building=BUILDING),
    schema("query_readings",
           "Get total, average, min and max of one sensor metric. "
           "Compares all buildings in one call.",
           ["metric", "building"],
           metric={"type": "string", "enum": list(UNITS)},
           building=ONE_OR_ALL, start=START, end=END),
    schema("check_sop",
           "Check readings against an SOP's limits to find problems. Use for 'was anything "
           "wrong', leaks, or equipment left on.",
           ["sop_id", "building"], sop_id=SOP, building=ONE_OR_ALL, start=START, end=END),
    schema("search_sops", "Get the SOP text: thresholds and the actions to take.",
           ["query"], query="SOP ID or topic, e.g. SOP-H02 or water leak"),
    schema("create_work_order",
           "Create a work order for a problem found by check_sop. "
           "Only when the user asks to raise one.",
           ["building", "sop_id"], building=BUILDING, sop_id=SOP,
           date="Date of the incident, YYYY-MM-DD, if there is more than one"),
]
SPECS = {s["function"]["name"]: s["function"]["parameters"] for s in SCHEMAS}


def validate(name: str, args) -> dict:
    """Return clean arguments, or raise a ToolError that says how to fix the call."""
    if name not in SPECS:
        raise ToolError(f"Unknown tool '{name}'. Available tools: {', '.join(SPECS)}.")
    if not isinstance(args, dict):
        raise ToolError("Arguments must be a JSON object.")
    props, required = SPECS[name]["properties"], SPECS[name]["required"]
    args = {k: v for k, v in args.items() if v not in (None, "")}
    if name in ("query_readings", "check_sop"):
        args.setdefault("building", "all")  # small models often leave it blank to mean "all"
    unknown = [k for k in args if k not in props]
    missing = [k for k in required if k not in args]
    if unknown or missing:
        raise ToolError(f"Wrong arguments for {name}. Unknown: {unknown}. Missing: {missing}. "
                        f"Allowed: {list(props)}.")
    for key, value in args.items():
        if not isinstance(value, str):
            raise ToolError(f"{key} must be a string.")
        allowed = props[key].get("enum")
        if allowed and value not in allowed:
            raise ToolError(f"{key} must be one of {allowed}, not '{value}'.")
    return args


class Toolbox:
    def __init__(self, data: FacilityData, sops: SopLibrary, store: Store):
        self.data, self.sops, self.store = data, sops, store

    def run(self, name: str, args, session_id: str, may_create: bool) -> dict:
        args = validate(name, args)
        if name == "create_work_order":
            if not may_create:
                raise ToolError("Not created: the user has not asked for a work order. "
                                "Answer the question, and offer to raise one if it is needed.")
            return self.create_work_order(session_id=session_id, **args)
        return getattr(self, name)(**args)

    def get_building(self, building: str) -> dict:
        b = self.data.resolve(building)
        return {"summary": f"{b['name']} ({b['building_id']}) is a {b['type']} building. "
                           f"Facility manager: {b['facility_manager']}.", **b}

    def _chosen(self, building: str) -> list[dict]:
        if words(building) <= {"all", "any", "every", "building", "buildings"}:
            return list(self.data.buildings.values())
        # A type such as "office towers" means all of them. This is safe because it only reads.
        return self.data.matching(building) or [self.data.resolve(building)]

    def query_readings(self, metric, building="all", start=None, end=None) -> dict:
        begin, finish = self.data.window(start, end)
        chosen = self._chosen(building)
        unit, rows = UNITS[metric], []
        for b in chosen:
            points = self.data.readings(b["building_id"], metric, begin, finish)
            if not points:
                raise ToolError("No hourly reading falls inside that range.")
            low, high = min(points, key=lambda p: p[1]), max(points, key=lambda p: p[1])
            row = {"building": f"{b['name']} ({b['building_id']})", "hours": len(points),
                   "average": round(mean(v for _, v in points), 2),
                   "min": low[1], "min_at": stamp(low[0]),
                   "max": high[1], "max_at": stamp(high[0])}
            if metric in ("energy_kwh", "water_kl"):
                row["total"] = round(sum(v for _, v in points), 2)
            rows.append(row)
        rows.sort(key=lambda r: r["max"], reverse=True)
        top = rows[0]
        total = f"total {top['total']} {unit}, " if "total" in top else ""
        lead = "Highest peak: " if len(rows) > 1 else ""
        return {"summary": f"{lead}{top['building']}, {metric}, {stamp(begin)} to {stamp(finish)}: "
                           f"{total}average {top['average']}, max {top['max']} {unit} "
                           f"at {top['max_at']}.",
                "unit": unit, "buildings_compared": len(rows), "results": rows}

    def _incidents(self, sop_id, building="all", start=None, end=None):
        begin, finish = self.data.window(start, end)
        chosen = self._chosen(building)
        return [i for b in chosen for i in RULES[sop_id](b, self.data)
                if i.start <= finish and i.end >= begin]

    def check_sop(self, sop_id, building="all", start=None, end=None) -> dict:
        found = self._incidents(sop_id, building, start, end)
        if not found:
            where = ", ".join(b["name"] for b in self._chosen(building))
            return {"summary": f"{sop_id}: no problem found for {where} in that period."}
        # Clear problems first, then ones needing verification, then log-only ones.
        found.sort(key=lambda i: (i.priority is None, bool(i.caution)))
        # One line per building, so a rule met every night does not flood the context.
        first = {}
        for i in found:
            first.setdefault(i.building_id, i)
        lines, rows = [], []
        for i in first.values():
            count = sum(x.building_id == i.building_id for x in found)
            name = self.data.buildings[i.building_id]["name"]
            order = f"a {i.priority} work order to {i.team}"
            action = (f"Verify first; only if confirmed, {order}." if i.caution else
                      f"SOP calls for {order}." if i.priority else "Outside the normal range, but log only: no work order needed.")
            more = f" Happened {count} times; first shown." if count > 1 else ""
            lines.append(f"{name} ({i.building_id}), {stamp(i.start)} to {stamp(i.end)}: "
                         f"{' '.join(filter(None, [i.evidence, i.caution]))} {action}{more}")
            rows.append({"building_id": i.building_id, "incidents": count,
                         "work_order_priority": i.priority or "none"})
        return {"summary": f"{sop_id}: " + " | ".join(lines), "results": rows}

    def search_sops(self, query: str) -> dict:
        sop_id, text = self.sops.search(query)
        return {"summary": text, "sop_id": sop_id}

    def create_work_order(self, building, sop_id, session_id, date=None) -> dict:
        found = [i for i in self._incidents(sop_id, building, date, date) if i.priority]
        if not found:
            raise ToolError(f"Not created: {sop_id} does not call for a work order for "
                            f"{building} in that period.")
        order, is_new = self.store.create_work_order(found[-1], session_id)
        state = (f"Work order {order['id']} created" if is_new else
                 f"No new work order: existing work order {order['id']} already covers this")
        return {"summary": f"{state}: {order['priority']} to "
                           f"{order['team']} for {order['building_id']} under {sop_id}. "
                           f"{order['description']}"}
