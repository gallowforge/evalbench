"""A stand-in for five models, to try `evalbench run` with no API key and no model on the machine.

It speaks the OpenAI chat-completions format and does one thing: for the bundled support triage
suite it replays the scripted answers of the demo's five invented models, as each of them answers
in the demo's latest run (data/demo/triage-plan.yaml), and reports the token counts the demo
records for the same answers. A run against it therefore ends on the demo's pass rates, costs and
verdict. Nothing here is a model. A model name it does not know, or a prompt that is not one of
the suite's, gets an error and never a made-up answer."""

from __future__ import annotations

import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from evalbench.demo import LYRA, MODELS, TRIAGE_ANSWERS, TRIAGE_ID, TRIAGE_PLAN, triage_tokens
from evalbench.store import BUNDLED
from evalbench.suites import parse_suite


def script() -> dict[str, dict[str, tuple[str, int, int]]]:
    """model name -> prompt -> (answer, input tokens, output tokens). A model answers to its
    label (Nimbus Pro) and to its id (nimbus-pro)."""
    suite = parse_suite((BUNDLED / f"{TRIAGE_ID}.yaml").read_text(encoding="utf-8"))
    answers = yaml.safe_load(TRIAGE_ANSWERS.read_text(encoding="utf-8"))
    plan = yaml.safe_load(TRIAGE_PLAN.read_text(encoding="utf-8"))
    ids = {m["label"]: m["model"] for m in (*MODELS, LYRA)}
    out: dict[str, dict[str, tuple[str, int, int]]] = {}
    for label, lines in plan["models"].items():
        latest = lines["runs"][-1] or {}
        replies = {}
        for task in suite.tasks:
            variant = latest.get(task.id, lines["default"])
            text = next(v["text"] for v in answers[task.id] if v["id"] == variant)
            replies[task.prompt.strip()] = (text.rstrip("\n"), *triage_tokens(suite.system, task.prompt, text))
        out[label] = out[ids[label]] = replies
    return out


def labels() -> list[str]:
    """The five models, in the order the demo lists them."""
    plan = yaml.safe_load(TRIAGE_PLAN.read_text(encoding="utf-8"))
    return [m["label"] for m in (*MODELS, LYRA) if m["label"] in plan["models"]]


def banner(host: str, port: int) -> str:
    """What `evalbench stand-in` prints when it starts."""
    return (f"Stand-in models at http://{host}:{port}/v1: {', '.join(labels())}.\n"
            "They replay the demo's scripted answers to the support triage suite. Ctrl+C stops them.")


def _refuse(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": "invalid_request_error"}}, status_code=status)


def create_app() -> FastAPI:
    app = FastAPI(title="Evalbench stand-in models")
    replies = script()

    @app.get("/v1/models")
    def models() -> dict:
        return {"object": "list", "data": [{"id": name, "object": "model", "created": 0, "owned_by": "evalbench-stand-in"}
                                            for name in labels()]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        body = await request.json()
        name = body.get("model")
        if name not in replies:
            return _refuse(404, f"the stand-in has no model '{name}'; it has {', '.join(labels())}")
        messages = body.get("messages") or [{}]
        prompt = messages[-1].get("content")
        reply = replies[name].get(prompt.strip()) if isinstance(prompt, str) else None
        if reply is None:
            return _refuse(400, "the stand-in only answers the tasks of the bundled support triage suite")
        text, tokens_in, tokens_out = reply
        return {
            "id": "chatcmpl-stand-in", "object": "chat.completion", "created": 0, "model": name,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out, "total_tokens": tokens_in + tokens_out},
        }

    return app
