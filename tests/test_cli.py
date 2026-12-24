import json
import re
import shlex
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from evalbench.cli import main, parse_model_spec
from evalbench.standin import banner, create_app
from evalbench.suites import parse_suite

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_validate_reports_each_file(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: regex}]}]")
    code = main(["validate", str(ROOT / "evalbench/data/suites/core-battery.yaml"), str(bad)])
    out = capsys.readouterr().out
    assert code == 1
    assert "core-battery: 20 tasks (reasoning 7, constraints 7, debugging 6), 28 checks" in out
    assert "'regex' needs pattern" in out


def test_model_spec():
    assert parse_model_spec("anthropic:claude-haiku-5-5") == {"provider": "anthropic", "model": "claude-haiku-5-5", "base_url": None, "label": "claude-haiku-5-5"}
    spec = parse_model_spec("openai-compatible:qwen3-8b@http://localhost:1234/v1")
    assert spec["base_url"] == "http://localhost:1234/v1" and spec["model"] == "qwen3-8b"
    with pytest.raises(ValueError):
        parse_model_spec("just-a-name")


def test_headless_run_gates_on_pass_rate(tmp_path, fake_server, monkeypatch, capsys):
    monkeypatch.setenv("EVALBENCH_DATA", str(tmp_path))
    suite = str(ROOT / "evalbench/data/suites/core-battery.yaml")
    good = f"openai-compatible:good-model@{fake_server['url']}"
    bad = f"openai-compatible:bad-model@{fake_server['url']}"
    assert main(["run", suite, "--model", good, "--fail-under", "0.9", "--ephemeral", "--allow-local-code"]) == 0
    assert "20/20  passed" in capsys.readouterr().out
    assert main(["run", suite, "--model", good, "--model", bad, "--fail-under", "0.9", "--ephemeral", "--allow-local-code"]) == 2
    capsys.readouterr()
    # Without a sandbox the python tasks are errors, never run unprotected, and count as not passed.
    assert main(["run", suite, "--model", good, "--fail-under", "0.9", "--ephemeral"]) == 2
    assert "15/20  passed" in capsys.readouterr().out


@pytest.fixture
def stand_in():
    """`evalbench stand-in`, on a real socket: the five demo models, replaying their triage answers."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/v1"
    server.should_exit = True
    thread.join(timeout=5)


def readme_session() -> tuple[list[str], str]:
    """The README's `evalbench run` session: the command as its arguments, and what it printed."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = next(b for b in re.findall(r"```console\n(.*?)```", readme, re.S) if "$ evalbench run " in b)
    lines = block.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("$ evalbench run "))
    end = next(i for i in range(start, len(lines)) if not lines[i].endswith("\\"))
    command = " ".join(line.removesuffix("\\").strip() for line in lines[start:end + 1]).removeprefix("$ evalbench ")
    return shlex.split(command), "\n".join(lines[end + 1:])


def test_the_readme_session_is_what_the_stand_in_prints(stand_in, monkeypatch, capsys):
    # The README shows one terminal session and says how to redo it. This redoes it: the same
    # command, against the stand-in models the package ships, has to print the same lines.
    argv, shown = readme_session()
    assert argv[0] == "run" and sum(a == "--model" for a in argv) == 5
    monkeypatch.chdir(ROOT)  # the README names the suite by its path in the repository
    assert main([a.replace("$URL", stand_in) for a in argv]) == 0
    assert capsys.readouterr().out == shown


def test_the_readme_shows_what_stand_in_prints():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"```console\n$ evalbench stand-in\n{banner('127.0.0.1', 8486)}\n```" in readme
    assert "$ URL=http://127.0.0.1:8486/v1\n$ evalbench run " in readme


def test_the_stand_in_answers_only_what_it_was_given():
    with TestClient(create_app()) as c:
        assert [m["id"] for m in c.get("/v1/models").json()["data"]] == ["Nimbus Pro", "Atlas 70B", "Orion Mini", "Vega 8B", "Lyra Flash"]
        suite = parse_suite((ROOT / "evalbench/data/suites/support-triage.yaml").read_text(encoding="utf-8"))
        ask = {"messages": [{"role": "system", "content": suite.system}, {"role": "user", "content": suite.tasks[0].prompt}]}
        by_label = c.post("/v1/chat/completions", json={"model": "Orion Mini", **ask}).json()
        by_id = c.post("/v1/chat/completions", json={"model": "orion-mini", **ask}).json()
        assert by_label["choices"] == by_id["choices"] and by_label["usage"] == by_id["usage"]
        assert json.loads(by_label["choices"][0]["message"]["content"])["category"]
        # It is not a model: a name or a prompt it was not given gets an error, never an invented answer.
        unknown = c.post("/v1/chat/completions", json={"model": "gpt-9", **ask})
        assert unknown.status_code == 404 and "Nimbus Pro" in unknown.json()["error"]["message"]
        off_script = c.post("/v1/chat/completions", json={"model": "Orion Mini", "messages": [{"role": "user", "content": "What is 2 + 2?"}]})
        assert off_script.status_code == 400 and "support triage" in off_script.json()["error"]["message"]
        assert c.post("/v1/chat/completions", json={"model": "Orion Mini"}).status_code == 400
