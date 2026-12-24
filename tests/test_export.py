"""The exports, record by record, from a workspace small enough to check by hand."""

from __future__ import annotations

import csv
import io
import json

import pytest

from evalbench.export import (
    _cell,
    preference_pairs,
    rating_records,
    ratings_csv,
    ratings_jsonl,
    results_jsonl,
)
from evalbench.runner import create_run
from evalbench.store import remove_model, save_suite
from tests.workspace import WHY, answer, tiny_workspace

OTHER = "id: other\ntitle: Other job\ntasks:\n  - {id: hello, prompt: Say hello.}\n"


@pytest.fixture
def ws():
    return tiny_workspace()


def second_suite(db, ids) -> int:
    """A second suite with one run and one rating, so a filter has something to leave out."""
    from evalbench.ratings import save_rating

    save_suite(db, OTHER)
    run = create_run(db, "other", [ids["alpha"], ids["beta"]], label="second")
    a = answer(db, run, "hello", ids["alpha"], "Hello.")
    b = answer(db, run, "hello", ids["beta"], "Hi there.")
    save_rating(db, {"result_a": a, "result_b": b, "preference": 1, "justification": WHY, "rater": "sam"})
    return run


def test_results_export_carries_every_field_of_every_finished_answer(ws):
    db, ids = ws
    lines = list(results_jsonl(db))
    assert all(line.endswith("}\n") and line.count("\n") == 1 for line in lines)
    rows = [json.loads(line) for line in lines]
    assert [r["result_id"] for r in rows] == [1, 2, 3, 4, 5, 6], "in the order they were stored"
    assert rows[3] == {
        "result_id": 4, "run_id": ids["first"], "run_label": "first", "suite": "mini", "task_id": "capital",
        "task_hash": db.scalar("SELECT task_hash FROM results WHERE id=4"), "category": "facts", "model": "Beta",
        "status": "done", "output": "=Paris, the city of light", "error": None, "finish_reason": "stop",
        "checks": [
            {"type": "contains", "label": "Contains", "passed": True, "weight": 1.0, "detail": "all present"},
            {"type": "length", "label": "Length (words)", "passed": False, "weight": 1.0, "detail": "6 words (max 3)"},
        ],
        "score": 0.5, "passed": False, "latency_ms": 500, "input_tokens": 26, "output_tokens": 8,
        "completed_at": "2026-01-02T03:04:05Z",
    }
    assert list(rows[3]) == [
        "result_id", "run_id", "run_label", "suite", "task_id", "task_hash", "category", "model", "status", "output",
        "error", "finish_reason", "checks", "score", "passed", "latency_ms", "input_tokens", "output_tokens", "completed_at",
    ]
    assert rows[0]["passed"] is True and rows[0]["score"] == 1.0
    # An answer no check graded has no verdict, and an answer that never came is still a row.
    assert rows[4]["passed"] is None and rows[4]["checks"] == []
    assert (rows[5]["status"], rows[5]["error"], rows[5]["output"], rows[5]["passed"]) == ("error", "timed out", None, None)
    assert "Très bien" in lines[4], "text is written as it is, not as escapes"


def test_results_export_leaves_out_answers_that_are_still_waiting(ws):
    db, ids = ws
    db.execute("UPDATE results SET status='pending' WHERE id=1")
    db.execute("UPDATE results SET status='running' WHERE id=2")
    assert [json.loads(x)["result_id"] for x in results_jsonl(db)] == [3, 4, 5, 6]


def test_results_export_can_be_narrowed_to_a_run_or_a_suite(ws):
    db, ids = ws
    other_run = second_suite(db, ids)
    ids_of = lambda **kw: [json.loads(x)["result_id"] for x in results_jsonl(db, **kw)]  # noqa: E731
    assert ids_of() == [1, 2, 3, 4, 5, 6, 7, 8]
    assert ids_of(run_id=other_run) == [7, 8]
    assert ids_of(run_id=ids["first"]) == [1, 2, 3, 4, 5, 6]
    assert ids_of(suite_id="mini") == [1, 2, 3, 4, 5, 6]
    assert ids_of(suite_id="other") == [7, 8]
    assert ids_of(run_id=ids["first"], suite_id="other") == []
    assert ids_of(run_id=0) == [], "run 0 is a run number like any other, not 'no filter'"


def test_a_rating_record_stands_on_its_own(ws):
    db, ids = ws
    first, second, third = rating_records(db)
    assert first == {
        "rating_id": 1, "created_at": "2026-01-03T00:00:00Z", "rater": "sam", "suite": "mini", "run_id": ids["first"],
        "task_id": "capital", "category": "facts", "system": "One word.", "prompt": "Name the capital of France.",
        "response_a": "Paris", "response_b": "=Paris, the city of light", "model_a": "Alpha", "model_b": "Beta",
        "preference": -2, "preference_label": "A is better", "winner": "a", "strength": 2,
        "scores": {"a": {"correctness": 5, "clarity": 4}, "b": {"correctness": 3}},
        "flags": {"a": [], "b": ["formatting", "verbose"]}, "justification": WHY, "confidence": "high", "seconds": 42,
    }
    # The sides are the rating's own: here the weaker answer was shown as A.
    assert (second["response_a"], second["model_a"], second["response_b"], second["model_b"]) == ("It is 5", "Beta", "4", "Alpha")
    assert (second["preference"], second["preference_label"], second["winner"], second["strength"]) == (3, "B is much better", "b", 3)
    assert second["system"] == "Be brief.", "the suite's system prompt when the task has none of its own"
    assert (third["preference"], third["preference_label"], third["winner"], third["strength"]) == (0, "About the same", "tie", 0)
    assert (third["rater"], third["confidence"], third["seconds"]) == ("kim", None, None)


def test_rating_exports_keep_text_as_it_is_and_one_record_per_line(ws):
    db, _ = ws
    lines = list(ratings_jsonl(db))
    assert [json.loads(x) for x in lines] == list(rating_records(db))
    assert all(x.endswith("}\n") and x.count("\n") == 1 for x in lines)
    assert "naïvely" in lines[0]


def test_rating_exports_can_be_narrowed_to_a_suite(ws):
    db, ids = ws
    second_suite(db, ids)
    assert [r["rating_id"] for r in rating_records(db)] == [1, 2, 3, 4]
    assert [r["rating_id"] for r in rating_records(db, "mini")] == [1, 2, 3]
    assert [json.loads(x)["rating_id"] for x in ratings_jsonl(db, "other")] == [4]
    assert [json.loads(x)["meta"]["rating_id"] for x in preference_pairs(db, "other")] == [4]
    assert [r["rating_id"] for r in csv.DictReader(io.StringIO(ratings_csv(db, "other")))] == ["4"]
    assert ratings_csv(db, "nothing").count("\n") == 1, "a header and no rows"


def test_a_rating_keeps_its_names_after_the_task_or_the_model_is_gone(ws):
    db, ids = ws
    # A model with results is archived, one without is deleted: either way the export names it.
    assert remove_model(db, ids["beta"]) == "archived"
    db.execute("DELETE FROM models WHERE id=?", (ids["beta"],))
    assert next(rating_records(db))["model_b"] == "Beta", "the name the run recorded"
    assert json.loads(next(results_jsonl(db, run_id=ids["first"], suite_id="mini")))["model"] == "Alpha"
    assert [json.loads(x)["model"] for x in results_jsonl(db)][1] == "Beta"
    snapshot = json.loads(db.scalar("SELECT snapshot FROM run_models WHERE model_id=?", (ids["beta"],)))
    del snapshot["label"]
    db.execute("UPDATE run_models SET snapshot=? WHERE model_id=?", (json.dumps(snapshot), ids["beta"]))
    assert next(rating_records(db))["model_b"] == str(ids["beta"]), "with no name left, its number"
    db.execute("DELETE FROM run_models WHERE model_id=?", (ids["beta"],))
    assert next(rating_records(db))["model_b"] == str(ids["beta"])
    assert list(rating_records(db))[1]["model_a"] == str(ids["beta"]), "on either side"
    assert [json.loads(x)["model"] for x in results_jsonl(db)][1] == str(ids["beta"])
    # A task that has since left the suite text of its run: the rating is still exported.
    db.execute("UPDATE runs SET suite_yaml=?", ("id: mini\ntitle: Mini job\ntasks:\n  - id: sum\n    prompt: What is 2 + 2?\n",))
    gone = next(rating_records(db))
    assert (gone["task_id"], gone["category"], gone["system"], gone["prompt"]) == ("capital", "", None, "")


def test_the_csv_has_one_column_per_field_and_per_rubric_dimension(ws):
    db, _ = ws
    text = ratings_csv(db)
    assert text.endswith("\n") and "\r" not in text
    header, *rows = list(csv.reader(io.StringIO(text)))
    assert header == [
        "rating_id", "created_at", "rater", "suite", "run_id", "task_id", "category", "prompt", "response_a",
        "response_b", "model_a", "model_b", "preference", "preference_label", "winner", "strength", "confidence",
        "seconds", "justification", "flags_a", "flags_b", "a_clarity", "a_correctness", "b_clarity", "b_correctness",
    ]
    assert rows[0] == [
        "1", "2026-01-03T00:00:00Z", "sam", "mini", "1", "capital", "facts", "Name the capital of France.", "Paris",
        "'=Paris, the city of light", "Alpha", "Beta", "-2", "A is better", "a", "2", "high", "42", WHY, "",
        "formatting|verbose", "4", "5", "", "3",
    ]
    assert rows[1][8:16] == ["It is 5", "4", "Beta", "Alpha", "3", "B is much better", "b", "3"]
    assert rows[1][16:] == ["", "", WHY, "", "", "", "", "", ""]
    assert len(rows) == 3


def test_flags_of_both_sides_are_exported(ws):
    db, ids = ws
    from evalbench.ratings import save_rating

    r = ids["results"]
    save_rating(db, {"result_a": r["a_capital"], "result_b": r["b_capital"], "preference": 1, "justification": WHY,
                     "rater": "kim", "flags": {"a": ["refusal", "incomplete"], "b": ["verbose"]},
                     "scores": {"b": {"safety": 2}}})
    row = list(csv.DictReader(io.StringIO(ratings_csv(db))))[-1]
    assert (row["flags_a"], row["flags_b"]) == ("incomplete|refusal", "verbose")
    assert (row["a_safety"], row["b_safety"], row["b_correctness"]) == ("", "2", "")


def test_a_rating_stored_without_scores_or_flags_has_empty_cells(ws):
    db, _ = ws
    db.execute("UPDATE ratings SET scores='{}', flags='{}' WHERE id=2")
    rows = list(csv.DictReader(io.StringIO(ratings_csv(db))))
    assert [rows[1][k] for k in ("flags_a", "flags_b", "a_clarity", "a_correctness", "b_clarity", "b_correctness")] == [""] * 6
    assert (rows[0]["a_correctness"], rows[0]["flags_b"]) == ("5", "formatting|verbose"), "the others keep theirs"
    db.execute("UPDATE ratings SET scores='{}', flags='{}'")
    header = ratings_csv(db).splitlines()[0]
    assert header.endswith(",flags_a,flags_b"), "with no score anywhere there are no rubric columns"


@pytest.mark.parametrize("lead", ["=", "+", "-", "@", "\t", "\r"])
def test_a_cell_a_spreadsheet_would_run_is_neutralised(lead):
    assert _cell(lead + "SUM(A1:A9)") == "'" + lead + "SUM(A1:A9)"


def test_other_cells_are_left_alone():
    for value in ("plain", "a=b", "", "'quoted", " =spaced", 7, -7, None, 0.5):
        assert _cell(value) is value


def test_preference_pairs_are_the_decisive_ratings(ws):
    db, _ = ws
    lines = list(preference_pairs(db))
    assert all(x.endswith("}\n") and x.count("\n") == 1 for x in lines)
    assert "naïvely" in lines[0]
    pairs = [json.loads(x) for x in lines]
    assert pairs == [
        {
            "prompt": "Name the capital of France.", "chosen": "Paris", "rejected": "=Paris, the city of light",
            "system": "One word.",
            "meta": {"suite": "mini", "task_id": "capital", "chosen_model": "Alpha", "rejected_model": "Beta",
                     "strength": 2, "rating_id": 1, "justification": WHY},
        },
        {
            # B was preferred here, so B's answer is the chosen one.
            "prompt": "What is 2 + 2?", "chosen": "4", "rejected": "It is 5", "system": "Be brief.",
            "meta": {"suite": "mini", "task_id": "sum", "chosen_model": "Alpha", "rejected_model": "Beta",
                     "strength": 3, "rating_id": 2, "justification": WHY},
        },
    ], "the tie is left out"
    strength = lambda n: [json.loads(x)["meta"]["rating_id"] for x in preference_pairs(db, min_strength=n)]  # noqa: E731
    assert (strength(1), strength(2), strength(3), strength(4)) == ([1, 2], [1, 2], [2], [])
    assert strength(0) == [1, 2], "a tie has no chosen answer at any strength"
