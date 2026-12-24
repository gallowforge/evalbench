"""A workspace small enough to check by hand: one suite of three tasks, two models, two runs and
three ratings, written straight into the database. The tests of the exports, the run pages and
the stores read it back and compare whole records, so a renamed field or a swapped side shows."""

from __future__ import annotations

from evalbench.db import Database, dumps
from evalbench.ratings import save_rating
from evalbench.runner import create_run
from evalbench.store import create_model, save_suite

SUITE = """\
id: mini
title: Mini job
description: Two graded tasks and one for the judges.
bar: 0.5
system: Be brief.
tasks:
  - id: sum
    title: A sum
    category: maths
    prompt: What is 2 + 2?
    checks:
      - {type: exact, expect: 4}
  - id: capital
    category: facts
    prompt: Name the capital of France.
    system: One word.
    checks:
      - {type: contains, expect: Paris}
      - {type: length, max: 3}
  - id: essay
    category: writing
    prompt: Say something kind.
"""

PASS = [{"type": "exact", "label": "Exact answer", "passed": True, "weight": 1.0, "detail": 'matched "4"'}]
FAIL = [{"type": "exact", "label": "Exact answer", "passed": False, "weight": 1.0, "detail": 'expected "4", got "5"'}]
HALF = [
    {"type": "contains", "label": "Contains", "passed": True, "weight": 1.0, "detail": "all present"},
    {"type": "length", "label": "Length (words)", "passed": False, "weight": 1.0, "detail": "6 words (max 3)"},
]
WHY = "A answers in one word, as asked; B pads it out, naïvely."


def answer(db: Database, run_id: int, task_id: str, model_id: int, output: str | None, **fields) -> int:
    """Fills in one answer of a run, the way the runner does when a model replies."""
    values = {"status": "done", "output": output, "finish_reason": "stop", "latency_ms": 100, "input_tokens": 10,
              "output_tokens": 5, "checks": "[]", "score": None, "passed": None, "error": None,
              "completed_at": "2026-01-02T03:04:05Z", **fields}
    if not isinstance(values["checks"], str):
        values["checks"] = dumps(values["checks"])
    db.execute(
        f"UPDATE results SET {', '.join(f'{k}=?' for k in values)} WHERE run_id=? AND task_id=? AND model_id=?",
        (*values.values(), run_id, task_id, model_id),
    )
    return db.scalar("SELECT id FROM results WHERE run_id=? AND task_id=? AND model_id=?", (run_id, task_id, model_id))


def tiny_workspace() -> tuple[Database, dict]:
    db = Database(":memory:")
    save_suite(db, SUITE)
    alpha = create_model(db, {"provider": "anthropic", "model": "alpha-1", "label": "Alpha", "price_in": 3, "price_out": 15})["id"]
    beta = create_model(db, {"provider": "openai-compatible", "model": "beta-1", "label": "Beta",
                             "base_url": "http://192.0.2.1:1234/v1", "price_in": 0, "price_out": 0})["id"]
    first = create_run(db, "mini", [alpha, beta], label="first")
    r = {
        "a_sum": answer(db, first, "sum", alpha, "4", checks=PASS, score=1.0, passed=1, latency_ms=120, input_tokens=20, output_tokens=2),
        "b_sum": answer(db, first, "sum", beta, "It is 5", checks=FAIL, score=0.0, passed=0, latency_ms=300, input_tokens=22, output_tokens=6),
        "a_capital": answer(db, first, "capital", alpha, "Paris", checks=[HALF[0], {**HALF[1], "passed": True, "detail": "1 word (max 3)"}],
                            score=1.0, passed=1, latency_ms=80, input_tokens=24, output_tokens=1),
        "b_capital": answer(db, first, "capital", beta, "=Paris, the city of light", checks=HALF, score=0.5, passed=0,
                            latency_ms=500, input_tokens=26, output_tokens=8),
        "a_essay": answer(db, first, "essay", alpha, "Très bien, you did well today.", latency_ms=200, input_tokens=12, output_tokens=5),
        "b_essay": answer(db, first, "essay", beta, None, status="error", error="timed out", finish_reason=None,
                          latency_ms=None, input_tokens=None, output_tokens=None),
    }
    db.execute("UPDATE runs SET status='done', created_at='2026-01-02T03:00:00Z', started_at='2026-01-02T03:00:01Z', "
               "finished_at='2026-01-02T03:05:00Z' WHERE id=?", (first,))
    ratings = [
        save_rating(db, {"result_a": r["a_capital"], "result_b": r["b_capital"], "preference": -2, "justification": WHY,
                         "scores": {"a": {"correctness": 5, "clarity": 4}, "b": {"correctness": 3}},
                         "flags": {"b": ["verbose", "formatting"]}, "confidence": "high", "rater": "sam", "seconds": 42,
                         "run_id": first, "created_at": "2026-01-03T00:00:00Z"}),
        save_rating(db, {"result_a": r["b_sum"], "result_b": r["a_sum"], "preference": 3, "justification": WHY,
                         "rater": "sam", "created_at": "2026-01-03T00:01:00Z"}),
        save_rating(db, {"result_a": r["a_sum"], "result_b": r["b_sum"], "preference": 0, "justification": WHY,
                         "rater": "kim", "created_at": "2026-01-03T00:02:00Z"}),
    ]
    return db, {"alpha": alpha, "beta": beta, "first": first, "results": r, "ratings": ratings}
