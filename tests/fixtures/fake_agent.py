"""A coding agent that speaks ACP over stdio and does what ``FAKE_AGENT`` says.

``ok`` answers with what it was asked, ``tool`` runs a tool while it answers,
``asks`` wants a permission first, ``signed_out`` refuses a session,
``stubborn`` keeps its model whatever is chosen, and ``dies`` exits mid-answer.
``edits`` works on ``paper.md``: it asks to edit it, to write outside its folder and to run a
command, does what it may, and appends the task's last line. ``hangs`` edits, then waits.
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


def say(text, message="m1"):
    body = {"content": {"type": "text", "text": text}}
    update("agent_message_chunk", **body, **({"messageId": message} if message else {}))


def ask(kind, title, path=None):
    """Whether the client allows it."""
    call = {"toolCallId": title, "title": title, "kind": kind, "status": "pending"}
    if path:
        call["locations"] = [{"path": path}]
    update("tool_call", **call)
    send(id=99, method="session/request_permission", params={
        "sessionId": "s1", "toolCall": call,
        "options": [{"optionId": "yes", "kind": "allow_once", "name": "Yes"},
                    {"optionId": "no", "kind": "reject_once", "name": "No"}],
    })  # fmt: skip
    allowed = json.loads(sys.stdin.readline())["result"]["outcome"].get("optionId") == "yes"
    update("tool_call_update", toolCallId=title, status="completed" if allowed else "failed")
    return allowed


def edit(id, params):
    here = os.path.join(os.getcwd(), "paper.md")
    last = params["prompt"][0]["text"].strip().splitlines()[-1]
    say("On ")
    say("it.")
    if ask("edit", "Edit paper.md", here):
        with open(here, "a") as stream:
            stream.write(last + "\n")
    if MODE == "hangs":
        for _ in sys.stdin:
            pass
        os._exit(0)
    for kind, title, path in (("edit", "Edit ../notes", "../notes.md"), ("execute", "id", None)):
        if ask(kind, title, path):
            say("DID WHAT IT MUST NOT: " + title)
    send(id=id, result={"stopReason": "end_turn"})


def prompt(id, params):
    if MODE in ("edits", "hangs"):
        edit(id, params)
        return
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
    say("Warning: about to answer\n\n", None)  # as Codex does
    say(text[:20])
    say(text[20:])
    say(text)  # as Claude Code's adapter does
    update("usage_update", used=37, size=64000)
    send(id=id, result={"stopReason": "end_turn", "usage": {"inputTokens": 30, "outputTokens": 7}})


for line in sys.stdin:
    message = json.loads(line)
    method, id, params = message.get("method"), message.get("id"), message.get("params") or {}
    if method == "initialize":
        can = {"promptCapabilities": {"image": True}, "sessionCapabilities": {"resume": {}}}
        send(id=id, result={"protocolVersion": 1, "agentCapabilities": can})
    elif method == "session/new" and MODE == "signed_out":
        send(id=id, error={"code": -32000, "message": "Authentication required"})
    elif method in ("session/new", "session/resume"):
        send(id=id, result={"sessionId": "s1", "configOptions": options()})
    elif method == "session/set_config_option":
        if not (MODE == "stubborn" and params["configId"] == "model"):
            state[params["configId"]] = params["value"]
        send(id=id, result={"configOptions": options()})
    elif method == "session/prompt":
        prompt(id, params)
