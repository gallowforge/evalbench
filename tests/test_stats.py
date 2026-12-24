"""Run pages, the scoreboard and the header counts, on the hand-made workspace of
tests/workspace.py. Every number here can be worked out from the six answers it holds."""

from __future__ import annotations

import pytest

from evalbench.runner import create_run
from evalbench.stats import overview, run_detail, run_list, scoreboard, summarize, task_answers
from evalbench.store import save_suite
from tests.workspace import FAIL, HALF, PASS, SUITE, answer, tiny_workspace

ALPHA = {
    "total": 3, "done": 3, "errors": 0, "pending": 0, "scored": 2, "attempted": 2, "passed": 2, "pass_rate": 1.0,
    "mean_score": 1.0, "latency_ms": 120, "output_tokens": 3, "categories": {"maths": 1.0, "facts": 1.0},
}
# Beta's third answer never came, but to a task with no checks, so it is an error and not a miss.
BETA = {
    "total": 3, "done": 2, "errors": 1, "pending": 0, "scored": 2, "attempted": 2, "passed": 0, "pass_rate": 0.0,
    "mean_score": 0.25, "latency_ms": 400.0, "output_tokens": 7, "categories": {"maths": 0.0, "facts": 0.0},
}
BRIEF = ("pass_rate", "mean_score", "errors", "latency_ms", "scored", "attempted", "passed")


@pytest.fixture
def ws():
    return tiny_workspace()


def second_run(db, ids) -> int:
    """Alpha now misses the sum and fails to answer the capital; Beta gets the capital right."""
    run = create_run(db, "mini", [ids["alpha"], ids["beta"]], label="second")
    answer(db, run, "sum", ids["alpha"], "5", checks=FAIL, score=0.0, passed=0)
    answer(db, run, "capital", ids["alpha"], None, status="error", error="rate limited", finish_reason=None)
    answer(db, run, "essay", ids["alpha"], "Kind words.")
    answer(db, run, "sum", ids["beta"], "Five", checks=FAIL, score=0.0, passed=0)
    answer(db, run, "capital", ids["beta"], "Paris", checks=[HALF[0], {**HALF[1], "passed": True}], score=1.0, passed=1)
    answer(db, run, "essay", ids["beta"], "Well done.")
    db.execute("UPDATE runs SET status='done', created_at='2026-01-09T03:00:00Z' WHERE id=?", (run,))
    return run


def test_summary_of_one_models_answers():
    rows = [
        {"status": "done", "task_id": "a", "category": "x", "passed": 1, "score": 1.0, "latency_ms": 100, "output_tokens": 10},
        {"status": "done", "task_id": "b", "category": "x", "passed": 0, "score": 0.5, "latency_ms": 300, "output_tokens": None},
        {"status": "done", "task_id": "c", "category": "y", "passed": None, "score": None, "latency_ms": None, "output_tokens": 5},
        {"status": "error", "task_id": "d", "category": "y", "passed": None, "score": None, "latency_ms": None, "output_tokens": None},
        {"status": "error", "task_id": "e", "category": "z", "passed": None, "score": None, "latency_ms": None, "output_tokens": None},
        {"status": "pending", "task_id": "f", "category": "z", "passed": None, "score": None, "latency_ms": None, "output_tokens": None},
        {"status": "running", "task_id": "g", "category": "z", "passed": None, "score": None, "latency_ms": None, "output_tokens": None},
    ]
    # Task e has no checks: its error is counted as an error but is not a miss.
    assert summarize(rows, frozenset({"e"})) == {
        "total": 7, "done": 3, "errors": 2, "pending": 2, "scored": 2, "attempted": 3, "passed": 1,
        "pass_rate": 0.3333, "mean_score": 0.5, "latency_ms": 200.0, "output_tokens": 5, "categories": {"x": 0.5, "y": 0.0},
    }
    assert summarize(rows)["attempted"] == 4 and summarize(rows)["categories"] == {"x": 0.5, "y": 0.0, "z": 0.0}
    assert summarize([]) == {
        "total": 0, "done": 0, "errors": 0, "pending": 0, "scored": 0, "attempted": 0, "passed": 0, "pass_rate": None,
        "mean_score": None, "latency_ms": None, "output_tokens": None, "categories": {},
    }
    one = summarize(rows[:1])
    assert (one["latency_ms"], one["output_tokens"], one["pass_rate"], one["mean_score"]) == (100, 10, 1.0, 1.0)
    assert summarize(rows[2:3])["pass_rate"] is None, "an answer with no verdict is not an attempt"


def test_the_run_list_gives_each_model_its_numbers(ws):
    db, ids = ws
    (run,) = run_list(db)
    assert run == {
        "id": ids["first"], "suite_id": "mini", "suite_title": "Mini job", "label": "first", "status": "done",
        "created_at": "2026-01-02T03:00:00Z", "started_at": "2026-01-02T03:00:01Z", "finished_at": "2026-01-02T03:05:00Z",
        "models": [
            {"id": ids["alpha"], "label": "Alpha", "color": "#2a78d6", **{k: ALPHA[k] for k in BRIEF}},
            {"id": ids["beta"], "label": "Beta", "color": "#eb6834", **{k: BETA[k] for k in BRIEF}},
        ],
        "progress": {"total": 6, "finished": 6},
        "tasks": 3,
    }


def test_the_run_list_is_newest_first_and_can_be_narrowed(ws):
    db, ids = ws
    second = second_run(db, ids)
    save_suite(db, SUITE.replace("id: mini", "id: twin"))
    third = create_run(db, "twin", [ids["alpha"]], label="third")
    assert [r["id"] for r in run_list(db)] == [third, second, ids["first"]]
    assert [r["id"] for r in run_list(db, "mini")] == [second, ids["first"]]
    assert [r["id"] for r in run_list(db, "twin")] == [third]
    assert [r["id"] for r in run_list(db, limit=2)] == [third, second]
    assert [r["id"] for r in run_list(db, "mini", limit=1)] == [second]
    waiting = run_list(db, "twin")[0]
    assert waiting["progress"] == {"total": 3, "finished": 0} and waiting["tasks"] == 3
    assert waiting["models"][0]["pass_rate"] is None and waiting["models"][0]["attempted"] == 0
    # An answer that errored is finished; one that is running is not.
    db.execute("UPDATE results SET status='error' WHERE run_id=? AND task_id='sum'", (third,))
    db.execute("UPDATE results SET status='running' WHERE run_id=? AND task_id='capital'", (third,))
    assert run_list(db, "twin")[0]["progress"] == {"total": 3, "finished": 1}


def test_the_run_page(ws):
    db, ids = ws
    assert run_detail(db, 99) is None
    page = run_detail(db, ids["first"])
    results = page.pop("results")
    assert page == {
        "id": ids["first"], "suite_id": "mini", "suite_title": "Mini job", "label": "first", "status": "done",
        "created_at": "2026-01-02T03:00:00Z", "started_at": "2026-01-02T03:00:01Z", "finished_at": "2026-01-02T03:05:00Z",
        "tasks": [
            {"id": "sum", "title": "A sum", "category": "maths", "checks": 1},
            {"id": "capital", "title": "capital", "category": "facts", "checks": 2},
            {"id": "essay", "title": "essay", "category": "writing", "checks": 0},
        ],
        "categories": ["maths", "facts", "writing"],
        "models": [
            {"id": ids["alpha"], "label": "Alpha", "provider": "anthropic", "base_url": None, "model": "alpha-1",
             "api_key_env": None, "params": {}, "concurrency": 4, "color": "#2a78d6", "summary": ALPHA},
            {"id": ids["beta"], "label": "Beta", "provider": "openai-compatible", "base_url": "http://192.0.2.1:1234/v1",
             "model": "beta-1", "api_key_env": None, "params": {}, "concurrency": 1, "color": "#eb6834", "summary": BETA},
        ],
        "progress": {"total": 6, "finished": 6},
        # two pairs to judge: the essay has one answer only, so it is not a pair
        "rating": {"total": 2, "rated": 0, "remaining": 2},
    }
    assert [r["id"] for r in results] == [1, 2, 3, 4, 5, 6]
    assert results[0] == {
        "id": 1, "run_id": ids["first"], "task_id": "sum", "task_hash": db.scalar("SELECT task_hash FROM results WHERE id=1"),
        "category": "maths", "model_id": ids["alpha"], "status": "done", "score": 1.0, "passed": 1, "latency_ms": 120,
        "input_tokens": 20, "output_tokens": 2, "finish_reason": "stop", "error": None, "checks": PASS,
    }
    assert "output" not in results[0], "the grid does not carry the answers"
    db.execute("UPDATE results SET status='pending' WHERE id=1")
    db.execute("UPDATE results SET status='running' WHERE id=2")
    assert run_detail(db, ids["first"])["progress"] == {"total": 6, "finished": 4}


def test_one_tasks_answers_side_by_side(ws):
    db, ids = ws
    assert task_answers(db, 99, "capital") is None
    assert task_answers(db, ids["first"], "nope") is None
    page = task_answers(db, ids["first"], "capital")
    task = page["task"]
    assert (task["id"], task["title"], task["category"], task["prompt"]) == ("capital", "", "facts", "Name the capital of France.")
    assert task["system"] == "One word." and "rubric" not in task
    assert [(c["type"], c["expect"], c["max"]) for c in task["checks"]] == [("contains", "Paris", None), ("length", None, 3)]
    assert task_answers(db, ids["first"], "sum")["task"]["system"] == "Be brief.", "the suite's, when the task has none"
    assert [a["model_id"] for a in page["answers"]] == [ids["alpha"], ids["beta"]]
    assert page["answers"][1] == {
        "id": 4, "run_id": ids["first"], "task_id": "capital", "task_hash": page["answers"][0]["task_hash"],
        "category": "facts", "model_id": ids["beta"], "status": "done", "output": "=Paris, the city of light", "error": None,
        "finish_reason": "stop", "latency_ms": 500, "input_tokens": 26, "output_tokens": 8, "checks": HALF, "score": 0.5,
        "passed": 0, "completed_at": "2026-01-02T03:04:05Z",
    }


def test_the_scoreboard_of_one_run(ws):
    db, ids = ws
    board = scoreboard(db, "mini")
    assert board == {
        "suite_id": "mini",
        "models": [
            {"id": ids["alpha"], "label": "Alpha", "color": "#2a78d6", "provider": "anthropic", "model": "alpha-1",
             "auto": {"run_id": ids["first"], **ALPHA},
             "human": {"rating": 1110.9, "ci": None, "win_rate": 0.8333, "games": 3, "ties": 1}},
            {"id": ids["beta"], "label": "Beta", "color": "#eb6834", "provider": "openai-compatible", "model": "beta-1",
             "auto": {"run_id": ids["first"], **BETA},
             "human": {"rating": 889.1, "ci": None, "win_rate": 0.1667, "games": 3, "ties": 1}},
        ],
        "categories": ["maths", "facts", "writing"],
        "task_titles": {"sum": "A sum", "capital": "capital", "essay": "essay"},
        "history": [{
            "run_id": ids["first"], "label": "first", "created_at": "2026-01-02T03:00:00Z",
            "models": {ids["alpha"]: {"pass_rate": 1.0, "mean_score": 1.0}, ids["beta"]: {"pass_rate": 0.0, "mean_score": 0.25}},
        }],
        "regressions": [],
        # Alpha was preferred twice and tied once, whichever side it was shown on
        "h2h": {f"{ids['alpha']}-{ids['beta']}": {"wins": 2.5, "games": 3}},
        "ratings": 3,
        "runs": 1,
    }
    assert scoreboard(db, "nope") == {
        "suite_id": "nope", "models": [], "categories": [], "task_titles": {}, "history": [], "regressions": [],
        "h2h": {}, "ratings": 0, "runs": 0,
    }


def test_the_scoreboard_says_what_changed_between_two_runs(ws):
    db, ids = ws
    second = second_run(db, ids)
    board = scoreboard(db, "mini")
    assert board["runs"] == 2 and [p["run_id"] for p in board["history"]] == [ids["first"], second]
    assert board["history"][1]["models"] == {
        ids["alpha"]: {"pass_rate": 0.0, "mean_score": 0.0}, ids["beta"]: {"pass_rate": 0.5, "mean_score": 0.5},
    }
    # Each model is shown on its latest run, the more accurate one first.
    assert [(m["label"], m["auto"]["run_id"], m["auto"]["pass_rate"]) for m in board["models"]] == [
        ("Beta", second, 0.5), ("Alpha", second, 0.0),
    ]
    result = lambda task, model: db.scalar(  # noqa: E731
        "SELECT id FROM results WHERE run_id=? AND task_id=? AND model_id=?", (second, task, ids[model])
    )
    assert board["regressions"] == [
        {
            "model_id": ids["alpha"], "from_run": ids["first"], "to_run": second, "regressed": 1, "fixed": 0,
            "changes": [
                {"task_id": "sum", "category": "maths", "kind": "regression", "result_id": result("sum", "alpha")},
                {"task_id": "capital", "category": "facts", "kind": "errored", "result_id": result("capital", "alpha")},
            ],
        },
        {
            "model_id": ids["beta"], "from_run": ids["first"], "to_run": second, "regressed": 0, "fixed": 1,
            "changes": [{"task_id": "capital", "category": "facts", "kind": "fixed", "result_id": result("capital", "beta")}],
        },
    ]


def test_an_edited_task_is_not_blamed_on_the_model(ws):
    db, ids = ws
    second = second_run(db, ids)
    db.execute("UPDATE results SET task_hash='edited' WHERE run_id=?", (second,))
    alpha, beta = scoreboard(db, "mini")["regressions"]
    assert [(c["task_id"], c["kind"]) for c in alpha["changes"]] == [("capital", "errored"), ("sum", "task_changed")]
    assert [(c["task_id"], c["kind"]) for c in beta["changes"]] == [("capital", "task_changed")]
    assert (alpha["regressed"], alpha["fixed"], beta["regressed"], beta["fixed"]) == (0, 0, 0, 0)


def test_what_changed_is_read_from_a_models_last_two_runs(ws):
    db, ids = ws
    second = second_run(db, ids)
    # An answer that errors after a miss is no news, and a task new to the second run has no before.
    db.execute("UPDATE results SET passed=0, score=0 WHERE run_id=? AND task_id='capital' AND model_id=?", (ids["first"], ids["alpha"]))
    db.execute("UPDATE results SET passed=NULL WHERE run_id=? AND task_id='sum' AND model_id=?", (ids["first"], ids["beta"]))
    alpha, beta = scoreboard(db, "mini")["regressions"]
    assert [(c["task_id"], c["kind"]) for c in alpha["changes"]] == [("sum", "regression")]
    assert [(c["task_id"], c["kind"]) for c in beta["changes"]] == [("capital", "fixed")]
    # A third run that only Alpha has answered: Alpha is compared on runs two and three, Beta as before.
    third = create_run(db, "mini", [ids["alpha"], ids["beta"]], label="third")
    answer(db, third, "sum", ids["alpha"], "4", checks=PASS, score=1.0, passed=1)
    board = scoreboard(db, "mini")
    alpha, beta = board["regressions"]
    assert (alpha["from_run"], alpha["to_run"], alpha["fixed"]) == (second, third, 1)
    assert [(c["task_id"], c["kind"]) for c in alpha["changes"]] == [("sum", "fixed")]
    assert (beta["from_run"], beta["to_run"]) == (ids["first"], second)
    latest = {m["label"]: m["auto"]["run_id"] for m in board["models"]}
    assert latest == {"Alpha": third, "Beta": second}
    assert [p["run_id"] for p in board["history"]] == [ids["first"], second, third]
    assert board["history"][2]["models"] == {ids["alpha"]: {"pass_rate": 1.0, "mean_score": 1.0}}


def test_the_overview_counts_what_is_there(ws):
    db, ids = ws
    page = overview(db)
    assert page["counts"] == {"suites": 1, "models": 2, "runs": 1, "answers": 5, "ratings": 3, "checks_run": 6}
    assert page["rating"] == [{"suite_id": "mini", "title": "Mini job", "total": 2, "rated": 0, "remaining": 2}]
    assert page["demo"] is False
    assert [(b["id"], b["title"], b["suite_id"], b["runs"], b["ratings"]) for b in page["boards"]] == [("mini", "Mini job", "mini", 1, 3)]
    assert page["boards"][0] == {"id": "mini", "title": "Mini job", **scoreboard(db, "mini")}
    assert page["recent_runs"] == run_list(db)
    # A suite nobody has run has no board and nothing to rate; an archived model is not counted.
    save_suite(db, "id: aaa\ntitle: A first\ntasks:\n  - {id: hello, prompt: Say hello.}\n")
    db.execute("UPDATE models SET archived=1 WHERE id=?", (ids["beta"],))
    db.set_meta("demo", "1")
    page = overview(db)
    assert page["counts"] == {"suites": 2, "models": 1, "runs": 1, "answers": 5, "ratings": 3, "checks_run": 6}
    assert [b["id"] for b in page["boards"]] == ["mini"] and [r["suite_id"] for r in page["rating"]] == ["mini"]
    assert page["demo"] is True
    for _ in range(7):
        create_run(db, "aaa", [ids["alpha"]])
    page = overview(db)
    assert len(page["recent_runs"]) == 6 and page["counts"]["runs"] == 8
    assert [b["id"] for b in page["boards"]] == ["aaa", "mini"], "boards in title order"


def test_a_summary_rounds_shares_to_four_places_and_the_median_to_one():
    rows = [
        {"status": "done", "task_id": "a", "category": "x", "passed": 1, "score": 1.0, "latency_ms": 100, "output_tokens": None},
        {"status": "done", "task_id": "b", "category": "x", "passed": 0, "score": 0.0, "latency_ms": 101, "output_tokens": 5},
        {"status": "done", "task_id": "c", "category": "x", "passed": 0, "score": 0.0, "latency_ms": 100.24, "output_tokens": 5},
        {"status": "done", "task_id": "d", "category": "y", "passed": None, "score": None, "latency_ms": 100.33, "output_tokens": None},
    ]
    s = summarize(rows)
    assert (s["pass_rate"], s["mean_score"], s["categories"]) == (0.3333, 0.3333, {"x": 0.3333})
    assert s["latency_ms"] == 100.3, "between 100.24 and 100.33"
    assert s["output_tokens"] == 2, "ten tokens over four answers: an answer that reported none counts as none"


def test_the_run_list_stops_at_a_hundred_unless_asked(ws):
    db, ids = ws
    for n in range(100):
        create_run(db, "mini", [ids["alpha"]], label=f"extra {n}")
    assert len(run_list(db)) == 100
    assert len(run_list(db, limit=200)) == 101


def test_equally_accurate_models_are_ordered_by_the_judges_then_by_score(ws):
    db, ids = ws
    b = ids["beta"]
    # Beta now passes both tasks, with a lower score, and the judges' three ratings are turned round.
    db.execute("UPDATE results SET passed=1, score=0.9 WHERE model_id=? AND task_id IN ('sum', 'capital')", (b,))
    db.execute("UPDATE ratings SET preference=-preference")
    rows = scoreboard(db, "mini")["models"]
    assert [(m["label"], m["auto"]["pass_rate"], m["auto"]["mean_score"], m["human"]["rating"]) for m in rows] == [
        ("Beta", 1.0, 0.9, 1110.9), ("Alpha", 1.0, 1.0, 889.1),
    ]
    # With no ratings, and both models failing everything, the higher mean score comes first.
    db.execute("DELETE FROM ratings")
    db.execute("UPDATE results SET passed=0, score=0.0 WHERE task_id IN ('sum', 'capital')")
    db.execute("UPDATE results SET score=0.5 WHERE model_id=? AND task_id='capital'", (b,))
    rows = scoreboard(db, "mini")["models"]
    assert [(m["label"], m["auto"]["pass_rate"], m["auto"]["mean_score"], m["human"]) for m in rows] == [
        ("Beta", 0.0, 0.25, None), ("Alpha", 0.0, 0.0, None),
    ]


def test_a_run_in_which_every_answer_failed_to_arrive_is_still_a_models_latest(ws):
    db, ids = ws
    second = create_run(db, "mini", [ids["alpha"]], label="second")
    for task in ("sum", "capital", "essay"):
        answer(db, second, task, ids["alpha"], None, status="error", error="timed out", finish_reason=None)
    alpha = next(m for m in scoreboard(db, "mini")["models"] if m["label"] == "Alpha")
    assert (alpha["auto"]["run_id"], alpha["auto"]["pass_rate"], alpha["auto"]["errors"]) == (second, 0.0, 3)


def test_a_model_with_nothing_finished_is_listed_only_if_the_judges_rated_it(ws):
    from evalbench.store import create_model

    db, ids = ws
    gamma = create_model(db, {"provider": "openai", "model": "gamma-1", "label": "Gamma"})["id"]
    create_run(db, "mini", [gamma], label="waiting")
    db.execute("UPDATE results SET status='pending' WHERE model_id=?", (ids["alpha"],))
    rows = scoreboard(db, "mini")["models"]
    assert [(m["label"], m["auto"] is None, m["human"] is None) for m in rows] == [("Alpha", True, False), ("Beta", False, False)]
    db.execute("DELETE FROM ratings")
    rows = scoreboard(db, "mini")["models"]
    assert [(m["label"], m["auto"]["run_id"], m["human"]) for m in rows] == [("Beta", ids["first"], None)]
