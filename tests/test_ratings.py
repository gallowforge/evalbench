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
