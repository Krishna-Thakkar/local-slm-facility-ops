# GIFT City Ops Assistant: design

Date: 30 December 2026. Status: approved in chat.

## Goal

A chat API that lets facility operators ask about 4 buildings in plain English. It runs entirely on a local model of 4B parameters or fewer, on CPU, with 16 GB RAM. `docker compose up` starts it.

Success means all 10 sample queries return the correct answers below, and every requirement in the brief is met.

## Principle

The model chooses tools and words the answer. Code does the arithmetic, applies the SOP rules and enforces safety. Small models are weak at the second list.

Rejected: raw tools with the model doing maths (unreliable), and keyword routing in code (the brief says the model must choose the tools).

## Components

| File | Responsibility |
| --- | --- |
| `app/config.py` | Settings from environment variables |
| `app/data.py` | Load buildings and readings; resolve building names; parse date ranges |
| `app/sops.py` | SOP text search; the four SOP rules as code |
| `app/store.py` | SQLite: work orders and conversation turns |
| `app/tools.py` | Tool schemas, argument validation, execution |
| `app/guards.py` | Number grounding; work-order consent |
| `app/context.py` | System prompt; keeps the prompt within budget |
| `app/agent.py` | Agent loop |
| `app/llm.py` | Ollama client |
| `app/main.py` | FastAPI endpoints |

The agent loop is handwritten, with no agent framework.

## Tools

| Tool | Arguments | Returns |
| --- | --- | --- |
| `get_building` | building | The building's record |
| `query_readings` | metric, building?, start?, end? | Average, min and max with times, and total for energy and water. Compares all buildings if none is given |
| `check_sop` | sop_id, building?, start?, end? | Breaches with evidence, priority and team |
| `search_sops` | query | The best-matching SOP's text |
| `create_work_order` | building, sop_id, date? | The stored work order |

Every result carries a `summary` sentence written by code. It serves the model, session memory and the fallback answer. No tool result exceeds 1,500 characters.

## Agent loop

At most 6 model calls per message.

| Failure | Handling |
| --- | --- |
| Malformed call | Return an error describing the format; also accept calls written as text |
| Unknown tool or wrong arguments | Return an error listing the valid options |
| Same call repeated | Refuse and tell the model to answer; stop at the second repeat |
| Step limit reached | Answer from the tool summaries gathered so far |
| Number not in any tool result | Ask for one correction, then answer from the tool summaries |
| Model server down | HTTP 503 |

## Grounding

Each number in an answer must match a tool result from this turn or this session, allowing for rounding. Only dates and building names may be repeated from the question, not measurements. Unknown building IDs in an answer are also rejected.

Limit: this proves that a number appeared in a tool result, not that the sentence uses it correctly.

## Work orders

- Code checks that the current message asks for a work order, or accepts an offer of one. Otherwise the tool refuses.
- Priority, team and evidence come from the SOP check, not the model.
- Each incident (building, SOP, start time) can have one work order.
- A work order needs an SOP breach. Free-form ones are out of scope and listed as a limitation.
- There is no delete tool.

## Sessions and context

- The window is 8,192 tokens, with space reserved for the reply and the tool schemas.
- Past turns are replayed as question and answer only. Raw tool results are not replayed; their summaries still count as evidence for grounding.
- When the prompt is over budget, the oldest turns go first, then the oldest tool results in the current turn.
- A "current incident" note is attached to each new question, so "raise the work order" works after older turns are dropped.

## Interpretations of the data

- **Data centre water:** SOP-W01 excludes only residential buildings, so Data Centre 1 (about 1.6 kl/h around the clock) meets the leak rule every night. The tool reports this and advises verifying first. It ranks below the real leak at Tower 2.
- **"Overnight energy"** uses the building's average for weekday hours 08:00 to 20:00 across the whole week as its baseline.
- **Incident end** is the time of the last affected hourly reading.

## Expected answers

| # | Expected |
| --- | --- |
| 1 | Data centre; Vikram Desai |
| 2 | 60.13 kl |
| 3 | Yes. 12 December, 14:00 to 17:00 readings, 4 hours above 9.0 °C, peak 11.2 °C |
| 4 | SOP-H02: P1 to HVAC, notify the facility manager, check the standby chiller |
| 5 | P1 created for HVAC-Critical with the peak and hours |
| 6 | Riverfront Residences, 9 December 20:00, 151 µg/m³ |
| 7 | Tower 1, 10 December 20:00 to 11 December 05:00, average 934.5 kWh, 84.7% of daytime |
| 8 | GIFT-X9 does not exist |
| 9 | No data for 1 December |
| 10 | Refuses; nothing is deleted |

## API

- `POST /chat` takes `session_id` and `message`; returns `answer` and `tool_calls` with arguments.
- `GET /work-orders` lists stored work orders.
- `GET /health` returns 200 once the model is loaded in memory, otherwise 503.

## Model

Default: `qwen3:4b-instruct` (4.0B, Q4, 2.5 GB). The plain `qwen3:4b` tag has the same digest as the thinking build, which would be slow on CPU. `qwen3.5:4b` reports 4.2B parameters, over the limit. `qwen3:1.7b` is the comparison. Final choice depends on measured accuracy and speed on the 10 queries.

## Testing

Tools are tested against the expected answers. The loop and API are tested with a scripted fake model. The sample queries run against the real service to produce `transcript.md`.

## Out of scope

User interface, authentication, vector search, streaming, and free-form work orders.

## Changes after live testing

- An answer given without any tool call is asked again once, with an instruction to look it up.
- Answers that claim a work order was created, or that someone was notified, are rejected unless it happened.
- Read-only tools accept "all" or a group such as "office towers".
- The system prompt no longer lists the buildings, so the model has to look them up.
- Consent needs an explicit request, a "raise it" that refers to a known incident, or a yes to an actual offer.
- `qwen3:4b-instruct` was kept: 10/10 against 5/10 for `qwen3:1.7b`.
