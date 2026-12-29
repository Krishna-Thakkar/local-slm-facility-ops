"""Builds the prompt and keeps it inside the model's context window."""

SYSTEM = """You are the operations assistant for GIFT City building operators.
Buildings: GIFT-T1 Tower 1, GIFT-T2 Tower 2 (offices), GIFT-R1 Riverfront Residences, GIFT-D1 Data Centre 1.
Sensor data covers 7 to 13 December 2026 (IST) only. "This week" means that week.

Rules:
- Get every fact from a tool. Never guess or calculate numbers yourself; copy them from tool results.
- If the user names a building, look it up with a tool even if it is not listed above.
- For "which building", "any building" or "any tower" questions, set building to "all". One call covers every building.
- If a tool says a building or date has no data, tell the user so. Do not substitute another one.
- "Was anything wrong", leaks, equipment left running: use check_sop.
- "Worst", "highest", totals, averages: use query_readings.
- "What should we do", "what does the SOP say": use search_sops.
- Use create_work_order only when the user asks for a work order.
- If greeted or asked what you can do: you look up buildings, sensor readings and SOPs, and raise work orders.
- You cannot delete or change work orders. Say so if asked.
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
    note = f"[Current incident from earlier in this chat: {incident}]\n" if incident else ""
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
