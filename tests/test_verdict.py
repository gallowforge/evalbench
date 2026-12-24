"""The verdict: the rule itself (shared cases, also run by the web tests), what a model costs,
and the endpoint and the command line on a real run."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from evalbench.app import create_app
from evalbench.cli import main, parse_price
from evalbench.db import SCHEMA, Database
from evalbench.suites import SuiteError, dump_suite, parse_suite
from evalbench.verdict import cost_per_1k, decide, explain, money, need, share, times, wilson
from tests.conftest import make_settings, wait_for_run

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/verdict-cases.json").read_text())


@pytest.mark.parametrize("case", CASES["need"], ids=lambda c: f"{c['bar']} of {c['attempted']}")
def test_need(case):
    assert need(case["bar"], case["attempted"]) == case["need"]


@pytest.mark.parametrize("case", CASES["wilson"], ids=lambda c: f"{c['passed']} of {c['attempted']}")
def test_wilson(case):
    got = wilson(case["passed"], case["attempted"])
    if case["interval"] is None:
        assert got is None
    else:
        assert got == pytest.approx(case["interval"], abs=1e-4)


@pytest.mark.parametrize("case", CASES["decide"], ids=lambda c: c["name"])
def test_decide(case):
    got = decide(case["candidates"], case["bar"], case["objective"])
    want = case["expect"]
    for key in ("pick", "order", "best", "unranked"):
        assert got[key] == want[key], key
    for model_id, row in want.get("rows", {}).items():
        assert got["rows"][int(model_id)] == row, model_id


def test_decide_refuses_an_unknown_objective():
    with pytest.raises(ValueError):
        decide([], 0.9, "vibes")


def test_cost_is_worked_out_from_the_tokens_the_run_used():
    rows = [
        {"status": "done", "input_tokens": 1000, "output_tokens": 200},
        {"status": "done", "input_tokens": 3000, "output_tokens": 400},
        {"status": "done", "input_tokens": None, "output_tokens": None},  # the server did not say
        {"status": "error", "input_tokens": None, "output_tokens": None},
    ]
    # (1000*3 + 200*15 + 3000*3 + 400*15) / 2 answers / 1e6 * 1000 answers
    assert cost_per_1k(rows, 3, 15) == pytest.approx(10.5)
    assert cost_per_1k(rows, 0, 0) == 0
    assert cost_per_1k(rows, None, 15) is None
    assert cost_per_1k(rows[2:], 3, 15) is None


def test_money():
    assert [money(x) for x in (0, 0.0312, 0.12, 0.7, 2.61, 48.5, 1234.5)] == ["$0", "$0.031", "$0.12", "$0.70", "$2.61", "$48.50", "$1,234"]
    assert [money(x) for x in (99.99, 99.996)] == ["$99.99", "$100"]


def test_the_bar_and_the_price_ratio_are_said_exactly():
    assert [share(x) for x in (0.9, 0.875, 0.3, 1)] == ["90%", "87.5%", "30%", "100%"]
    assert [times(x) for x in (21.75, 3.44, 1.2, 10, 1.0)] == ["22x", "3.4x", "1.2x", "10x", "1x"]
    models = [
        {"id": 1, "label": "Big", "passed": 8, "attempted": 8, "cost": 0.7, "latency_ms": 2100},
        {"id": 2, "label": "Small", "passed": 7, "attempted": 8, "cost": 0.5, "latency_ms": 900},
    ]
    lines = explain(models, decide(models, 0.875, "cost"))
    assert lines[0] == "Use Small: 7 of 8 right at the 87.5% bar, $0.50 per 1,000 answers."
    assert lines[1] == "Big gets 8 of 8, at 1.4x the price."


def test_the_terminal_says_which_model_and_why():
    models = [
        {"id": 1, "label": "Big", "passed": 24, "attempted": 24, "cost": 2.64, "latency_ms": 2100},
        {"id": 2, "label": "Small", "passed": 22, "attempted": 24, "cost": 0.12, "latency_ms": 900},
        {"id": 3, "label": "Unpriced", "passed": 23, "attempted": 24, "cost": None, "latency_ms": 800},
    ]
    lines = explain(models, decide(models, 0.9, "cost"))
    assert lines[0] == "Use Small: 22 of 24 right at the 90% bar, $0.12 per 1,000 answers."
    assert lines[1] == "Big gets 24 of 24, at 22x the price."
    assert "nothing to spare" in lines[2]
    assert lines[3] == "Not ranked for want of a price: Unpriced."
    assert explain(models, decide(models, 0.9, "speed"))[0] == "Use Unpriced: 23 of 24 right at the 90% bar, 0.8 s per answer."
    none = explain(models[1:2], decide(models[1:2], 0.95, "cost"))
    assert none == ["No model reaches the 95% bar.", "Closest: Small with 22 of 24 right, 1 short."]
    assert explain([], decide([], 0.9, "cost")) == ["No graded answers yet, so there is nothing to decide."]


def test_a_suite_can_set_its_own_bar():
    text = "id: s\ntitle: S\nbar: 0.85\ntasks:\n  - {id: a, prompt: hi}\n"
    suite = parse_suite(text)
    assert suite.bar == 0.85
    assert "\nbar: 0.85\n" in dump_suite(suite)
    assert parse_suite("id: s\ntitle: S\ntasks:\n  - {id: a, prompt: hi}\n").bar is None
    for bad in ("0", "1.5", "-0.2"):
        with pytest.raises(SuiteError):
            parse_suite(text.replace("0.85", bad))


def test_prices_are_stored_and_validated(client):
    m = client.post("/api/models", json={"provider": "anthropic", "model": "claude-haiku-5-5", "price_in": 1, "price_out": "5"}).json()
    assert (m["price_in"], m["price_out"]) == (1.0, 5.0)
    assert client.put(f"/api/models/{m['id']}", json={"label": "Renamed"}).json()["price_out"] == 5.0  # kept
    cleared = client.put(f"/api/models/{m['id']}", json={"price_in": "", "price_out": None}).json()
    assert (cleared["price_in"], cleared["price_out"]) == (None, None)
    free = client.post("/api/models", json={"provider": "anthropic", "model": "claude-haiku-5-5", "price_in": 0, "price_out": 0}).json()
    assert (free["price_in"], free["price_out"]) == (0.0, 0.0)  # zero is a price, not "unknown"
    assert client.post("/api/models", json={"provider": "anthropic", "model": "x", "price_in": -1}).status_code == 422
    assert client.post("/api/models", json={"provider": "anthropic", "model": "x", "price_in": "cheap"}).status_code == 422


def test_a_database_from_before_prices_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA.replace(",\n  price_in    REAL,\n  price_out   REAL", ""))
    assert "price_in" not in {r[1] for r in old.execute("PRAGMA table_info(models)")}
    old.execute(
        "INSERT INTO models(label, provider, model, created_at) VALUES('Old', 'anthropic', 'claude-haiku-5-5', '2026-01-01T00:00:00Z')"
    )
    old.execute("PRAGMA user_version=1")
    old.commit()
    old.close()
    db = Database(path)
    row = db.one("SELECT label, price_in, price_out FROM models")
    assert row == {"label": "Old", "price_in": None, "price_out": None}
    assert db.scalar("PRAGMA user_version") == 2
    db.close()
    Database(path).close()  # opening it again changes nothing


def test_verdict_on_a_real_run(tmp_path, fake_server):
    with TestClient(create_app(make_settings(tmp_path))) as client:
        assert client.get("/api/verdict/nope").status_code == 404
        empty = client.get("/api/verdict/core-battery").json()
        assert empty["models"] == [] and empty["decision"]["pick"] is None and empty["suite"]["bar"] == 0.9
        assert len(empty["suite"]["tasks"]) == 20
        base = {"provider": "openai-compatible", "base_url": fake_server["url"]}
        good = client.post("/api/models", json={**base, "model": "good-model", "label": "Good", "price_in": 3, "price_out": 15}).json()
        bad = client.post("/api/models", json={**base, "model": "bad-model", "label": "Bad", "price_in": 0, "price_out": 0}).json()
        run_id = client.post("/api/runs", json={"suite_id": "core-battery", "model_ids": [good["id"], bad["id"]]}).json()["id"]
        wait_for_run(client, run_id)
        v = client.get("/api/verdict/core-battery").json()
        by_label = {m["label"]: m for m in v["models"]}
        g, b = by_label["Good"], by_label["Bad"]
        assert (g["passed"], g["attempted"], b["passed"]) == (20, 20, 0)
        assert g["cost"] == pytest.approx((12 * 3 + 34 * 15) / 1000)  # the fake server reports 12 in, 34 out
        assert b["cost"] == 0
        assert g["interval"][1] == 1 and g["interval"][0] < 0.9
        assert v["decision"]["pick"] == good["id"] and v["decision"]["order"] == [good["id"]]
        assert v["decision"]["rows"][str(bad["id"])]["clears"] is False
        assert set(g["tasks"]) == {t["id"] for t in v["suite"]["tasks"]}
        assert all(t["ok"] for t in g["tasks"].values())
        miss = next(iter(b["tasks"].values()))
        assert miss["ok"] is False and miss["why"]
        assert g["categories"]["reasoning"] == [7, 7]
        assert v["history"][0]["models"][str(good["id"])] == {"passed": 20, "attempted": 20, "cost": g["cost"], "latency_ms": g["latency_ms"]}
        assert v["picks"] == [{"run_id": run_id, "pick": good["id"]}]
        # A price added after the run changes the cost, not what was measured.
        client.put(f"/api/models/{good['id']}", json={"price_in": 30, "price_out": 150})
        assert client.get("/api/verdict/core-battery").json()["models"][0]["cost"] == pytest.approx(g["cost"] * 10)


def test_a_run_cut_short_does_not_count_and_an_archived_model_leaves(tmp_path, fake_server):
    with TestClient(create_app(make_settings(tmp_path))) as client:
        base = {"provider": "openai-compatible", "base_url": fake_server["url"]}
        good = client.post("/api/models", json={**base, "model": "good-model", "label": "Good", "price_in": 3, "price_out": 15}).json()
        bad = client.post("/api/models", json={**base, "model": "bad-model", "label": "Bad", "price_in": 0, "price_out": 0}).json()
        body = {"suite_id": "core-battery", "model_ids": [good["id"], bad["id"]]}
        first = client.post("/api/runs", json=body).json()["id"]
        wait_for_run(client, first)
        second = client.post("/api/runs", json=body).json()["id"]
        wait_for_run(client, second)
        # The second run as it would stand had it been cancelled three answers in, with the weak
        # model lucky on those three: three of three is 100%, and at no cost it would be the pick.
        con = sqlite3.connect(tmp_path / "evalbench.db")
        ids = [r[0] for r in con.execute("SELECT id FROM results WHERE run_id=? AND model_id=? ORDER BY id", (second, bad["id"]))]
        con.executemany("UPDATE results SET passed=1, score=1 WHERE id=?", [(i,) for i in ids[:3]])
        con.executemany("UPDATE results SET status='pending', passed=NULL, score=NULL, output=NULL WHERE id=?", [(i,) for i in ids[3:]])
        con.execute("UPDATE runs SET status='cancelled' WHERE id=?", (second,))
        con.commit()
        con.close()
        v = client.get("/api/verdict/core-battery").json()
        by_label = {m["label"]: m for m in v["models"]}
        assert (by_label["Bad"]["passed"], by_label["Bad"]["attempted"], by_label["Bad"]["run_id"]) == (0, 20, first)
        assert by_label["Good"]["run_id"] == second  # it finished the second run, so that one counts
        assert v["decision"]["pick"] == good["id"]
        assert [sorted(p["models"]) for p in v["history"]] == [sorted([str(good["id"]), str(bad["id"])]), [str(good["id"])]]
        assert v["picks"] == [{"run_id": first, "pick": good["id"]}, {"run_id": second, "pick": good["id"]}]
        # A model that was retired is out of the running; its runs stay where they were.
        assert client.delete(f"/api/models/{good['id']}").json() == {"result": "archived"}
        v = client.get("/api/verdict/core-battery").json()
        assert [m["label"] for m in v["models"]] == ["Bad"] and v["decision"]["pick"] is None
        assert v["picks"] == [{"run_id": first, "pick": None}]
        assert len(client.get("/api/runs").json()) == 2


def test_price_spec():
    assert parse_price("orion-mini=0.15/0.6") == ("orion-mini", 0.15, 0.6)
    assert parse_price("qwen3:8b=0/0") == ("qwen3:8b", 0.0, 0.0)
    for bad in ("claude-haiku-5-5", "x=1", "x=a/b", "=1/2"):
        with pytest.raises(ValueError):
            parse_price(bad)


def test_headless_run_names_the_model_to_use(tmp_path, fake_server, monkeypatch, capsys):
    monkeypatch.setenv("EVALBENCH_DATA", str(tmp_path))
    suite = str(ROOT / "evalbench/data/suites/core-battery.yaml")
    good = f"openai-compatible:good-model@{fake_server['url']}"
    bad = f"openai-compatible:bad-model@{fake_server['url']}"
    common = ["run", suite, "--model", good, "--model", bad, "--ephemeral", "--allow-local-code"]
    assert main([*common, "--price", "good-model=3/15", "--price", "bad-model=0/0"]) == 0
    out = capsys.readouterr().out
    assert "Use good-model: 20 of 20 right at the 90% bar, $0.55 per 1,000 answers." in out
    assert main([*common, "--json", "--bar", "0.5"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["verdict"]["pick"] == "good-model" and data["verdict"]["bar"] == 0.5
    assert [m["clears"] for m in data["verdict"]["models"]] == [True, False]
    # Nothing clears when only the weak model runs, and --require-pick turns that into a failed build.
    assert main(["run", suite, "--model", bad, "--ephemeral", "--allow-local-code", "--require-pick"]) == 2
    captured = capsys.readouterr()
    assert "No model reaches the 90% bar." in captured.out and "no model reaches the 90% bar" in captured.err
    with pytest.raises(SystemExit, match="not one of the --model ids"):
        main([*common, "--price", "other=1/2"])
    with pytest.raises(SystemExit, match="model=in/out"):
        main([*common, "--price", "good-model"])
    # A bar or a price that cannot be meant is turned down in a sentence, before anything runs.
    for wrong in ("90", "0", "-0.5"):
        with pytest.raises(SystemExit, match="--bar is a share from 0 to 1"):
            main([*common, "--bar", wrong])
    with pytest.raises(SystemExit) as refused:
        main([*common, "--price", "good-model=-1/5"])
    assert isinstance(refused.value.code, str) and "price" in refused.value.code


def test_money_and_ratios_at_the_edges_of_each_format():
    # three decimals under ten cents, two from there up, none from a hundred dollars
    assert [money(x) for x in (0.0949, 0.095, 0.5, 0.995, 1.995, 99.995, 999.5)] == ["$0.095", "$0.10", "$0.50", "$0.99", "$2.00", "$100", "$1,000"]
    assert [times(x) for x in (9.0, 9.94, 9.95, 10.4, 99.6)] == ["9x", "9.9x", "10x", "10x", "100x"]
    assert [share(x) for x in (0.3333, 0.5)] == ["33.3%", "50%"]


def test_need_is_the_bar_rounded_up_and_never_below_zero():
    assert [need(0.9, n) for n in (0, 1, 10, 19, 20, 24)] == [0, 1, 9, 18, 18, 22]
    assert need(0.7, 10) == 7, "0.7 * 10 is 7.000000000000001 in floating point, and it still needs 7"
    assert need(1, 3) == 3 and need(0.0001, 3) == 1 and need(-1, 3) == 0


def test_wilson_by_hand():
    # 8 of 10 at z = 1.96: centre (0.8 + 0.19208) / 1.38416, half-width 1.96 * sqrt(0.016 + 0.009604) / 1.38416
    assert wilson(8, 10) == [0.4902, 0.9433]
    assert wilson(0, 5) == [0.0, 0.4345] and wilson(5, 5) == [0.5655, 1.0]
    assert wilson(1, 2, z=1.0) == [0.2113, 0.7887]
    assert wilson(0, 0) is None


def _model(mid, label, passed, cost, latency, attempted=10):
    return {"id": mid, "label": label, "passed": passed, "attempted": attempted, "cost": cost, "latency_ms": latency}


def test_the_terminal_says_how_the_pick_is_paid_for():
    free = [_model(1, "Home", 9, 0, 1500), _model(2, "Cloud", 10, 2.5, 400)]
    assert explain(free, decide(free, 0.9, "cost")) == [
        "Use Home: 9 of 10 right at the 90% bar, no API bill.",
        "Cloud gets 10 of 10, for $2.50 per 1,000 answers.",
        "It clears the bar with nothing to spare: one more miss and it would not.",
    ]
    # With no price on anything, the most accurate model is the pick and the line says why it has no cost.
    unpriced = [_model(1, "Home", 9, None, 1500), _model(2, "Cloud", 10, None, 400)]
    assert explain(unpriced, decide(unpriced, 0.8, "cost")) == [
        "Use Cloud: 10 of 10 right at the 80% bar, price not set.",
        "Not ranked for want of a price: Cloud, Home.",
    ]
    # The more accurate model has no price to compare, so nothing is said about what it would cost.
    mixed = [_model(1, "Home", 9, 0.4, 1500), _model(2, "Cloud", 10, None, 400)]
    assert explain(mixed, decide(mixed, 0.8, "cost")) == [
        "Use Home: 9 of 10 right at the 80% bar, $0.40 per 1,000 answers.",
        "Cloud gets 10 of 10.",
        "Not ranked for want of a price: Cloud.",
    ]
    cheap = [_model(1, "Home", 9, 1, 1500), _model(2, "Cloud", 10, 0, 400)]
    assert explain(cheap, decide(cheap, 0.8, "cost")) == ["Use Cloud: 10 of 10 right at the 80% bar, no API bill."]


def test_the_terminal_on_speed():
    models = [_model(1, "Quick", 9, 3.0, 450), _model(2, "Slow", 10, 0.5, 2100), _model(3, "Unclocked", 9, 0.1, None)]
    assert explain(models, decide(models, 0.9, "speed")) == [
        "Use Quick: 9 of 10 right at the 90% bar, 0.5 s per answer.",
        "Slow gets 10 of 10.",
        "It clears the bar with nothing to spare: one more miss and it would not.",
        "Not ranked for want of a measured speed: Unclocked.",
    ]
    assert explain(models[2:], decide(models[2:], 0.9, "speed")) == [
        "Use Unclocked: 9 of 10 right at the 90% bar, speed not measured.",
        "It clears the bar with nothing to spare: one more miss and it would not.",
        "Not ranked for want of a measured speed: Unclocked.",
    ]
    assert explain(models[:1], decide(models[:1], 0.5, "speed")) == ["Use Quick: 9 of 10 right at the 50% bar, 0.5 s per answer."]


def test_a_model_that_is_no_more_accurate_than_the_pick_is_not_mentioned():
    # Both get 9 of 10. The cheaper one is the pick, and the other is not "the more accurate model".
    level = [_model(1, "Dear", 9, 2.0, 400), _model(2, "Cheap", 9, 0.5, 400)]
    decision = decide(level, 0.8, "cost")
    assert (decision["pick"], decision["best"]) == (2, 2)
    assert explain(level, decision) == ["Use Cheap: 9 of 10 right at the 80% bar, $0.50 per 1,000 answers."]
    # The most accurate model on fewer examples than the pick: its share decides, not its count.
    fewer = [_model(1, "Pick", 9, 0.5, 400), _model(2, "Sharp", 5, 2.0, 400, attempted=5)]
    assert explain(fewer, decide(fewer, 0.8, "cost"))[1] == "Sharp gets 5 of 5, at 4x the price."
    # "Most accurate" by the rule's own ordering can be a different model with the same share as the pick.
    decision = {**decide(level, 0.8, "cost"), "best": 1}
    assert explain(level, decision) == ["Use Cheap: 9 of 10 right at the 80% bar, $0.50 per 1,000 answers."]


def test_no_pick_names_the_closest_model_and_how_far_short_it_is():
    models = [_model(1, "Near", 7, 1.0, 400), _model(2, "Far", 3, 0.1, 400)]
    assert explain(models, decide(models, 0.9, "cost")) == [
        "No model reaches the 90% bar.",
        "Closest: Near with 7 of 10 right, 2 short.",
    ]


def test_cost_counts_only_answers_that_reported_both_token_counts():
    rows = [
        {"status": "done", "input_tokens": 1000, "output_tokens": 100},
        {"status": "done", "input_tokens": 500, "output_tokens": None},
        {"status": "done", "input_tokens": None, "output_tokens": 50},
        {"status": "error", "input_tokens": 9000, "output_tokens": 9000},
    ]
    assert cost_per_1k(rows, 2, 10) == 3.0, "(1000 * 2 + 100 * 10) per answer, over a million tokens, times 1,000 answers"
    assert cost_per_1k(rows, 2, None) is None and cost_per_1k(rows, None, None) is None
    assert cost_per_1k(rows[1:], 2, 10) is None and cost_per_1k([], 2, 10) is None
    assert cost_per_1k([{"status": "done", "input_tokens": 0, "output_tokens": 0}], 2, 10) == 0.0
    assert cost_per_1k([{"status": "done", "input_tokens": 1, "output_tokens": 1}], 1, 1) == 0.002
    assert cost_per_1k([{"status": "done", "input_tokens": 1, "output_tokens": 0}], 0.1234, 5) == 0.000123


# ---------- the verdict page, on the hand-made workspace of tests/workspace.py ----------


def test_the_verdict_page_from_six_answers():
    from evalbench.verdict import verdict
    from tests.workspace import tiny_workspace

    db, ids = tiny_workspace()
    a, b, first = ids["alpha"], ids["beta"], ids["first"]
    assert verdict(db, "nope") is None
    page = verdict(db, "mini")
    human = page.pop("human")
    assert page == {
        "suite": {
            "id": "mini", "title": "Mini job", "description": "Two graded tasks and one for the judges.", "bar": 0.5,
            "exists": True,
            "tasks": [{"id": "sum", "title": "A sum", "category": "maths"}, {"id": "capital", "title": "capital", "category": "facts"}],
            "ungraded": 1,
        },
        "models": [
            {
                "id": a, "label": "Alpha", "color": "#2a78d6", "provider": "anthropic", "model": "alpha-1", "price_in": 3.0,
                "price_out": 15.0, "archived": False, "run_id": first, "run_label": "first", "run_at": "2026-01-02T03:00:00Z",
                "passed": 2, "attempted": 2, "pass_rate": 1.0, "interval": [0.3424, 1.0], "errors": 0, "latency_ms": 120,
                # tokens are averaged over all three answers: (20 + 24 + 12) / 3 in, (2 + 1 + 5) / 3 out,
                # and (56 * 3 + 8 * 15) / 3 answers / 1,000 is the cost of 1,000 answers
                "input_tokens": 18.7, "output_tokens": 2.7, "cost": 0.096,
                "categories": {"maths": [1, 1], "facts": [1, 1]},
                "tasks": {"sum": {"ok": True, "result_id": 1}, "capital": {"ok": True, "result_id": 3}},
            },
            {
                "id": b, "label": "Beta", "color": "#eb6834", "provider": "openai-compatible", "model": "beta-1", "price_in": 0.0,
                "price_out": 0.0, "archived": False, "run_id": first, "run_label": "first", "run_at": "2026-01-02T03:00:00Z",
                "passed": 0, "attempted": 2, "pass_rate": 0.0, "interval": [0.0, 0.6576], "errors": 1, "latency_ms": 400.0,
                "input_tokens": 24.0, "output_tokens": 7.0, "cost": 0.0,
                "categories": {"maths": [0, 1], "facts": [0, 1]},
                # each miss names the first check the answer failed
                "tasks": {"sum": {"ok": False, "result_id": 2, "why": "Exact answer"},
                          "capital": {"ok": False, "result_id": 4, "why": "Length (words)"}},
            },
        ],
        "history": [{
            "run_id": first, "label": "first", "created_at": "2026-01-02T03:00:00Z",
            "models": {a: {"passed": 2, "attempted": 2, "cost": 0.096, "latency_ms": 120},
                       b: {"passed": 0, "attempted": 2, "cost": 0.0, "latency_ms": 400.0}},
        }],
        "runs": 1,
        "decision": {
            "bar": 0.5, "objective": "cost", "pick": a, "order": [a], "best": a, "unranked": [],
            "rows": {a: {"need": 1, "margin": 1, "clears": True, "beaten_by": []},
                     b: {"need": 1, "margin": -1, "clears": False, "beaten_by": []}},
        },
        "picks": [{"run_id": first, "pick": a}],
    }
    assert human == {
        "models": {a: {"rating": 1110.9, "ci": None, "win_rate": 0.8333, "games": 3, "ties": 1},
                   b: {"rating": 889.1, "ci": None, "win_rate": 0.1667, "games": 3, "ties": 1}},
        "h2h": {f"{a}-{b}": {"wins": 2.5, "games": 3}}, "count": 3, "gaps": {}, "groups": [[a, b]], "tasks": 2, "min_tasks": 12,
    }


def test_a_miss_says_why_and_an_error_on_a_graded_task_is_a_miss():
    from evalbench.verdict import verdict
    from tests.workspace import tiny_workspace

    db, ids = tiny_workspace()
    b = ids["beta"]
    why = lambda: {t: row.get("why") for t, row in next(m for m in verdict(db, "mini")["models"] if m["id"] == b)["tasks"].items()}  # noqa: E731
    db.execute("UPDATE results SET status='error', error='rate limited', passed=NULL WHERE id=2")
    db.execute("""UPDATE results SET checks='[{"type":"contains","passed":true},{"type":"length","passed":false}]' WHERE id=4""")
    assert why() == {"sum": "rate limited", "capital": "length"}
    db.execute("UPDATE results SET error=NULL WHERE id=2")
    db.execute("""UPDATE results SET checks='[{"passed":false}]' WHERE id=4""")
    assert why() == {"sum": "no answer", "capital": "a check failed"}
    db.execute("UPDATE results SET checks='[]' WHERE id=4")
    assert why() == {"sum": "no answer", "capital": ""}
    beta = next(m for m in verdict(db, "mini")["models"] if m["id"] == b)
    assert (beta["passed"], beta["attempted"], beta["errors"], beta["categories"]) == (0, 2, 2, {"maths": [0, 1], "facts": [0, 1]})
    # tokens and cost come from the one answer that arrived
    assert (beta["input_tokens"], beta["output_tokens"], beta["latency_ms"]) == (26.0, 8.0, 500)


def test_the_bar_and_the_name_come_from_the_suite_as_it_is_now_or_from_its_last_run():
    from evalbench.verdict import DEFAULT_BAR, verdict
    from tests.workspace import SUITE, tiny_workspace

    db, ids = tiny_workspace()
    db.execute("UPDATE suites SET yaml=?", (SUITE.replace("bar: 0.5\n", "").replace("Mini job", "Mini job, renamed"),))
    page = verdict(db, "mini")
    assert DEFAULT_BAR == 0.9 and page["suite"]["bar"] == 0.9 and page["decision"]["bar"] == 0.9
    assert page["suite"]["title"] == "Mini job, renamed"
    assert page["decision"]["rows"][ids["alpha"]] == {"need": 2, "margin": 0, "clears": True, "beaten_by": []}
    # The suite was deleted: the page is built from the text its last run froze.
    db.execute("DELETE FROM suites")
    page = verdict(db, "mini")
    assert page["suite"]["exists"] is False and page["suite"]["title"] == "Mini job" and page["suite"]["bar"] == 0.5
    assert len(page["suite"]["tasks"]) == 2 and page["models"][0]["passed"] == 2
    # Suite text that no longer parses: the stored title, the default bar, and no task list.
    db.execute("INSERT INTO suites(id, title, yaml, created_at, updated_at) VALUES('mini', 'Stored title', 'tasks: [', 'x', 'x')")
    page = verdict(db, "mini")
    assert page["suite"] == {"id": "mini", "title": "Stored title", "description": "", "bar": 0.9, "exists": True, "tasks": [], "ungraded": 0}
    db.execute("DELETE FROM suites")
    db.execute("UPDATE runs SET suite_yaml='tasks: [', suite_title='Frozen title'")
    assert verdict(db, "mini")["suite"]["title"] == "Frozen title"


def test_each_model_is_judged_on_the_last_run_it_finished():
    from evalbench.runner import create_run
    from evalbench.verdict import verdict
    from tests.workspace import PASS, answer, tiny_workspace

    db, ids = tiny_workspace()
    a, b, first = ids["alpha"], ids["beta"], ids["first"]
    second = create_run(db, "mini", [a, b], label="second")
    for task in ("sum", "capital"):
        answer(db, second, task, b, "right", checks=PASS, score=1.0, passed=1, latency_ms=50, input_tokens=1000, output_tokens=1000)
    answer(db, second, "essay", b, "Kind.", latency_ms=50, input_tokens=1000, output_tokens=1000)
    answer(db, second, "sum", a, "4", checks=PASS, score=1.0, passed=1)
    # Alpha has answered one task of three in the second run: it keeps the first run.
    page = verdict(db, "mini")
    assert {m["label"]: (m["run_id"], m["run_label"], m["passed"]) for m in page["models"]} == {"Alpha": (first, "first", 2), "Beta": (second, "second", 2)}
    assert [m["label"] for m in page["models"]] == ["Beta", "Alpha"], "equally accurate, so the cheaper one is listed first"
    assert [(p["run_id"], sorted(p["models"])) for p in page["history"]] == [(first, [a, b]), (second, [b])]
    assert page["picks"] == [{"run_id": first, "pick": a}, {"run_id": second, "pick": b}]
    assert page["decision"]["pick"] == b and page["decision"]["rows"][a]["beaten_by"] == [b]
    assert page["runs"] == 2
    db.execute("UPDATE results SET status='running' WHERE run_id=? AND model_id=? AND task_id='capital'", (second, a))
    assert next(m for m in verdict(db, "mini")["models"] if m["id"] == a)["run_id"] == first
    # Today's name, colour and price are shown; with no colour of its own a model keeps the run's.
    db.execute("UPDATE models SET label='Beta 2', color='', price_in=1, price_out=2 WHERE id=?", (b,))
    beta = next(m for m in verdict(db, "mini")["models"] if m["id"] == b)
    assert (beta["label"], beta["color"], beta["price_in"], beta["price_out"], beta["cost"]) == ("Beta 2", "#eb6834", 1.0, 2.0, 3.0)
    db.execute("UPDATE models SET color='#101010' WHERE id=?", (b,))
    assert next(m for m in verdict(db, "mini")["models"] if m["id"] == b)["color"] == "#101010"
    # An archived model is out of the running, and so is one whose every answer is still waiting.
    db.execute("UPDATE models SET archived=1 WHERE id=?", (a,))
    page = verdict(db, "mini")
    assert [m["id"] for m in page["models"]] == [b]
    assert page["picks"] == [{"run_id": first, "pick": None}, {"run_id": second, "pick": b}], "the first run is left with Beta's 0 of 2"
    assert page["history"][1] == {"run_id": second, "label": "second", "created_at": page["history"][1]["created_at"],
                                  "models": {b: {"passed": 2, "attempted": 2, "cost": 3.0, "latency_ms": 50}}}
    assert list(page["history"][0]["models"]) == [b]
    # A model that was deleted outright keeps the name and colour its run recorded, and has no price.
    db.execute("DELETE FROM models WHERE id=?", (b,))
    gone = verdict(db, "mini")["models"][0]
    assert (gone["label"], gone["color"], gone["price_in"], gone["price_out"], gone["archived"], gone["cost"]) == ("Beta", "#eb6834", None, None, False, None)


def test_decide_names_the_objectives_it_knows():
    with pytest.raises(ValueError) as error:
        decide([], 0.9, "latency")
    assert str(error.value) == "objective must be one of cost, speed"


def _c(mid, passed, cost, latency, attempted=10):
    return {"id": mid, "passed": passed, "attempted": attempted, "cost": cost, "latency_ms": latency}


def test_a_tie_on_the_objective_goes_to_the_other_number():
    # Equally fast and equally accurate: the free one, then the priced one, then the one with no price.
    same_speed = [_c(1, 9, None, 200), _c(2, 9, 0.5, 200), _c(3, 9, 0, 200)]
    assert decide(same_speed, 0.9, "speed")["order"] == [3, 2, 1]
    # Equally cheap and equally accurate: the fastest, and last the one whose speed was not measured.
    same_cost = [_c(1, 9, 0.5, None), _c(2, 9, 0.5, 0.4), _c(3, 9, 0.5, 0)]
    assert decide(same_cost, 0.9, "cost")["order"] == [3, 2, 1]


def test_the_most_accurate_model_is_the_cheapest_of_those_that_tie_for_it():
    tied = [_c(1, 8, None, 100), _c(2, 8, 0.5, 100), _c(3, 8, 0, 100), _c(4, 7, 0, 100)]
    assert decide(tied, 0.9)["best"] == 3
    assert decide(tied[:2], 0.9)["best"] == 2, "a model with a price comes before one without"
    assert decide([_c(1, 8, 100, None), _c(2, 8, 100, 0.5), _c(3, 8, 100, 0)], 0.9, "speed")["best"] == 3


def test_a_model_with_no_price_neither_beats_nor_is_beaten():
    rows = decide([_c(1, 9, None, 100), _c(2, 8, 1.0, 100), _c(3, 9, 0.5, 100)], 0.5)["rows"]
    assert {i: row["beaten_by"] for i, row in rows.items()} == {1: [], 2: [3], 3: []}


def _alpha(db, ids):
    from evalbench.verdict import verdict

    return next((m for m in verdict(db, "mini")["models"] if m["id"] == ids["alpha"]), None)


def test_one_answer_still_being_written_keeps_a_run_out_of_the_verdict():
    from tests.workspace import tiny_workspace

    db, ids = tiny_workspace()
    assert _alpha(db, ids)["passed"] == 2
    db.execute("UPDATE results SET status='running' WHERE id=?", (ids["results"]["a_essay"],))
    assert _alpha(db, ids) is None, "the model has no finished run yet"
    db.execute("UPDATE results SET status='pending' WHERE id=?", (ids["results"]["a_essay"],))
    assert _alpha(db, ids) is None


def test_only_graded_answers_to_graded_tasks_are_listed():
    from tests.workspace import SUITE, tiny_workspace

    db, ids = tiny_workspace()
    # An answer that arrived but was never graded is left out, and the ones after it are kept.
    db.execute("UPDATE results SET passed=NULL, score=NULL WHERE id=?", (ids["results"]["a_sum"],))
    alpha = _alpha(db, ids)
    assert (alpha["passed"], alpha["attempted"]) == (1, 1)
    assert alpha["tasks"] == {"capital": {"ok": True, "result_id": ids["results"]["a_capital"]}}
    assert alpha["categories"] == {"facts": [1, 1]}
    # The run froze a suite in which the first task has no checks: the same.
    db, ids = tiny_workspace()
    db.execute("UPDATE runs SET suite_yaml=?", (SUITE.replace("    checks:\n      - {type: exact, expect: 4}\n", ""),))
    alpha = _alpha(db, ids)
    assert list(alpha["tasks"]) == ["capital"] and alpha["categories"] == {"facts": [1, 1]}


def test_a_model_that_reported_no_tokens_has_no_token_average_and_no_cost():
    from tests.workspace import tiny_workspace

    db, ids = tiny_workspace()
    db.execute("UPDATE results SET input_tokens=NULL, output_tokens=NULL WHERE model_id=?", (ids["alpha"],))
    alpha = _alpha(db, ids)
    assert (alpha["input_tokens"], alpha["output_tokens"], alpha["cost"]) == (None, None, None)


def test_an_archived_model_that_never_ran_this_suite_changes_nothing():
    from evalbench.store import create_model
    from evalbench.verdict import verdict
    from tests.workspace import tiny_workspace

    db, ids = tiny_workspace()
    before = verdict(db, "mini")
    gamma = create_model(db, {"provider": "anthropic", "model": "gamma-1", "label": "Gamma"})["id"]
    db.execute("UPDATE models SET archived=1 WHERE id=?", (gamma,))
    assert verdict(db, "mini") == before


def test_equally_accurate_models_are_listed_priced_first():
    from evalbench.verdict import verdict
    from tests.workspace import PASS, tiny_workspace

    db, ids = tiny_workspace()
    db.execute("UPDATE results SET passed=1, score=1.0, checks=? WHERE model_id=? AND task_id IN ('sum', 'capital')",
               (json.dumps(PASS), ids["beta"]))
    db.execute("UPDATE models SET price_in=NULL WHERE id=?", (ids["alpha"],))
    page = verdict(db, "mini")
    assert [(m["label"], m["passed"], m["cost"]) for m in page["models"]] == [("Beta", 2, 0.0), ("Alpha", 2, None)]
