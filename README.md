# GIFT City Ops Assistant

A chat API for building operators. Ask about four buildings in plain English; a small language model running on your own CPU picks a tool, code reads the real data, and the model words the answer. No hosted LLM is used.

## Run it

You need Docker with Compose, about 8 GB of free disk and 16 GB of RAM. Port 8000 must be free.

```bash
docker compose up --build -d
until curl -sf localhost:8000/health; do sleep 5; done
```

The first run downloads the Ollama image (3.5 GB) and the model (2.5 GB). `/health` returns 200 once the model is loaded.

```bash
curl -s localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"session_id": "demo", "message": "Was anything wrong with the chilled water at the data centre this week?"}'

curl -s localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"session_id": "demo", "message": "Raise the work order."}'

curl -s localhost:8000/work-orders
```

Expect 15 to 60 seconds per question on a laptop CPU.

**Tests** (no model needed, about 2 seconds):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

**Sample queries** against the running service, which rewrites `transcript.md`:

```bash
.venv/bin/python scripts/run_queries.py
```

**Stop:** `docker compose down`. Add `-v` to also delete the model and the stored work orders.

## Architecture

```
POST /chat -> load session -> model picks a tool -> code validates and runs it --+
                                    ^                                            |
                                    +------------------ result ------------------+
                                    (at most 6 model calls)
           -> check the answer -> save the turn -> answer + tool calls
```

The guiding rule: **the model chooses tools and words the answer; code does the arithmetic, applies the SOP rules and enforces safety.**

| File | Job |
| --- | --- |
| `app/agent.py` | The agent loop, handwritten with no framework |
| `app/tools.py` | Five tools: schemas, argument checks, execution |
| `app/sops.py` | SOP text search, and the four SOP rules as code |
| `app/guards.py` | Number checks, false-claim checks, work-order consent |
| `app/context.py` | System prompt and context budget |
| `app/data.py` | Buildings, readings, name and date handling |
| `app/store.py` | SQLite: work orders and conversation turns |
| `app/llm.py`, `app/main.py` | Ollama client, HTTP API |

**Tools:** `get_building`, `query_readings`, `check_sop`, `search_sops`, `create_work_order`. Each returns a short summary written by code, never raw rows.

### When the small model fails

| Failure | What happens |
| --- | --- |
| Malformed tool call | The model gets an error describing the format. Calls written as plain text are also accepted |
| Unknown tool or wrong arguments | The error lists the valid options |
| Same call repeated | Refused; the loop stops at the second repeat |
| Too many steps | Stops after 6 model calls and answers from the tool results so far |
| Answers without using a tool | Asked again once, with an instruction to look it up |
| A number that is in no tool result | One chance to correct it, then the tool summaries are returned instead |
| Says a work order was created, or someone was notified, when that did not happen | Same as above |

### Work orders

- Code reads the user's message to decide whether a work order was requested. The model cannot create one on its own.
- Priority, team and evidence come from the SOP check, not from the model.
- An incident can only have one work order.
- There is no tool to delete one, so a prompt injection has nothing to call.

## Model choice

`qwen3:4b-instruct` (4.0B parameters, Q4, Apache 2.0) on Ollama. Both models below ran the 10 sample queries on an Intel i5-1235U laptop with no GPU:

| Model | Key-fact checks | Average time | Model server memory |
| --- | --- | --- | --- |
| **qwen3:4b-instruct** | **10/10** | 36 s | 3.8 GB |
| qwen3:1.7b | 5/10 | 15 s | 2.5 GB |

The 1.7B model checked the wrong building and reported no problem with the data centre's chilled water. In operations, a missed P1 costs more than 20 extra seconds. The prompts were tuned on the 4B model, so the comparison favours it somewhat.

Ruled out: `qwen3:4b` has the same digest as the thinking build, which would write long reasoning at about 5 tokens per second here. `qwen3.5:4b` reports 4.2B parameters, over the limit.

## Context strategy

The window is 8,192 tokens, with 400 reserved for the reply and 1,400 for tool schemas and the chat template.

1. **Tools return summaries**, under 1,500 characters each.
2. **Past turns are replayed as question and answer only.** Old tool results are not replayed.
3. **When the prompt is over budget**, the oldest turns are dropped first, then the oldest tool results of the current turn.
4. **The current incident is attached to each new question**, so "raise the work order" still works after older turns are dropped.

Token counts are estimated on the high side (2.5 characters per token). The system prompt and tool schemas never change, so Ollama can reuse its cached work on them: about 1 second instead of 39.

## How I read the data

- **Data centre water.** SOP-W01 excludes only residential buildings, so Data Centre 1 meets the leak rule every night with about 1.6 kl/h. Its flow is the same all week, day and night, so the tool says to verify first. The clear leak is at Tower 2 on 11 December.
- **Daytime energy average** uses weekday hours from 08:00 to 20:00 across the whole week.
- **Incident end times** are the last affected hourly reading.

## Known limitations

- The number check proves that a number came from a tool result, not that the sentence uses it correctly. During testing the model once said the SOP applies "for more than 4 hours"; 4 was a real number from another fact. A prompt change fixed that case, but the class of error remains.
- Numbers written as words are not checked, and the false-claim checks match common English phrasings only.
- Work-order consent is also English pattern matching. It leans towards refusing.
- Work orders need an SOP breach, so "raise a ticket for a broken lift" is declined.
- `run_queries.py` looks for key facts in each answer. I used it to spot failures, not as proof of correctness.
- One question is processed at a time, there is no authentication, and answers are not streamed.
- The model sometimes offers related data for something it cannot measure, such as PM2.5 when asked about humidity.

## With another day

1. A larger question set with paraphrases, scored on tool choice as well as wording.
2. Check each claim against the specific tool result it came from.
3. Streaming, since half a minute of silence is the worst part of using it.
4. Free-form work orders with an explicit confirmation step.
5. Authentication and per-user audit of work orders.

## How AI tools were used

I built this with Claude Code. It analysed the starter kit, proposed the design, and wrote most of the code, tests and documentation. I set the direction, approved the design before any code was written, and chose to have it build task by task. The design and the original plan are in `docs/superpowers/`.

Running the real model changed the code more than the plan did. The 69 planned tests passed before the first live run, which then scored 8/10. Reading the live answers led to the check for tool-free answers, the false-claim checks, stricter consent and support for groups of buildings.

## Time log

Elapsed time on 30 December 2026, from file and commit times:

| Work | Time |
| --- | --- |
| Brief, data analysis, design and plan | about 15 min |
| Tools, guards, agent loop, API and tests | about 5 min |
| Docker, live model runs and fixes | about 2 h 5 min, mostly waiting for the model |
| Model comparison, README and final checks | about 20 min |
