import asyncio
import math
import random

import pytest

from evalbench.db import Database
from evalbench.demo import load_demo
from evalbench.ratings import (
    MIN_TASKS,
    RatingError,
    bootstrap,
    bradley_terry,
    fit,
    groups,
    human_board,
    next_pair,
    progress,
    quantile,
    save_rating,
)
from evalbench.sandbox import Sandbox

# ---------- the fit ----------
#
# docs/statistics.md describes the model. These tests check it against cases worked by hand,
# against the equations its maximum must satisfy, and against a second algorithm.


def mm(games, prior=1.0, steps=200_000):
    """Hunter's minorise-maximise iteration (2004): an independent way to the same maximum."""
    players = sorted({p for a, b, _ in games for p in (a, b)})
    wins = dict.fromkeys(players, 0.0)
    n = {}
    for a, b, s in games:
        wins[a] += s
        wins[b] += 1 - s
        n[a, b] = n.get((a, b), 0) + 1
        n[b, a] = n.get((b, a), 0) + 1
    strength = dict.fromkeys(players, 1.0)
    for _ in range(steps):
        new = {
            i: (wins[i] + prior / 2)
            / (prior / (strength[i] + 1) + sum(n[i, j] / (strength[i] + strength[j]) for j in players if (i, j) in n))
            for i in players
        }
        moved = max(abs(math.log(new[i] / strength[i])) for i in players)
        strength = new
        if moved < 1e-13:
            break
    return strength


def random_games(rng, models, count, ties=0.15):
    skill = [rng.gauss(0, 1) for _ in range(models)]
    games = []
    for _ in range(count):
        a, b = rng.sample(range(models), 2)
        p = 1 / (1 + math.exp(skill[b] - skill[a]))
        games.append((a, b, 0.5 if rng.random() < ties else 1.0 if rng.random() < p else 0.0))
    return games


def test_two_models_by_hand():
    """Without the prior, two models have a closed form: the odds are wins over losses, so
    12 wins in 16 is 3 to 1, and 3 to 1 is 400 * log10(3) rating points."""
    r = bradley_terry([(1, 2, 1.0)] * 12 + [(1, 2, 0.0)] * 4, prior=0)
    assert r[1] - r[2] == pytest.approx(400 * math.log10(3), abs=1e-9)
    assert (r[1] + r[2]) / 2 == pytest.approx(1000)


def test_three_models_by_hand():
    """Records that are exactly what strengths 1 : 2 : 4 predict (1 of 3, 1 of 5, 1 of 3) must
    give those strengths back: the maximum is where expected wins equal observed wins."""
    games = [(1, 2, 1.0)] + [(1, 2, 0.0)] * 2 + [(1, 3, 1.0)] + [(1, 3, 0.0)] * 4 + [(2, 3, 1.0)] + [(2, 3, 0.0)] * 2
    f = fit(games, prior=0)
    assert f.converged
    assert f.strength == pytest.approx({1: 1.0, 2: 2.0, 3: 4.0}, rel=1e-12)


def test_a_tie_is_half_a_win_each():
    """Two ties weigh what one win each weighs."""
    assert bradley_terry([(1, 2, 0.5)] * 2 + [(1, 3, 1.0), (2, 3, 0.0)]) == pytest.approx(
        bradley_terry([(1, 2, 1.0), (1, 2, 0.0), (1, 3, 1.0), (2, 3, 0.0)])
    )


def test_the_fit_solves_the_likelihood_equations():
    """At the maximum of the penalised likelihood every model's observed wins, plus the half
    win of its virtual draw, equal the wins its strength predicts."""
    rng = random.Random(5)
    for _ in range(25):
        games = random_games(rng, rng.randint(2, 7), rng.randint(4, 150))
        f = fit(games)
        assert f.converged and f.steps < 20
        for i, si in f.strength.items():
            observed = sum(s if a == i else 1 - s for a, b, s in games if i in (a, b)) + 0.5
            expected = si / (si + 1) + sum(si / (si + f.strength[b if a == i else a]) for a, b, _ in games if i in (a, b))
            assert observed == pytest.approx(expected, abs=1e-8)


def test_newton_and_minorise_maximise_agree():
    rng = random.Random(3)
    for _ in range(40):
        games = random_games(rng, rng.randint(2, 7), rng.randint(3, 120))
        assert fit(games).strength == pytest.approx(mm(games), rel=1e-8)


def test_equal_records_give_equal_ratings():
    games = [(1, 2, 1.0), (2, 1, 1.0), (1, 2, 0.5)]
    r = bradley_terry(games)
    assert abs(r[1] - r[2]) < 1e-6 and abs(r[1] - 1000) < 1e-6


def test_stronger_model_rates_higher_and_stays_finite():
    games = [(1, 2, 1.0)] * 8 + [(2, 3, 1.0)] * 8
    f = fit(games)
    r = f.ratings()
    assert f.converged and r[1] > r[2] > r[3]
    assert all(abs(v) < 5000 for v in r.values()), "the prior keeps an unbeaten model finite"


def test_without_the_prior_an_unbeaten_model_has_no_fit_and_says_so():
    assert not fit([(1, 2, 1.0)] * 8, prior=0).converged
    assert fit([(1, 2, 1.0)] * 8).converged


def test_without_the_prior_a_chain_of_unbeaten_models_is_reported_and_does_not_crash():
    """Every strength runs off to infinity here, past what a float can hold in either direction."""
    games = [(2, 6, 1.0), (5, 2, 0.0), (3, 6, 1.0), (2, 6, 1.0), (4, 5, 0.0), (3, 2, 0.0), (5, 4, 1.0), (1, 2, 1.0)]
    for record in (games, [(a, b, 1 - s) for a, b, s in games]):
        result = fit(record, prior=0)
        assert not result.converged
        assert all(0 < s < math.inf for s in result.strength.values())
        assert all(math.isfinite(r) for r in result.ratings().values())
    assert fit(games).converged


def test_ratings_ignore_side_and_order():
    games = [(1, 2, 1.0), (1, 2, 0.0), (2, 1, 1.0), (3, 1, 0.5), (2, 3, 1.0)]
    flipped = [(b, a, 1 - s) for a, b, s in games]
    assert bradley_terry(games) == pytest.approx(bradley_terry(flipped))
    assert bradley_terry(games) == pytest.approx(bradley_terry(games[::-1]))


def test_models_that_nothing_links_are_reported_as_separate_groups():
    """1 and 2 were compared, 3 and 4 were compared, and nothing joins the two pairs. The fit
    still converges, because the prior gives it one maximum, but the groups say that 1 against 3
    is not a comparison anyone made, and no gap is reported for it."""
    games = [(1, 2, 1.0)] * 5 + [(3, 4, 0.0)] * 2 + [(3, 4, 1.0)]
    assert groups(games) == [[1, 2], [3, 4]]
    assert fit(games).converged
    assert set(bootstrap(games, rounds=50).gaps) == {"1-2", "3-4"}
    assert groups(games + [(2, 3, 0.5)]) == [[1, 2, 3, 4]]
    # Each group is fitted as if the other were not there.
    together, alone = fit(games).strength, fit(games[:5]).strength
    assert together[1] == pytest.approx(alone[1]) and together[2] == pytest.approx(alone[2])


# ---------- the intervals ----------


def test_quantiles_interpolate():
    assert quantile([1.0, 2.0, 3.0, 4.0, 5.0], 0.5) == 3.0
    assert quantile([1.0, 2.0, 3.0, 4.0, 5.0], 0.025) == pytest.approx(1.1)
    assert quantile([10.0, 20.0], 0.975) == pytest.approx(19.75)
    assert quantile([7.0], 0.975) == 7.0


def test_bootstrap_interval_by_hand():
    """Two models, 40 ratings, 28 for the first, no prior, every rating its own cluster. A
    resample then holds W wins, W binomial(40, 0.7), and the gap is 400 * log10(W / (40 - W)).
    The binomial's 2.5th and 97.5th percentiles are 22 and 33 wins (P(W <= 21) = 0.0148,
    P(W <= 22) = 0.0320; P(W <= 32) = 0.9447, P(W <= 33) = 0.9762), so the interval has to
    run from 400 * log10(22 / 18) to 400 * log10(33 / 7)."""
    games = [(1, 2, 1.0)] * 28 + [(1, 2, 0.0)] * 12
    lo, hi = bootstrap(games, rounds=4000, prior=0).gaps["1-2"]
    assert lo == pytest.approx(400 * math.log10(22 / 18), abs=1e-6)
    assert hi == pytest.approx(400 * math.log10(33 / 7), abs=1e-6)


def test_bootstrap_interval_contains_estimate():
    games = [(1, 2, 1.0)] * 12 + [(1, 2, 0.0)] * 4
    est = bradley_terry(games)
    boot = bootstrap(games)
    assert boot.ci[1][0] <= est[1] <= boot.ci[1][1]
    assert boot.gaps["1-2"][0] <= est[1] - est[2] <= boot.gaps["1-2"][1]
    assert boot.rounds == 1000 and boot.clusters == 16


def test_bootstrap_is_seeded():
    games = random_games(random.Random(9), 4, 60)
    assert bootstrap(games, rounds=100) == bootstrap(games, rounds=100)
    assert bootstrap(games, rounds=100, seed=8) != bootstrap(games, rounds=100)


def test_bootstrap_resamples_whole_tasks():
    """Six verdicts that all come from two tasks are two observations, not six: with the task
    named, every resample is some mix of the two tasks, and a third of the time it is one task
    alone. With one task there is nothing to resample, so there is no interval."""
    games = [(1, 2, 1.0)] * 3 + [(1, 2, 0.0)] * 3
    tasks = ["a"] * 3 + ["b"] * 3
    by_task = bootstrap(games, tasks, rounds=400)
    by_rating = bootstrap(games, rounds=400)
    assert by_task.clusters == 2 and by_rating.clusters == 6
    width = lambda b: b.gaps["1-2"][1] - b.gaps["1-2"][0]  # noqa: E731
    assert width(by_task) > width(by_rating)
    assert bootstrap(games, ["a"] * 6).ci == {}


def test_a_model_missing_from_a_resample_is_still_counted():
    """Model 3 appears in one task only, so about a third of the resamples do not contain it.
    It keeps its place in every one of them, at the strength the prior gives."""
    games = [(1, 2, 1.0), (1, 2, 0.0), (1, 3, 1.0)]
    boot = bootstrap(games, ["a", "b", "c"], rounds=200)
    assert set(boot.ci) == {1, 2, 3} and set(boot.gaps) == {"1-2", "1-3", "2-3"}


def test_the_gap_can_be_clear_when_the_two_ranges_overlap():
    """Why the page tests the gap and not the overlap of two ranges. Model 1 beats model 2 on
    every task, but how both do against model 3 swings from task to task, so their ratings move
    together: each range is wide and they overlap, yet the gap between them never nears zero."""
    games, tasks = [], []
    for t in range(16):
        strong = 1.0 if t % 2 else 0.0  # on odd tasks both beat model 3, on even tasks both lose
        games += [(1, 2, 1.0), (1, 2, 1.0), (1, 2, 0.0), (1, 3, strong), (2, 3, strong)]
        tasks += [f"t{t}"] * 5
    boot = bootstrap(games, tasks)
    assert boot.ci[1][0] < boot.ci[2][1], "the two ranges overlap"
    assert boot.gaps["1-2"][0] > 0, "and the gap is still clear of zero"


@pytest.fixture(scope="session")
def demo_template():
    db = Database(":memory:")
    asyncio.run(load_demo(db, Sandbox()))
    return db


@pytest.fixture
def demo_db(demo_template):
    """The demo workspace, loaded once; every test gets its own copy to change."""
    db = Database(":memory:")
    demo_template.conn.backup(db.conn)
    return db


def test_pairs_are_blind_and_balanced(demo_db):
    for suite_id in ("core-battery", "support-triage"):
        run_id = demo_db.scalar("SELECT MAX(id) FROM runs WHERE suite_id=?", (suite_id,))
        pair = next_pair(demo_db, "sam", run_id=run_id, rng=random.Random(1))
        assert pair is not None and pair["suite_id"] == suite_id
        text = repr(pair)
        for label in ("Nimbus", "Atlas", "Orion", "Vega", "Lyra"):
            assert label not in text, "a pair never names a model"
        assert set(pair["a"]) == {"result_id", "output"}
        assert pair["a"]["output"] != pair["b"]["output"]


def test_rating_flow_and_progress(demo_db):
    run_id = demo_db.scalar("SELECT MAX(id) FROM runs WHERE suite_id='core-battery'")
    before = progress(demo_db, "sam", run_id=run_id)
    pair = next_pair(demo_db, "sam", run_id=run_id)
    save_rating(demo_db, {
        "result_a": pair["a"]["result_id"], "result_b": pair["b"]["result_id"], "preference": -2,
        "scores": {"a": {"correctness": 5}, "b": {"correctness": 2}},
        "flags": {"b": ["factual_error", "not-a-flag"]},
        "justification": "A gets the right answer and shows the check; B does not.", "rater": "sam",
    })
    after = progress(demo_db, "sam", run_id=run_id)
    assert after["rated"] == before["rated"] + 1 and after["remaining"] == before["remaining"] - 1
    again = next_pair(demo_db, "sam", run_id=run_id, rng=random.Random(2))
    assert {again["a"]["result_id"], again["b"]["result_id"]} != {pair["a"]["result_id"], pair["b"]["result_id"]}
    row = demo_db.one("SELECT flags FROM ratings ORDER BY id DESC LIMIT 1")
    assert row["flags"] == '{"a":[],"b":["factual_error"]}'


def test_skipped_pairs_come_back_last(demo_db):
    run_id = demo_db.scalar("SELECT MAX(id) FROM runs WHERE suite_id='core-battery'")
    first = next_pair(demo_db, "sam", run_id=run_id, rng=random.Random(3))
    second = next_pair(demo_db, "sam", run_id=run_id, skip=[first["key"]], rng=random.Random(3))
    assert second["key"] != first["key"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"preference": 5}, "between -3"),
        ({"justification": "short"}, "at least 30"),
        ({"scores": {"a": {"nonsense": 3}}}, "unknown rubric"),
        ({"scores": {"a": {"correctness": 9}}}, "1 to 5"),
        ({"confidence": "certain"}, "confidence"),
    ],
)
def test_rating_validation(demo_db, change, message):
    run_id = demo_db.scalar("SELECT MAX(id) FROM runs WHERE suite_id='core-battery'")
    pair = next_pair(demo_db, "sam", run_id=run_id)
    payload = {"result_a": pair["a"]["result_id"], "result_b": pair["b"]["result_id"], "preference": 1,
               "justification": "B is shorter and still gets every part of it right."}
    payload.update(change)
    with pytest.raises(RatingError, match=message):
        save_rating(demo_db, payload)


def test_rating_needs_two_models_on_one_task(demo_db):
    rows = demo_db.all("SELECT id, task_id, model_id FROM results WHERE run_id=1 ORDER BY id LIMIT 30")
    same_model = [r for r in rows if r["model_id"] == rows[0]["model_id"]]
    with pytest.raises(RatingError):
        save_rating(demo_db, {"result_a": same_model[0]["id"], "result_b": same_model[1]["id"], "preference": 0,
                              "justification": "x" * 40})


def test_the_demo_board_is_fitted_and_linked(demo_db):
    for suite_id, tasks in (("core-battery", 20), ("support-triage", 24)):
        board = human_board(demo_db, suite_id)
        models = sorted(board["models"])
        assert board["converged"] and board["groups"] == [models] and board["tasks"] == tasks
        assert set(board["gaps"]) == {f"{a}-{b}" for a in models for b in models if a < b}
        for m in board["models"].values():
            assert m["ci"][0] <= m["rating"] <= m["ci"][1]


def test_no_interval_until_enough_tasks_are_judged(demo_db):
    """A bootstrap over a handful of tasks reports ranges that are too narrow, so below the
    minimum the board shows ratings without ranges and no gap is called clear."""
    keep = [r["task_id"] for r in demo_db.all("SELECT DISTINCT task_id FROM ratings WHERE suite_id='support-triage' ORDER BY task_id")]
    few = keep[: MIN_TASKS - 1]
    demo_db.execute(
        f"DELETE FROM ratings WHERE suite_id='support-triage' AND task_id NOT IN ({','.join('?' * len(few))})", tuple(few)
    )
    board = human_board(demo_db, "support-triage")
    assert board["tasks"] == MIN_TASKS - 1 and board["min_tasks"] == MIN_TASKS
    assert board["gaps"] == {} and all(m["ci"] is None for m in board["models"].values())
    assert all(m["rating"] for m in board["models"].values())


# ---------- pairs and ratings on the hand-made workspace of tests/workspace.py ----------
#
# Two models, three tasks. The capital pair has one rating (by sam) and the sum pair two (by sam
# and kim); the essay has one answer only, so it is not a pair.


@pytest.fixture
def ws():
    from tests.workspace import tiny_workspace

    return tiny_workspace()


def three_way(db, ids):
    """A second run with a third model, so pairs of models can be more and less rated."""
    from evalbench.runner import create_run
    from evalbench.store import create_model
    from tests.workspace import answer

    gamma = create_model(db, {"provider": "openai", "model": "gamma-1", "label": "Gamma"})["id"]
    run = create_run(db, "mini", [ids["alpha"], ids["beta"], gamma], label="second")
    out = {}
    for task in ("sum", "capital"):
        for name, model in (("a", ids["alpha"]), ("b", ids["beta"]), ("g", gamma)):
            out[task, name] = answer(db, run, task, model, f"{name} on {task}")
    return run, gamma, out


def rate(db, a, b, rater, **more):
    from tests.workspace import WHY

    return save_rating(db, {"result_a": a, "result_b": b, "preference": 1, "justification": WHY, "rater": rater, **more})


def test_a_pair_is_the_task_and_two_answers(ws):
    db, ids = ws
    from evalbench.suites import DEFAULT_RUBRIC

    seen = set()
    for seed in range(40):
        pair = next_pair(db, "new", run_id=ids["first"], rng=random.Random(seed))
        a, b = pair.pop("a"), pair.pop("b")
        assert pair == {
            "suite_id": "mini",
            "run_id": ids["first"],
            "task": {"id": "capital", "title": "capital", "category": "facts", "prompt": "Name the capital of France.",
                     "system": "One word.", "reference": None, "notes": None},
            "rubric": [d.model_dump() for d in DEFAULT_RUBRIC],
            "key": "3-4",
            "progress": {"total": 2, "rated": 0, "remaining": 2},
        }, "always the capital pair: it has one rating and the sum pair has two"
        assert {a["result_id"], b["result_id"]} == {3, 4}
        assert {a["result_id"]: a["output"], b["result_id"]: b["output"]} == {3: "Paris", 4: "=Paris, the city of light"}
        seen.add(a["result_id"])
    assert seen == {3, 4}, "each answer is shown on either side"
    first_on_a = sum(next_pair(db, "new", run_id=ids["first"], rng=random.Random(s))["a"]["result_id"] == 3 for s in range(400))
    assert 150 < first_on_a < 250, "and about as often on one as on the other"


def test_a_pair_names_its_task_by_title_when_it_has_one(ws):
    db, ids = ws
    # kim has rated the sum pair, so the capital pair is all that is left for her.
    assert next_pair(db, "kim", run_id=ids["first"])["task"]["id"] == "capital"
    rate(db, 3, 4, "kim")
    assert next_pair(db, "kim", run_id=ids["first"]) is None
    # For someone new both are open again, and now each pair has two ratings... until one more.
    rate(db, 3, 4, "lee")
    pair = next_pair(db, "new", run_id=ids["first"])
    assert pair["task"] == {"id": "sum", "title": "A sum", "category": "maths", "prompt": "What is 2 + 2?", "system": "Be brief.",
                            "reference": None, "notes": None}
    assert pair["key"] == "1-2" and pair["progress"] == {"total": 2, "rated": 0, "remaining": 2}


def test_a_raters_queue_is_their_own_and_ends(ws):
    db, ids = ws
    assert next_pair(db, "sam", run_id=ids["first"]) is None, "sam has rated both pairs"
    assert next_pair(db, "sam", suite_id="mini") is None
    assert progress(db, "sam", run_id=ids["first"]) == {"total": 2, "rated": 2, "remaining": 0}
    assert progress(db, "kim", run_id=ids["first"]) == {"total": 2, "rated": 1, "remaining": 1}
    assert progress(db, "new", suite_id="mini") == {"total": 2, "rated": 0, "remaining": 2}
    assert progress(db, "new", run_id=99) == {"total": 0, "rated": 0, "remaining": 0}
    assert progress(db, "new", suite_id="nope") == {"total": 0, "rated": 0, "remaining": 0}
    left = next_pair(db, "kim", suite_id="mini")
    assert left["key"] == "3-4" and left["run_id"] is None and left["suite_id"] == "mini"
    assert left["progress"] == {"total": 2, "rated": 1, "remaining": 1}
    assert next_pair(db, "new", run_id=99) is None and next_pair(db, "new", suite_id="nope") is None


def test_a_skipped_pair_waits_until_nothing_else_is_left(ws):
    db, ids = ws
    for seed in range(10):
        rng = random.Random(seed)
        assert next_pair(db, "new", run_id=ids["first"], skip=["3-4"], rng=rng)["key"] == "1-2"
        assert next_pair(db, "new", run_id=ids["first"], skip=["1-2"], rng=rng)["key"] == "3-4"
        assert next_pair(db, "new", run_id=ids["first"], skip=["1-2", "3-4"], rng=rng)["key"] == "3-4", "all skipped: the least rated"
        assert next_pair(db, "new", run_id=ids["first"], skip=["4-3"], rng=rng)["key"] == "3-4", "a key has the lower number first"


def test_what_can_be_paired(ws):
    db, ids = ws
    from evalbench.ratings import _candidate_pairs, pair_key, scope_results

    assert pair_key(7, 3) == "3-7" == pair_key(3, 7)
    keys = lambda **scope: sorted(pair_key(x["id"], y["id"]) for x, y in _candidate_pairs(scope_results(db, **scope)))  # noqa: E731
    assert keys(run_id=ids["first"]) == ["1-2", "3-4"] == keys(suite_id="mini")
    assert [(x["id"], y["id"]) for x, y in _candidate_pairs(scope_results(db, run_id=ids["first"]))] == [(3, 4), (1, 2)], "by task, lower model first"
    db.execute("UPDATE results SET output='  4 \n' WHERE id=2")
    assert keys(run_id=ids["first"]) == ["3-4"], "the same answer twice is nothing to judge"
    db.execute("UPDATE results SET output='It is 5', task_hash='edited' WHERE id=2")
    assert keys(run_id=ids["first"]) == ["3-4"], "answers to two versions of a task are not compared"
    db.execute("UPDATE results SET status='error' WHERE id=3")
    assert keys(run_id=ids["first"]) == [] == keys(suite_id="mini")
    db.execute("UPDATE results SET status='done', output='' WHERE id=3")
    assert keys(run_id=ids["first"]) == [], "an empty answer is not an answer"
    db.execute("UPDATE results SET output=NULL WHERE id=3")
    assert keys(suite_id="mini") == []


def test_a_suites_queue_uses_each_models_latest_answer(ws):
    db, ids = ws
    from evalbench.runner import create_run
    from tests.workspace import answer

    second = create_run(db, "mini", [ids["alpha"], ids["beta"]], label="second")
    new_sum = answer(db, second, "sum", ids["alpha"], "Four")
    waiting = db.scalar("SELECT id FROM results WHERE run_id=? AND task_id='sum' AND model_id=?", (second, ids["beta"]))
    # Alpha's new sum against Beta's old one; the capital pair is still the first run's.
    assert progress(db, "new", suite_id="mini") == {"total": 2, "rated": 0, "remaining": 2}
    seen = {next_pair(db, "new", suite_id="mini", rng=random.Random(s))["key"] for s in range(20)}
    assert seen == {f"2-{new_sum}"}, "the new pair has no rating yet, so it comes first"
    assert progress(db, "new", run_id=second) == {"total": 0, "rated": 0, "remaining": 0}, "one answer is not a pair"
    assert waiting not in {new_sum, 2}
    # Another suite's answers never enter this suite's queue.
    from evalbench.store import save_suite
    from tests.workspace import SUITE

    save_suite(db, SUITE.replace("id: mini", "id: twin"))
    twin = create_run(db, "twin", [ids["alpha"], ids["beta"]])
    answer(db, twin, "sum", ids["alpha"], "twin a")
    answer(db, twin, "sum", ids["beta"], "twin b")
    assert progress(db, "new", suite_id="mini")["total"] == 2 and progress(db, "new", suite_id="twin")["total"] == 1


def test_the_next_pair_is_the_least_rated_then_the_least_rated_pair_of_models(ws):
    db, ids = ws
    run, gamma, r = three_way(db, ids)
    models = lambda pair: tuple(sorted(db.scalar("SELECT model_id FROM results WHERE id=?", (pair[s]["result_id"],)) for s in "ab"))  # noqa: E731
    draw = lambda rater: [next_pair(db, rater, run_id=run, rng=random.Random(s)) for s in range(30)]  # noqa: E731
    # No pair of this run has a rating. Alpha against Beta has three from the first run, so it waits.
    assert {models(p) for p in draw("new")} == {(ids["alpha"], gamma), (ids["beta"], gamma)}
    assert {p["task"]["id"] for p in draw("new")} == {"sum", "capital"}
    rate(db, r["sum", "a"], r["sum", "g"], "sam")
    assert {models(p) for p in draw("new")} == {(ids["beta"], gamma)}, "Beta against Gamma has none at all"
    rate(db, r["sum", "b"], r["sum", "g"], "sam")
    rate(db, r["capital", "g"], r["capital", "b"], "sam")
    # Open and unrated: both Alpha-Beta pairs (three ratings between those models) and Alpha-Gamma on the capital (one).
    assert {p["key"] for p in draw("new")} == {pair_key_of(r["capital", "a"], r["capital", "g"])}
    assert next_pair(db, "new", run_id=run)["progress"] == {"total": 6, "rated": 0, "remaining": 6}
    assert next_pair(db, "sam", run_id=run)["progress"] == {"total": 6, "rated": 3, "remaining": 3}


def pair_key_of(a, b):
    return f"{min(a, b)}-{max(a, b)}"


def test_a_pair_whose_task_has_left_the_suite_is_not_offered(ws):
    db, ids = ws
    db.execute("UPDATE runs SET suite_yaml=?", ("id: mini\ntitle: Mini job\ntasks:\n  - id: other\n    prompt: Something else.\n",))
    from evalbench.ratings import _suite_from_text

    _suite_from_text.cache_clear()
    assert next_pair(db, "new", run_id=ids["first"]) is None


def test_a_rating_is_stored_as_it_was_given(ws):
    db, ids = ws
    from evalbench.ratings import rating_rows
    from tests.workspace import WHY

    rows = rating_rows(db)
    assert [r["id"] for r in rows] == [3, 2, 1], "newest first"
    assert rows[2] == {
        "id": 1, "suite_id": "mini", "run_id": ids["first"], "task_id": "capital", "result_a": 3, "result_b": 4,
        "model_a": ids["alpha"], "model_b": ids["beta"], "preference": -2,
        "scores": {"a": {"correctness": 5, "clarity": 4}, "b": {"correctness": 3}},
        "flags": {"a": [], "b": ["formatting", "verbose"]}, "justification": WHY, "confidence": "high", "rater": "sam",
        "seconds": 42, "created_at": "2026-01-03T00:00:00Z", "preference_label": "A is better",
    }
    assert (rows[0]["run_id"], rows[0]["confidence"], rows[0]["seconds"], rows[0]["preference_label"]) == (None, None, None, "About the same")
    assert (rows[1]["result_a"], rows[1]["model_a"], rows[1]["preference_label"]) == (2, ids["beta"], "B is much better")
    assert [r["id"] for r in rating_rows(db, limit=2)] == [3, 2] and [r["id"] for r in rating_rows(db, limit=1)] == [3]
    assert [r["id"] for r in rating_rows(db, "mini")] == [3, 2, 1] and rating_rows(db, "other") == []
    assert [r["id"] for r in rating_rows(db, "mini", limit=1)] == [3]


def test_what_a_judge_can_choose_from():
    from evalbench.ratings import rating_options

    assert rating_options() == {
        "flags": [
            {"id": "factual_error", "label": "Factual or logic error"},
            {"id": "ignores_constraint", "label": "Ignores a constraint"},
            {"id": "incomplete", "label": "Incomplete"},
            {"id": "refusal", "label": "Refuses or hedges"},
            {"id": "verbose", "label": "Padded or verbose"},
            {"id": "formatting", "label": "Formatting problem"},
        ],
        "scale": [
            {"value": 1, "label": "Unusable"}, {"value": 2, "label": "Major problems"}, {"value": 3, "label": "Acceptable"},
            {"value": 4, "label": "Good"}, {"value": 5, "label": "Excellent"},
        ],
        "preference": [
            {"value": -3, "label": "A is much better"}, {"value": -2, "label": "A is better"},
            {"value": -1, "label": "A is slightly better"}, {"value": 0, "label": "About the same"},
            {"value": 1, "label": "B is slightly better"}, {"value": 2, "label": "B is better"},
            {"value": 3, "label": "B is much better"},
        ],
        "confidence": ["low", "medium", "high"],
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"result_a": None}, "result_a, result_b and preference are required"),
        ({"result_b": "x"}, "result_a, result_b and preference are required"),
        ({"preference": None}, "result_a, result_b and preference are required"),
        ({"preference": "strongly"}, "result_a, result_b and preference are required"),
        ({"preference": 4}, "preference must be between -3 (A much better) and 3 (B much better)"),
        ({"preference": -4}, "preference must be between -3 (A much better) and 3 (B much better)"),
        ({"justification": None}, "write at least 30 characters explaining the choice"),
        ({"justification": " " * 40}, "write at least 30 characters explaining the choice"),
        ({"justification": "x" * 29}, "write at least 30 characters explaining the choice"),
        ({"result_b": 999}, "both answers must exist"),
        ({"result_b": 1}, "both answers must exist"),
        ({"result_b": 4}, "both answers must be to the same version of the same task"),
        ({"result_b": 3}, "both answers must be to the same version of the same task"),
        ({"scores": ["a"]}, "scores and flags are objects keyed by side, a and b"),
        ({"flags": "verbose"}, "scores and flags are objects keyed by side, a and b"),
        ({"scores": {"b": [5]}}, "scores for each side map rubric dimensions to 1-5"),
        ({"scores": {"a": {"tone": 3}}}, "unknown rubric dimension 'tone'"),
        ({"scores": {"b": {"correctness": "high"}}}, "rubric scores run from 1 to 5"),
        ({"scores": {"b": {"correctness": None}}}, "rubric scores run from 1 to 5"),
        ({"scores": {"a": {"correctness": 0}}}, "rubric scores run from 1 to 5"),
        ({"scores": {"b": {"correctness": 6}}}, "rubric scores run from 1 to 5"),
        ({"flags": {"b": "verbose"}}, "flags for each side are a list"),
        ({"flags": {"a": {"verbose": True}}}, "flags for each side are a list"),
        ({"confidence": "certain"}, "confidence is low, medium or high"),
        ({"seconds": "a while"}, "seconds and run_id are numbers"),
        ({"run_id": "the first"}, "seconds and run_id are numbers"),
        ({"seconds": [1]}, "seconds and run_id are numbers"),
    ],
)
def test_a_rating_that_cannot_be_stored_says_why(ws, change, message):
    db, _ = ws
    from tests.workspace import WHY

    payload = {"result_a": 1, "result_b": 2, "preference": 1, "justification": WHY, "rater": "new", **change}
    with pytest.raises(RatingError) as refused:
        save_rating(db, payload)
    assert str(refused.value) == message
    assert db.scalar("SELECT COUNT(*) FROM ratings") == 3, "nothing was stored"


def test_a_rating_needs_two_finished_answers_from_two_models_to_one_task(ws):
    db, ids = ws
    from evalbench.runner import create_run
    from tests.workspace import answer

    second = create_run(db, "mini", [ids["alpha"], ids["beta"]])
    again = answer(db, second, "sum", ids["alpha"], "Four")
    with pytest.raises(RatingError, match="^compare answers from two different models$"):
        rate(db, 1, again, "new")
    db.execute("UPDATE results SET task_hash='edited' WHERE id=?", (again,))
    with pytest.raises(RatingError, match="^both answers must be to the same version of the same task$"):
        rate(db, again, 2, "new")
    waiting = db.scalar("SELECT id FROM results WHERE run_id=? AND task_id='sum' AND model_id=?", (second, ids["beta"]))
    for state in ("pending", "running", "error"):
        db.execute("UPDATE results SET status=?, output='half an answer' WHERE id=?", (state, waiting))
        with pytest.raises(RatingError, match="^both answers must be finished$"):
            rate(db, 1, waiting, "new")
    for empty in ("", "   ", None):
        db.execute("UPDATE results SET status='done', output=? WHERE id=?", (empty, waiting))
        with pytest.raises(RatingError, match="^both answers must be finished$"):
            rate(db, 1, waiting, "new")
        with pytest.raises(RatingError, match="^both answers must be finished$"):
            rate(db, waiting, 1, "new")
    # The same task id in another suite is another task.
    from evalbench.store import save_suite
    from tests.workspace import SUITE

    save_suite(db, SUITE.replace("id: mini", "id: twin"))
    twin = create_run(db, "twin", [ids["beta"]])
    other = answer(db, twin, "sum", ids["beta"], "Twin answer")
    assert db.scalar("SELECT task_hash FROM results WHERE id=?", (other,)) == db.scalar("SELECT task_hash FROM results WHERE id=1")
    with pytest.raises(RatingError, match="^both answers must be to the same version of the same task$"):
        rate(db, 1, other, "new")


def test_one_rating_per_judge_and_pair_whichever_side_each_answer_was_on(ws):
    db, _ = ws
    for a, b in ((1, 2), (2, 1)):
        with pytest.raises(RatingError, match="^you have already rated this pair$"):
            rate(db, a, b, "sam")
    assert rate(db, 2, 1, "new") == 4 and rate(db, 3, 4, "kim") == 5, "another judge, or another pair, is fine"
    with pytest.raises(RatingError, match="^you have already rated this pair$"):
        rate(db, 1, 2, "new")


def test_a_rating_is_tidied_before_it_is_stored(ws):
    db, ids = ws
    from evalbench.ratings import rating_rows

    rating = rate(
        db, "3", "4", "  " + "r" * 50, preference="-3", justification="  " + "j" * 30 + "  ", confidence="",
        scores={"a": {"correctness": "5", "safety": 1}, "b": None, "c": {"correctness": 2}},
        flags={"a": ["verbose", "verbose", "made-up", "refusal"], "b": None}, seconds="90000", run_id=str(ids["first"]),
    )
    row = rating_rows(db, limit=1)[0]
    assert rating == row["id"] == 4
    assert (row["result_a"], row["result_b"], row["model_a"], row["model_b"]) == (3, 4, ids["alpha"], ids["beta"])
    assert (row["suite_id"], row["task_id"], row["run_id"], row["preference"]) == ("mini", "capital", ids["first"], -3)
    assert row["scores"] == {"a": {"correctness": 5, "safety": 1}, "b": {}}
    assert row["flags"] == {"a": ["refusal", "verbose"], "b": []}
    assert (row["justification"], row["confidence"], row["rater"], row["seconds"]) == ("j" * 30, None, "r" * 40, 86400)
    assert len(row["created_at"]) == 20 and row["created_at"].endswith("Z")
    assert db.scalar("SELECT scores FROM ratings WHERE id=4") == '{"a":{"correctness":5,"safety":1},"b":{}}'
    for n, (given, stored) in enumerate(((-5, 0), (0, 0), (1, 1), (86400, 86400), (86401, 86400), ("", None), (None, None))):
        rate(db, 3, 4, f"judge {n}", seconds=given, run_id="", confidence=("low", "medium", "high", None)[n % 4])
        row = rating_rows(db, limit=1)[0]
        assert (row["seconds"], row["run_id"], row["confidence"]) == (stored, None, ("low", "medium", "high", None)[n % 4])
    for preference in (-3, 3):
        rate(db, 1, 2, f"edge {preference}", preference=preference)
    assert rate(db, 1, 2, "", justification="x" * 30) and rating_rows(db, limit=1)[0]["rater"] == ""
    # The length a justification needs is the install's setting.
    assert save_rating(db, {"result_a": 1, "result_b": 2, "preference": 0, "justification": "short", "rater": "terse"}, min_justification=5)
    with pytest.raises(RatingError, match="^write at least 6 characters explaining the choice$"):
        save_rating(db, {"result_a": 3, "result_b": 4, "preference": 0, "justification": "short", "rater": "terse"}, min_justification=6)


def test_a_task_with_its_own_rubric_is_scored_on_it(ws):
    db, ids = ws
    from evalbench.ratings import _suite_from_text
    from tests.workspace import SUITE

    own = SUITE.replace("    category: facts\n", "    category: facts\n    rubric: [{id: brevity, label: Brevity}]\n")
    db.execute("UPDATE runs SET suite_yaml=?", (own,))
    _suite_from_text.cache_clear()
    assert rate(db, 3, 4, "new", scores={"a": {"brevity": 5}})
    with pytest.raises(RatingError, match="^unknown rubric dimension 'correctness'$"):
        rate(db, 3, 4, "newer", scores={"a": {"correctness": 5}})
    assert [d["id"] for d in next_pair(db, "newest", run_id=ids["first"], skip=["1-2"])["rubric"]] == ["brevity"]


def test_every_rating_is_a_game_between_two_models(ws):
    db, ids = ws
    from evalbench.ratings import matches

    a, b = ids["alpha"], ids["beta"]
    # preference -2 is a win for side A, +3 a win for side B, 0 a tie
    assert matches(db, "mini") == ([(a, b, 1.0), (b, a, 0.0), (a, b, 0.5)], ["capital", "sum", "sum"])
    assert matches(db, "other") == ([], [])
    rate(db, 4, 3, "new", preference=-1)
    rate(db, 4, 3, "newer", preference=1)
    assert matches(db, "mini")[0][3:] == [(b, a, 1.0), (b, a, 0.0)]


def test_the_board_counts_wins_ties_and_head_to_head_from_the_lower_models_side(ws):
    db, ids = ws
    a, b = ids["alpha"], ids["beta"]
    board = human_board(db, "mini")
    assert board == {
        "models": {a: {"rating": 1110.9, "ci": None, "win_rate": 0.8333, "games": 3, "ties": 1},
                   b: {"rating": 889.1, "ci": None, "win_rate": 0.1667, "games": 3, "ties": 1}},
        # Alpha won on side A, won on side B and tied: 2.5 of 3 for the lower-numbered model
        "h2h": {f"{a}-{b}": {"wins": 2.5, "games": 3}},
        "count": 3, "gaps": {}, "groups": [[a, b]], "tasks": 2, "min_tasks": MIN_TASKS, "converged": True,
    }
    # Two models, Alpha three wins to Beta's one with the virtual draws: s^3 - 2s - 3 = 0 gives s = 1.8933,
    # and the gap is 800 * log10(s).
    assert board["models"][a]["rating"] - board["models"][b]["rating"] == pytest.approx(800 * math.log10(1.893289196), abs=0.1)
    assert human_board(db, "other") == {
        "models": {}, "h2h": {}, "count": 0, "gaps": {}, "groups": [], "tasks": 0, "min_tasks": MIN_TASKS, "converged": True,
    }


def test_bradley_terry_is_the_fit_with_one_virtual_draw_and_takes_the_players():
    games = [(1, 2, 1.0), (1, 2, 1.0), (2, 1, 1.0)]
    assert bradley_terry(games) == fit(games, prior=1.0).ratings()
    assert bradley_terry(games)[1] - bradley_terry(games)[2] != pytest.approx(
        bradley_terry(games, prior=2.0)[1] - bradley_terry(games, prior=2.0)[2], abs=1e-3
    ), "a heavier prior pulls the two together"
    # A model nobody has judged yet is listed at the reference, between the winner and the loser.
    with_idle = bradley_terry(games, players=[1, 2, 3])
    assert sorted(with_idle, key=with_idle.get) == [2, 3, 1]
    assert set(bradley_terry(games)) == {1, 2}


def test_the_linear_solver_by_hand():
    from evalbench.ratings import _solve

    # 4x + 2y = 0, 2x + 5y + 3z = 1, 3y + 6z = 12 has the one solution x = 1, y = -2, z = 3.
    a = [[4.0, 2.0, 0.0], [2.0, 5.0, 3.0], [0.0, 3.0, 6.0]]
    b = [0.0, 1.0, 12.0]
    assert _solve(a, b) == pytest.approx([1.0, -2.0, 3.0], abs=1e-12)
    assert a == [[4.0, 2.0, 0.0], [2.0, 5.0, 3.0], [0.0, 3.0, 6.0]] and b == [0.0, 1.0, 12.0], "the inputs are left alone"
    assert _solve([[2.0]], [3.0]) == [1.5]
    assert _solve([], []) == []
    # Not positive definite: no answer, instead of a division by nothing.
    assert _solve([[0.0, 1.0], [1.0, 0.0]], [1.0, 1.0]) is None
    assert _solve([[1.0, 2.0], [2.0, 1.0]], [1.0, 1.0]) is None
    assert _solve([[1.0, 1.0], [1.0, 1.0]], [1.0, 1.0]) is None


def test_the_logistic_helpers_do_not_overflow():
    from evalbench.ratings import _expit, _log1pexp

    assert (_expit(0), _expit(800), _expit(-800)) == (0.5, 1.0, 0.0)
    assert _expit(2) == pytest.approx(1 / (1 + math.exp(-2)), rel=1e-15)
    assert _expit(-2) == pytest.approx(1 - _expit(2), rel=1e-15)
    assert (_log1pexp(800), _log1pexp(-800)) == (800.0, 0.0)
    assert _log1pexp(0) == pytest.approx(math.log(2), rel=1e-15)
    assert _log1pexp(3) == pytest.approx(math.log(1 + math.exp(3)), rel=1e-15)
    assert _log1pexp(-3) == pytest.approx(math.log(1 + math.exp(-3)), rel=1e-15)


def test_the_fit_of_nothing_and_of_a_draw():
    from evalbench.ratings import Fit

    assert fit([]) == Fit({}, 0, True)
    assert fit([]).ratings() == {}
    # One drawn pair is at its maximum where the fit starts: one step, and nothing moves.
    assert fit([(1, 2, 0.5)]) == Fit({1: 1.0, 2: 1.0}, 1, True)
    # With no prior the first model is the scale, so a single model has nothing left to fit.
    assert fit([], players=[5], prior=0) == Fit({5: 1.0}, 0, True)


def test_a_first_guess_saves_steps_and_does_not_move_the_answer():
    games = [(1, 2, 1.0)] * 5 + [(2, 1, 1.0)] * 2 + [(2, 3, 1.0), (3, 1, 0.5)]
    cold = fit(games)
    warm = fit(games, start=cold.strength)
    assert cold.converged and cold.steps > 2
    assert warm.converged and warm.steps == 1, "it starts at the maximum, so the first step is already too small to count"
    assert warm.strength == pytest.approx(cold.strength, rel=1e-9)
    # A guess may leave a model out: that one starts level with the reference.
    partial = fit(games, start={1: cold.strength[1]})
    assert partial.converged and partial.strength == pytest.approx(cold.strength, rel=1e-8)


def test_without_a_prior_the_first_model_is_pinned_at_one_whatever_the_guess():
    games = [(1, 2, 1.0)] * 3 + [(2, 1, 1.0)]
    plain = fit(games, prior=0)
    assert plain.strength == pytest.approx({1: 1.0, 2: 1 / 3}, rel=1e-9)
    guessed = fit(games, prior=0, start={1: 4.0, 2: 2.0})
    assert guessed.strength[1] == 1.0
    assert guessed.strength == pytest.approx(plain.strength, rel=1e-9)


def test_too_few_clusters_give_no_interval_and_say_how_many_there_were():
    from evalbench.ratings import Resampled

    assert bootstrap([]) == Resampled({}, {}, 0, 0)
    assert bootstrap([(1, 2, 1.0)]) == Resampled({}, {}, 0, 1)
    assert bootstrap([(1, 2, 1.0), (1, 2, 0.0)], ["t1", "t1"]) == Resampled({}, {}, 0, 1), "two ratings of one task are one cluster"
    assert bootstrap([(1, 2, 1.0), (1, 2, 0.0)], rounds=5).rounds == 5
    with pytest.raises(ValueError):
        bootstrap([(1, 2, 1.0), (1, 2, 0.0)], ["t1"])  # every game needs its task


def test_the_bootstrap_uses_one_virtual_draw_unless_told_otherwise():
    games = [(1, 2, 1.0)] * 4 + [(2, 1, 1.0)] * 2
    default = bootstrap(games, rounds=40)
    assert default == bootstrap(games, rounds=40, prior=1.0)
    heavy = bootstrap(games, rounds=40, prior=2.0)
    assert heavy.ci[1][1] < default.ci[1][1], "a heavier prior pulls the ranges in"


def test_one_newton_step_by_hand_and_the_step_limit():
    from evalbench.ratings import MAX_STEPS, Fit

    # One game, one virtual draw each. At the start the gradient is (1/2, -1/2) and the curvature
    # [[1/2, -1/4], [-1/4, 1/2]], so the first step moves the two log-strengths by 2/3 and -2/3.
    once = fit([(1, 2, 1.0)], max_steps=1)
    assert (once.steps, once.converged) == (1, False)
    assert once.strength == pytest.approx({1: math.exp(2 / 3), 2: math.exp(-2 / 3)}, rel=1e-12)
    twice = fit([(1, 2, 1.0)], max_steps=2)
    assert (twice.steps, twice.converged) == (2, False) and twice.strength[1] > once.strength[1], "a second step goes on"
    # No prior and no loss: there is no maximum, and the fit says so after its last step.
    unbeaten = fit([(1, 2, 1.0)] * 8, prior=0)
    assert unbeaten.converged is False and unbeaten.steps == MAX_STEPS == 100
    # No prior and no game: nothing holds that model's strength, and the fit stops at once.
    assert fit([(1, 2, 1.0), (2, 1, 1.0)], players=[1, 2, 3], prior=0) == Fit({1: 1.0, 2: 1.0, 3: 1.0}, 1, False)


def test_thousands_of_one_sided_judgements_converge_where_rounding_hides_the_last_steps():
    # The lower model's strength is 1/s by symmetry, and the likelihood equation for s is
    # n / (s^2 + 1) = s / (1 + s) - 1/2. With these n the last steps are rounding noise of a few
    # 1e-10, just above the tolerance, and never get smaller.
    for n in (7991, 9000, 20000):
        f = fit([(1, 2, 1.0)] * n)
        s = f.strength[1]
        assert f.converged and f.steps < 20, n
        assert f.strength[2] == pytest.approx(1 / s, rel=1e-8)
        assert n / (s * s + 1) == pytest.approx(s / (1 + s) - 0.5, rel=1e-8)
    # A step that stops shrinking while it is still large is no arrival: without the prior the
    # same record has no maximum, however long it is.
    assert not fit([(1, 2, 1.0)] * 7991, prior=0).converged


def test_a_step_that_overshoots_is_halved_until_it_climbs():
    games = [(1, 2, 1.0)] * 3 + [(2, 1, 1.0)]
    cold = fit(games)
    far = fit(games, start={1: 1e4, 2: 1e-4})
    assert far.converged and far.steps < 10
    assert far.strength == pytest.approx(cold.strength, rel=1e-9)


def test_models_that_met_only_the_pinned_one_are_fitted_in_five_steps():
    # Without a prior: 1 beat 2 three times out of four and lost to 3 three times out of four.
    star = fit([(1, 2, 1.0)] * 3 + [(2, 1, 1.0)] + [(1, 3, 1.0)] + [(3, 1, 1.0)] * 3, prior=0)
    assert star.strength == pytest.approx({1: 1.0, 2: 1 / 3, 3: 3.0}, rel=1e-9)
    assert (star.steps, star.converged) == (5, True)


def test_ties_and_wins_are_counted_whichever_side_the_lower_model_was_on(ws):
    db, ids = ws
    a, b = ids["alpha"], ids["beta"]
    rate(db, 4, 3, "new", preference=-1)  # Beta on side A, and preferred
    rate(db, 4, 3, "newer", preference=0)  # Beta on side A, a tie
    board = human_board(db, "mini")
    assert board["h2h"] == {f"{a}-{b}": {"wins": 3.0, "games": 5}}
    assert {m: (row["games"], row["ties"], row["win_rate"]) for m, row in board["models"].items()} == {a: (5, 2, 0.6), b: (5, 2, 0.4)}


def judged_dozen():
    """Twelve tasks, two models, and one judge: eight for the first model, three for the second, one tie."""
    from evalbench.runner import create_run
    from evalbench.store import create_model, save_suite
    from tests.workspace import WHY, answer

    db = Database(":memory:")
    save_suite(db, "id: dozen\ntitle: A dozen\ntasks:\n" + "".join(f"  - {{id: t{n:02d}, prompt: Question {n}}}\n" for n in range(12)))
    a = create_model(db, {"provider": "openai", "model": "first-1", "label": "First"})["id"]
    b = create_model(db, {"provider": "openai", "model": "second-1", "label": "Second"})["id"]
    run = create_run(db, "dozen", [a, b])
    for n in range(12):
        left, right = (answer(db, run, f"t{n:02d}", m, f"{name} answer {n}") for m, name in ((a, "first"), (b, "second")))
        save_rating(db, {"result_a": left, "result_b": right, "preference": 1 if n % 4 == 0 else 0 if n == 1 else -1, "justification": WHY, "rater": "sam"})
    return db, a, b


def test_ranges_and_gaps_are_shown_to_one_decimal_once_twelve_tasks_are_judged():
    from evalbench.ratings import ROUNDS, matches

    db, a, b = judged_dozen()
    games, tasks = matches(db, "dozen")
    boot = bootstrap(games, tasks, min_clusters=MIN_TASKS)
    assert (boot.rounds, boot.clusters) == (ROUNDS, 12)
    board = human_board(db, "dozen")
    for model in (a, b):
        low, high = boot.ci[model]
        assert board["models"][model]["ci"] == [round(low, 1), round(high, 1)]
        assert low != round(low, 2) and high != round(high, 2), "the numbers have more decimals than the page shows"
    low, high = boot.gaps[f"{a}-{b}"]
    assert board["gaps"] == {f"{a}-{b}": [round(low, 1), round(high, 1)]}
    assert low != round(low, 2) and high != round(high, 2)
    assert (board["tasks"], board["count"], board["converged"]) == (12, 12, True)
    # One task fewer and there is no range to show.
    db.execute("DELETE FROM ratings WHERE task_id='t11'")
    board = human_board(db, "dozen")
    assert board["gaps"] == {} and board["models"][a]["ci"] is None and board["tasks"] == 11


def test_a_justification_may_be_left_out_where_the_install_asks_for_none(ws):
    db, _ = ws
    from evalbench.ratings import rating_rows

    save_rating(db, {"result_a": 3, "result_b": 4, "preference": 1, "rater": "quiet"}, min_justification=0)
    assert rating_rows(db, limit=1)[0]["justification"] == ""
