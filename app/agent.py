"""The agent loop: the model picks tools, code runs them, code checks the answer."""
import json
import re

from app import config, context
from app.data import ToolError
from app.guards import ungrounded, wants_work_order
from app.tools import SCHEMAS

TOOL_TAG = re.compile(r"<tool_call>(.*?)(?:</tool_call>|$)", re.S)
APOLOGY = "I could not complete that request."


def extract_calls(reply: dict) -> list[tuple]:
    """Return (name, args) pairs. A call that cannot be parsed becomes (None, None)."""
    calls = [(c.get("function", {}).get("name"), c.get("function", {}).get("arguments"))
             for c in reply.get("tool_calls") or []]
    if not calls:  # small models sometimes write the call as text
        content = (reply.get("content") or "").strip()
        blobs = TOOL_TAG.findall(content)
        if not blobs and content.startswith("{") and '"name"' in content:
            blobs = [content]
        for blob in blobs:
            try:
                data = json.loads(blob)
                calls.append((data["name"], data.get("arguments", {})))
            except (ValueError, KeyError, TypeError):
                calls.append((None, None))
    parsed = []
    for name, args in calls:
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                name, args = None, None
        parsed.append((name, args))
    return parsed


class Agent:
    def __init__(self, llm, toolbox, store):
        self.llm, self.toolbox, self.store = llm, toolbox, store

    def ask(self, session_id: str, message: str) -> dict:
        turns = self.store.turns(session_id)
        incident = turns[-1]["incident"] if turns else None
        may_create = wants_work_order(message, turns[-1]["answer"] if turns else "", incident or "")
        past = context.history(turns)
        current = [context.user_message(message, incident)]
        old_facts = [fact for turn in turns for fact in turn["facts"]]
        facts, evidence, log, seen = [], [], [], set()
        answer, corrected, repeats = None, False, 0

        for _ in range(config.MAX_STEPS):
            reply = self.llm.chat(context.fit(past, current, config.PROMPT_BUDGET), SCHEMAS)
            calls = extract_calls(reply)

            if not calls:
                text = (reply.get("content") or "").strip()
                bad = ungrounded(text, " ".join(evidence + old_facts), message)
                if text and not bad:
                    answer = text
                    break
                if corrected:
                    break  # second bad answer: use the tool results instead
                corrected = True
                current += [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content":
                        f"These values are not in any tool result: {', '.join(bad) or 'empty answer'}. "
                        "Call a tool if you need data, then answer using only tool results."},
                ]
                continue

            current.append({"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": n or "invalid", "arguments": a if isinstance(a, dict) else {}}}
                for n, a in calls]})
            for name, args in calls:
                key = json.dumps([name, args], sort_keys=True)
                if name and key in seen:
                    repeats += 1
                    result = {"error": "You already made this exact call. Use the earlier result "
                                       "and answer the user now."}
                else:
                    seen.add(key)
                    result, incident = self._run(name, args, session_id, may_create, incident)
                    evidence.append(json.dumps(result, ensure_ascii=False))
                    facts.append(result.get("summary") or result["error"])
                log.append({"name": name, "arguments": args, "ok": "error" not in result,
                            "result": result.get("summary") or result["error"]})
                current.append({"role": "tool", "tool_name": name or "invalid",
                                "content": json.dumps(result, ensure_ascii=False)})
            if repeats >= 2:
                break

        if answer is None:
            useful = [c["result"] for c in log if c["ok"]] or [c["result"] for c in log[-1:]]
            answer = " ".join(useful) if useful else APOLOGY
        self.store.add_turn(session_id, message, answer, facts, incident)
        return {"session_id": session_id, "answer": answer, "tool_calls": log}

    def _run(self, name, args, session_id, may_create, incident):
        if name is None:
            return {"error": "That tool call was not valid JSON. Send the tool name and a JSON "
                             "object of arguments."}, incident
        try:
            result = self.toolbox.run(name, args, session_id, may_create)
        except ToolError as error:
            return {"error": str(error)}, incident
        if name == "check_sop" and result.get("results"):
            incident = result["summary"].split(" | ")[0]
        return result, incident
