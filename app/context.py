"""Builds the prompt and keeps it inside the model's context window."""

SYSTEM = """You are the operations assistant for GIFT City building operators.
Buildings have an ID like GIFT-T1 and a name like Tower 1. Always check a building the user names with a tool, even an unfamiliar one.
Pass a building to tools in the user's own words, e.g. "the data centre". Never make up an ID.
Sensor data covers 7 to 13 December 2026 (IST) only. "This week" means that week.

Rules:
- Get every fact by calling a tool yourself. Never tell the user to call a tool or search.
- Never guess or calculate numbers. Copy them from tool results.
- If a tool says a building or date has no data, tell the user exactly that. Do not substitute another one.
- Was anything wrong, leaks, equipment left running: call check_sop.
- Worst, highest, totals, averages, a reading at a time: call query_readings.
- What to do about a problem, or what an SOP says: call search_sops.
- For questions about "which building", "any building" or "any tower", set building to "all". One call covers every building.
- Call create_work_order only when the user asks for a work order.
- You cannot delete or change work orders, notify people or control equipment. Never say you did.
- If greeted or asked what you can do: you look up buildings, sensor readings and SOPs, and raise work orders.
- Answer in 1 to 4 short plain sentences, with units, building name and times."""


def tokens(text: str) -> int:
    """Deliberately high estimate: Qwen spends one token per digit, so assume 2.5 chars each."""
    return int(len(text) / 2.5) + 8


def size(messages: list[dict]) -> int:
    return sum(tokens(m.get("content", "") + str(m.get("tool_calls", ""))) for m in messages)


def history(turns: list[dict]) -> list[dict]:
    """Old turns as user/assistant pairs. Raw tool results are not replayed."""
    pairs = []
    for turn in turns:
        pairs += [{"role": "user", "content": turn["message"]},
                  {"role": "assistant", "content": turn["answer"]}]
    return pairs


def user_message(message: str, incident: str | None) -> dict:
    """The incident note sits beside the question so it survives when old turns are dropped."""
    note = (f"[Current incident from earlier in this chat: {incident} This is not the SOP text; "
            f"call search_sops to say what the SOP requires.]\n") if incident else ""
    return {"role": "user", "content": note + message}


def fit(past: list[dict], current: list[dict], budget: int) -> list[dict]:
    """Drop the oldest turns, then the oldest tool results of this turn, until it fits."""
    system = [{"role": "system", "content": SYSTEM}]
    while past and size(system + past + current) > budget:
        past = past[2:]
    current = list(current)
    for i, m in enumerate(current):
        if size(system + past + current) <= budget:
            break
        if m["role"] == "tool":
            current[i] = m | {"content": "[older result removed to save space]"}
    return system + past + current
