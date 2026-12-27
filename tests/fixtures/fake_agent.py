"""A coding agent that speaks ACP over stdio and does what ``FAKE_AGENT`` says.

``ok`` answers with what it was asked, ``tool`` runs a tool while it answers,
``asks`` wants a permission first, ``signed_out`` refuses a session,
``stubborn`` keeps its model whatever is chosen, and ``dies`` exits mid-answer.
"""

import json
import os
import sys

MODE = os.environ.get("FAKE_AGENT", "ok")
state = {"model": "small", "effort": "low", "mode": "agent"}


def send(**body):
    print(json.dumps({"jsonrpc": "2.0", **body}), flush=True)


def option(id, category, values):
    return {"id": id, "category": category, "type": "select", "currentValue": state[id],
            "options": [{"value": v, "name": v.title()} for v in values]}  # fmt: skip


def options():
    return [option("model", "model", ["auto", "small", "large"]),
            option("effort", "thought_level", ["low", "high"]),
            option("mode", "mode", ["agent", "plan"])]  # fmt: skip


def update(what, **body):
    body["sessionUpdate"] = what
    send(method="session/update", params={"sessionId": "s1", "update": body})


def say(text):
    update("agent_message_chunk", content={"type": "text", "text": text})


def prompt(id, params):
    answer = "ok"
    if MODE == "dies":
        say("half an ans")
        print("out of memory", file=sys.stderr, flush=True)
        os._exit(1)
    if MODE == "tool":
        update("tool_call", toolCallId="t1", title="Read /etc/passwd", kind="read")
        say("root:x:0")
        sys.stdin.readline()  # the cancel
        send(id=id, result={"stopReason": "cancelled"})
        return
    if MODE == "asks":
        send(id=99, method="session/request_permission", params={
            "sessionId": "s1", "toolCall": {"toolCallId": "t1"},
            "options": [{"optionId": "yes", "kind": "allow_once", "name": "Yes"},
                        {"optionId": "no", "kind": "reject_once", "name": "No"}],
        })  # fmt: skip
        answer = json.loads(sys.stdin.readline())["result"]["outcome"].get("optionId")
    said = {"answer": answer, **state, "asked": params["prompt"], "cwd": os.listdir("."),
            "key": "SOME_API_KEY" in os.environ}  # fmt: skip
    text = json.dumps(said)
    say(text[:20])
    say(text[20:])
    send(id=id, result={"stopReason": "end_turn", "usage": {"inputTokens": 30, "outputTokens": 7}})


for line in sys.stdin:
    message = json.loads(line)
    method, id, params = message.get("method"), message.get("id"), message.get("params") or {}
    if method == "initialize":
        can = {"promptCapabilities": {"image": True}}
        send(id=id, result={"protocolVersion": 1, "agentCapabilities": can})
    elif method == "session/new" and MODE == "signed_out":
        send(id=id, error={"code": -32000, "message": "Authentication required"})
    elif method == "session/new":
        send(id=id, result={"sessionId": "s1", "configOptions": options()})
    elif method == "session/set_config_option":
        if not (MODE == "stubborn" and params["configId"] == "model"):
            state[params["configId"]] = params["value"]
        send(id=id, result={"configOptions": options()})
    elif method == "session/prompt":
        prompt(id, params)
