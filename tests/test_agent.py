import json

from app import config, context
from app.tools import SCHEMAS
from tests.conftest import call, say

CHECK = call("check_sop", sop_id="SOP-H02", building="GIFT-D1")
CREATE = call("create_work_order", building="GIFT-D1", sop_id="SOP-H02")


def test_answers_from_a_tool_result(make_agent):
    agent, _ = make_agent(call("get_building", building="GIFT-D1"), say("Vikram Desai manages it."))
    result = agent.ask("s", "Who manages GIFT-D1?")
    assert result["answer"] == "Vikram Desai manages it."
    assert result["tool_calls"][0]["arguments"] == {"building": "GIFT-D1"}


def test_recovers_from_unknown_tool_and_bad_json(make_agent):
    agent, model = make_agent(
        call("fetch_building", id="D1"),
        say('<tool_call>{"name": "get_building", oops</tool_call>'),
        say('<tool_call>{"name": "get_building", "arguments": {"building": "D1"}}</tool_call>'),
        say("It is a data centre."))
    result = agent.ask("s", "What is D1?")
    assert [c["ok"] for c in result["tool_calls"]] == [False, False, True]
    assert "Available tools" in model.prompts[1][-1]["content"]
    assert result["answer"] == "It is a data centre."


def test_repeated_call_stops_and_uses_tool_result(make_agent):
    agent, model = make_agent(CHECK, CHECK, CHECK, CHECK)
    result = agent.ask("s", "Was the chilled water OK?")
    assert len(model.prompts) == 3
    assert "Peak 11.2 °C" in result["answer"]


def test_answer_without_any_tool_is_sent_back_once(make_agent):
    agent, model = make_agent(
        say("There is no data for that."), call("get_building", building="GIFT-X9"),
        say("GIFT-X9 does not exist."))
    result = agent.ask("s", "What was the PM2.5 at GIFT-X9?")
    assert "Look this up with a tool" in model.prompts[1][-1]["content"]
    assert "no data for that" not in str(model.prompts[1])  # its own draft would anchor it
    assert result["answer"] == "GIFT-X9 does not exist."


def test_small_talk_needs_no_tool(make_agent):
    agent, model = make_agent(say("Hello."), say("Hello."))
    assert agent.ask("s", "Hi")["answer"] == "Hello."
    assert len(model.prompts) == 2


def test_fallback_without_tools_repeats_the_known_incident(make_agent, store):
    store.add_turn("s", "q", "a", [], "SOP-H02: Data Centre 1")
    agent, _ = make_agent(*[say("Wait 77 hours.")] * 3)
    answer = agent.ask("s", "What next?")["answer"]
    assert "77" not in answer and "SOP-H02: Data Centre 1" in answer


def test_step_limit(make_agent):
    replies = [call("get_building", building=f"X{i}") for i in range(20)]
    agent, model = make_agent(*replies)
    assert "does not exist" in agent.ask("s", "hello")["answer"]
    assert len(model.prompts) == config.MAX_STEPS


def test_invented_number_is_corrected_then_replaced(make_agent):
    agent, _ = make_agent(CHECK, say("It hit 14.8 °C."), say("It hit 14.9 °C."))
    answer = agent.ask("s", "Was the chilled water OK?")["answer"]
    assert "14." not in answer.replace("14:00", "") and "11.2" in answer


def test_false_claim_of_a_work_order_is_replaced(make_agent, store):
    claim = say("It peaked at 11.2 °C. A P1 work order has been raised.")
    agent, _ = make_agent(CHECK, claim, claim)
    answer = agent.ask("s", "Was the chilled water OK?")["answer"]
    assert "has been raised" not in answer and "Peak 11.2 °C" in answer
    assert store.work_orders() == []


def test_false_claim_of_notifying_someone_is_replaced(make_agent):
    claim = say("Work order 1 has been created. Vikram Desai has been notified.")
    agent, _ = make_agent(CREATE, claim, claim)
    answer = agent.ask("s", "Raise a work order for D1 chilled water")["answer"]
    assert "has been notified" not in answer and "Work order 1 created" in answer


def test_sample_conversation_creates_one_work_order(make_agent, store):
    agent, model = make_agent(
        CHECK, say("Yes, it peaked at 11.2 °C."),
        CREATE, call("search_sops", query="SOP-H02"), say("Raise a P1 to HVAC-Critical."),
        CREATE, say("Done."))
    agent.ask("s", "Was anything wrong with the chilled water at the data centre?")
    second = agent.ask("s", "What does our SOP say we should do about it?")
    assert second["tool_calls"][0]["ok"] is False  # tried to create without being asked
    assert store.work_orders() == []
    assert "SOP-H02: Data Centre 1 (GIFT-D1)" in model.prompts[2][-1]["content"]
    agent.ask("s", "OK, go ahead and raise the work order.")
    assert len(store.work_orders()) == 1


def test_long_conversation_fits_and_keeps_the_incident(make_agent, store):
    for i in range(20):
        store.add_turn("s", f"question {i} " + "x" * 1500, "answer " + "y" * 1500, [], "SOP-H02: D1")
    agent, model = make_agent(say("Hello."), say("Hello."))
    agent.ask("s", "And now?")
    prompt = model.prompts[0]
    assert context.size(prompt) <= config.PROMPT_BUDGET
    assert "SOP-H02: D1" in prompt[-1]["content"]
    assert "question 19" in prompt[-3]["content"]


def test_tool_schemas_fit_the_reserved_overhead():
    assert context.tokens(json.dumps(SCHEMAS)) < config.OVERHEAD


def test_sessions_are_separate(make_agent):
    agent, model = make_agent(*[say("Hello.")] * 4)
    agent.ask("a", "first session")
    agent.ask("b", "second session")
    assert "first session" not in str(model.prompts[2])
