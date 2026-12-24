"""Blind pairwise rating and the statistics behind the human leaderboard.

Pairs are two answers to the same task from different models. Sides are shuffled, names are never
sent to the rater, and the next pair is the least-rated one, so coverage stays balanced across
model pairs. Preferences are fitted with a Bradley-Terry model and reported on an Elo-like scale,
with 95% intervals from a bootstrap that resamples the judged tasks."""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

from evalbench.db import Database, dumps, now
from evalbench.suites import FLAGS, PREFERENCE_LABELS, SCALE, Suite, parse_suite

FLAG_IDS = {f["id"] for f in FLAGS}


class RatingError(ValueError):
    pass


@lru_cache(maxsize=64)
def _suite_from_text(text: str) -> Suite:
    return parse_suite(text)


def scope_results(db: Database, *, run_id: int | None = None, suite_id: str | None = None) -> list[dict]:
    """Answers available for rating. A run scope uses that run; a suite scope uses each model's
    most recent answer to each task across all runs of the suite."""
    if run_id is not None:
        return db.all(
            """SELECT r.id, r.run_id, r.task_id, r.task_hash, r.model_id, r.output, u.suite_id, u.suite_yaml
               FROM results r JOIN runs u ON u.id=r.run_id
               WHERE r.run_id=? AND r.status='done' AND COALESCE(r.output,'')<>''""",
            (run_id,),
        )
    return db.all(
        """SELECT r.id, r.run_id, r.task_id, r.task_hash, r.model_id, r.output, u.suite_id, u.suite_yaml
           FROM results r JOIN runs u ON u.id=r.run_id
           WHERE u.suite_id=? AND r.status='done' AND COALESCE(r.output,'')<>''
             AND r.run_id = (SELECT MAX(r2.run_id) FROM results r2 JOIN runs u2 ON u2.id=r2.run_id
                             WHERE u2.suite_id=u.suite_id AND r2.task_id=r.task_id AND r2.model_id=r.model_id
                               AND r2.status='done')""",
        (suite_id,),
    )


def pair_key(a: int, b: int) -> str:
    return f"{min(a, b)}-{max(a, b)}"


def _candidate_pairs(results: list[dict]) -> list[tuple[dict, dict]]:
    by_task: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_task[r["task_id"]].append(r)
    pairs = []
    for task_id in sorted(by_task):
        for x, y in combinations(sorted(by_task[task_id], key=lambda r: r["model_id"]), 2):
            # Same task version only: a pair never compares answers to two different prompts.
            if x["model_id"] != y["model_id"] and x["task_hash"] == y["task_hash"] and x["output"].strip() != y["output"].strip():
                pairs.append((x, y))
    return pairs


def progress(db: Database, rater: str, *, run_id: int | None = None, suite_id: str | None = None) -> dict:
    results = scope_results(db, run_id=run_id, suite_id=suite_id)
    pairs = _candidate_pairs(results)
    done = _rated_pairs(db, rater)
    rated = sum(1 for x, y in pairs if frozenset((x["id"], y["id"])) in done)
    return {"total": len(pairs), "rated": rated, "remaining": len(pairs) - rated}


def _rated_pairs(db: Database, rater: str) -> set[frozenset]:
    rows = db.all("SELECT result_a, result_b FROM ratings WHERE rater=?", (rater,))
    return {frozenset((r["result_a"], r["result_b"])) for r in rows}


def next_pair(
    db: Database, rater: str, *, run_id: int | None = None, suite_id: str | None = None, skip: list[str] | None = None,
    rng: random.Random | None = None,
) -> dict | None:
    """`skip` holds pair keys ("12-34", lower id first) the rater passed over in this session;
    they come back only once nothing else is left."""
    rng = rng or random.Random()
    results = scope_results(db, run_id=run_id, suite_id=suite_id)
    pairs = _candidate_pairs(results)
    done = _rated_pairs(db, rater)
    open_pairs = [(x, y) for x, y in pairs if frozenset((x["id"], y["id"])) not in done]
    if not open_pairs:
        return None
    skipped = set(skip or [])
    fresh = [(x, y) for x, y in open_pairs if pair_key(x["id"], y["id"]) not in skipped]
    choices = fresh or open_pairs
    pair_counts: dict[frozenset, int] = defaultdict(int)
    model_counts: dict[frozenset, int] = defaultdict(int)
    for r in db.all("SELECT result_a, result_b, model_a, model_b FROM ratings"):
        pair_counts[frozenset((r["result_a"], r["result_b"]))] += 1
        model_counts[frozenset((r["model_a"], r["model_b"]))] += 1
    rng.shuffle(choices)
    x, y = min(
        choices,
        key=lambda p: (pair_counts[frozenset((p[0]["id"], p[1]["id"]))], model_counts[frozenset((p[0]["model_id"], p[1]["model_id"]))]),
    )
    if rng.random() < 0.5:
        x, y = y, x
    suite = _suite_from_text(x["suite_yaml"])
    task = suite.task(x["task_id"])
    if task is None:
        return None
    return {
        "suite_id": x["suite_id"],
        "run_id": run_id,
        "task": {
            "id": task.id,
            "title": task.title or task.id,
            "category": task.category,
            "prompt": task.prompt,
            "system": suite.system_for(task),
            "reference": task.reference,
            "notes": task.notes,
        },
        "rubric": [d.model_dump() for d in suite.rubric_for(task)],
        "key": pair_key(x["id"], y["id"]),
        "a": {"result_id": x["id"], "output": x["output"]},
        "b": {"result_id": y["id"], "output": y["output"]},
        "progress": {"total": len(pairs), "rated": len(pairs) - len(open_pairs), "remaining": len(open_pairs)},
    }


def rating_options() -> dict:
    return {
        "flags": FLAGS,
        "scale": [{"value": k, "label": v} for k, v in SCALE.items()],
        "preference": [{"value": k, "label": v} for k, v in PREFERENCE_LABELS.items()],
        "confidence": ["low", "medium", "high"],
    }


def save_rating(db: Database, payload: dict, min_justification: int = 30) -> int:
    try:
        a_id, b_id = int(payload["result_a"]), int(payload["result_b"])
        preference = int(payload["preference"])
    except (KeyError, TypeError, ValueError):
        raise RatingError("result_a, result_b and preference are required") from None
    if preference not in PREFERENCE_LABELS:
        raise RatingError("preference must be between -3 (A much better) and 3 (B much better)")
    justification = str(payload.get("justification") or "").strip()
    if len(justification) < min_justification:
        raise RatingError(f"write at least {min_justification} characters explaining the choice")
    rows = {
        r["id"]: r
        for r in db.all(
            """SELECT r.id, r.task_id, r.task_hash, r.model_id, r.run_id, r.status, r.output, u.suite_id, u.suite_yaml
               FROM results r JOIN runs u ON u.id=r.run_id WHERE r.id IN (?,?)""",
            (a_id, b_id),
        )
    }
    if len(rows) != 2:
        raise RatingError("both answers must exist")
    a, b = rows[a_id], rows[b_id]
    if a["task_id"] != b["task_id"] or a["suite_id"] != b["suite_id"] or a["task_hash"] != b["task_hash"]:
        raise RatingError("both answers must be to the same version of the same task")
    if a["model_id"] == b["model_id"]:
        raise RatingError("compare answers from two different models")
    if any(r["status"] != "done" or not (r["output"] or "").strip() for r in (a, b)):
        raise RatingError("both answers must be finished")
    rater = str(payload.get("rater") or "").strip()[:40]
    already = db.scalar(
        "SELECT COUNT(*) FROM ratings WHERE rater=? AND ((result_a=? AND result_b=?) OR (result_a=? AND result_b=?))",
        (rater, a_id, b_id, b_id, a_id),
    )
    if already:
        raise RatingError("you have already rated this pair")
    suite = _suite_from_text(a["suite_yaml"])
    task = suite.task(a["task_id"])
    dims = {d.id for d in suite.rubric_for(task)} if task else set()
    raw_scores = payload.get("scores") or {}
    raw_flags = payload.get("flags") or {}
    if not isinstance(raw_scores, dict) or not isinstance(raw_flags, dict):
        raise RatingError("scores and flags are objects keyed by side, a and b")
    scores: dict[str, dict[str, int]] = {"a": {}, "b": {}}
    for side in ("a", "b"):
        side_scores = raw_scores.get(side) or {}
        if not isinstance(side_scores, dict):
            raise RatingError("scores for each side map rubric dimensions to 1-5")
        for dim, value in side_scores.items():
            if dim not in dims:
                raise RatingError(f"unknown rubric dimension '{dim}'")
            try:
                v = int(value)
            except (TypeError, ValueError):
                raise RatingError("rubric scores run from 1 to 5") from None
            if v not in SCALE:
                raise RatingError("rubric scores run from 1 to 5")
            scores[side][dim] = v
    flags = {}
    for side in ("a", "b"):
        side_flags = raw_flags.get(side) or []
        if not isinstance(side_flags, list):
            raise RatingError("flags for each side are a list")
        flags[side] = sorted({f for f in side_flags if f in FLAG_IDS})
    confidence = payload.get("confidence")
    if confidence not in (None, "", "low", "medium", "high"):
        raise RatingError("confidence is low, medium or high")
    try:
        seconds = payload.get("seconds")
        seconds = max(0, min(int(seconds), 86_400)) if seconds not in (None, "") else None
        run_id = int(payload["run_id"]) if payload.get("run_id") not in (None, "") else None
    except (TypeError, ValueError):
        raise RatingError("seconds and run_id are numbers") from None
    return db.insert(
        """INSERT INTO ratings(suite_id, run_id, task_id, result_a, result_b, model_a, model_b, preference,
           scores, flags, justification, confidence, rater, seconds, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            a["suite_id"], run_id, a["task_id"], a_id, b_id, a["model_id"], b["model_id"],
            preference, dumps(scores), dumps(flags), justification, confidence or None,
            rater, seconds, payload.get("created_at") or now(),
        ),
    )


# ---------- statistics ----------
#
# The method, its assumptions and the checks behind it are written up in docs/statistics.md.

Game = tuple[int, int, float]  # (model A, model B, score of A): 1 = A preferred, 0 = B, 0.5 = a tie

ROUNDS = 1000  # bootstrap resamples behind every interval
MIN_TASKS = 12  # judged tasks needed before an interval is shown
TOLERANCE = 1e-10  # the fit stops when no log-strength moves more than this in one step
ROUNDING = 1e-6  # under this, a step that is no smaller than the one before it is rounding noise
MAX_STEPS = 100  # Newton steps; a fit that has a maximum reaches it in under ten

def matches(db: Database, suite_id: str) -> tuple[list[Game], list[str]]:
    """Every rating of a suite as a game, and beside it the task each one was a judgement of.
    The seven-point preference is reduced to its side: A, B or neither."""
    games, tasks = [], []
    for r in db.all("SELECT model_a, model_b, preference, task_id FROM ratings WHERE suite_id=? ORDER BY id", (suite_id,)):
        p = r["preference"]
        games.append((r["model_a"], r["model_b"], 1.0 if p < 0 else 0.0 if p > 0 else 0.5))
        tasks.append(r["task_id"])
    return games, tasks


@dataclass(frozen=True)
class Fit:
    strength: dict[int, float]  # on the reference's scale: the virtual opponent has strength 1
    steps: int
    converged: bool

    def ratings(self) -> dict[int, float]:
        """Elo-like: 1000 is the geometric mean of the fitted models, 400 points is 10:1 odds."""
        if not self.strength:
            return {}
        centre = sum(math.log10(s) for s in self.strength.values()) / len(self.strength)
        return {p: 1000 + 400 * (math.log10(s) - centre) for p, s in self.strength.items()}


def _expit(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _log1pexp(x: float) -> float:
    """log(1 + e^x) without overflow."""
    return x + math.log1p(math.exp(-x)) if x > 0 else math.log1p(math.exp(x))


def _solve(a: list[list[float]], b: list[float]) -> list[float] | None:
    """Solves a·x = b for a symmetric positive-definite `a` by elimination. None if it is not."""
    n = len(b)
    a = [row[:] for row in a]
    b = b[:]
    for k in range(n):
        pivot = a[k][k]
        if not pivot > 1e-300:
            return None
        for i in range(k + 1, n):
            f = a[i][k] / pivot
            if f:
                for j in range(k, n):
                    a[i][j] -= f * a[k][j]
                b[i] -= f * b[k]
    x = [0.0] * n
    for k in range(n - 1, -1, -1):
        rest = b[k]
        for j in range(k + 1, n):
            rest -= a[k][j] * x[j]
        x[k] = rest / a[k][k]
    return x


def fit(
    games: list[Game], *, players: list[int] | None = None, prior: float = 1.0,
    start: dict[int, float] | None = None, tolerance: float = TOLERANCE, max_steps: int = MAX_STEPS,
) -> Fit:
    """Bradley-Terry strengths by Newton's method on the log-likelihood.

    Model: P(i is preferred to j) = s_i / (s_i + s_j). A tie counts as half a win for each side.
    With `prior` > 0 every model also plays `prior` virtual games against a fixed reference of
    strength 1 and draws them. That term is strictly concave in each log-strength, so the
    penalised likelihood has exactly one maximum whatever the data: a model that never lost stays
    finite, and models that no chain of comparisons links still get a number (see `groups`, which
    says when such numbers must not be compared).

    With `prior=0` this is the plain maximum-likelihood fit, with the first model's strength
    pinned at 1. It exists only when every model has both won and lost along a chain that reaches
    every other model; when it does not, `converged` is False.

    `players` adds models that have no game in `games`, so a bootstrap resample that happens to
    miss a model still reports it (at the prior's strength) instead of dropping it. `start` is
    a first guess, which saves steps when refitting a resample."""
    names = sorted({p for a, b, _ in games for p in (a, b)} | set(players or ()))
    m = len(names)
    if not m:
        return Fit({}, 0, True)
    at = {p: k for k, p in enumerate(names)}
    wins = [0.0] * m
    n = [[0.0] * m for _ in range(m)]
    for a, b, s in games:
        i, j = at[a], at[b]
        wins[i] += s
        wins[j] += 1 - s
        n[i][j] += 1
        n[j][i] += 1
    target = [w + prior / 2 for w in wins]
    free = list(range(m)) if prior > 0 else list(range(1, m))  # no prior, no scale: pin the first model
    theta = [math.log(start[p]) if start and p in start else 0.0 for p in names]
    if prior <= 0:
        theta = [t - theta[0] for t in theta]

    def value(t: list[float]) -> float:
        v = 0.0
        for i in range(m):
            v += target[i] * t[i] - prior * _log1pexp(t[i])
            for j in range(i + 1, m):
                if n[i][j]:
                    v -= n[i][j] * (max(t[i], t[j]) + math.log1p(math.exp(-abs(t[i] - t[j]))))
        return v

    def done(steps: int, converged: bool) -> Fit:
        # Without a prior a model that never lost has no finite strength. Its log-strength is held
        # inside what a float can carry, so the caller gets `converged` False and not a crash.
        return Fit({p: math.exp(max(-700.0, min(700.0, theta[at[p]]))) for p in names}, steps, converged)

    if not free:
        return done(0, True)
    now, before = value(theta), math.inf
    for step in range(1, max_steps + 1):
        gradient = []
        curvature = [[0.0] * len(free) for _ in free]
        for row, i in enumerate(free):
            p0 = _expit(theta[i])
            g = target[i] - prior * p0
            diagonal = prior * p0 * (1 - p0)
            for j in range(m):
                if n[i][j]:
                    pij = _expit(theta[i] - theta[j])
                    w = n[i][j] * pij * (1 - pij)
                    g -= n[i][j] * pij
                    diagonal += w
                    if prior > 0 or j:
                        curvature[row][j if prior > 0 else j - 1] = -w
            curvature[row][row] = diagonal
            gradient.append(g)
        move = _solve(curvature, gradient)
        if move is None:
            return done(step, False)
        size = max(abs(d) for d in move)
        # Close to the maximum each step is about the square of the one before. With thousands of
        # one-sided judgements rounding keeps the steps above the tolerance: when a tiny step stops
        # shrinking, the fit is as close to the maximum as these numbers can say.
        arrived = size < tolerance or before <= size < ROUNDING
        before = size
        # Newton's step, halved until it does not go downhill. The likelihood is concave, so a
        # short enough step always goes up; the slack only absorbs rounding near the top.
        scale = 1.0
        while True:
            trial = theta[:]
            for row, i in enumerate(free):
                trial[i] += scale * move[row]
            then = value(trial)
            if arrived or then >= now - 1e-12 * (1 + abs(now)) or scale < 1e-9:
                break
            scale /= 2
        theta, now = trial, then
        if arrived:
            return done(step, True)
    return done(max_steps, False)


def bradley_terry(games: list[Game], prior: float = 1.0, players: list[int] | None = None) -> dict[int, float]:
    """Ratings on the Elo-like scale. See `fit` for the model."""
    return fit(games, players=players, prior=prior).ratings()


def groups(games: list[Game]) -> list[list[int]]:
    """Models that comparisons link, directly or through other models. Ratings are comparable
    inside a group only: between two groups no judgement says anything, and the gap between
    their numbers comes from the prior alone."""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, _ in games:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    out: dict[int, list[int]] = defaultdict(list)
    for p in sorted(parent):
        out[find(p)].append(p)
    return [out[k] for k in sorted(out)]


def quantile(values: list[float], q: float) -> float:
    """The q-th quantile of sorted values, interpolated linearly between the two nearest."""
    pos = q * (len(values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (pos - lo) * (values[hi] - values[lo])


def pair_key_models(a: int, b: int) -> str:
    return f"{min(a, b)}-{max(a, b)}"


@dataclass(frozen=True)
class Resampled:
    """95% percentile intervals from a bootstrap. `ci` is each model's rating; `gaps` is, for
    each pair of linked models "low-high", the interval of rating(low id) minus rating(high id)."""

    ci: dict[int, tuple[float, float]]
    gaps: dict[str, tuple[float, float]]
    rounds: int
    clusters: int


def bootstrap(
    games: list[Game], clusters: list | None = None, *, rounds: int = ROUNDS, seed: int = 7,
    prior: float = 1.0, min_clusters: int = 2,
) -> Resampled:
    """Refits the model on `rounds` resamples and reads the 2.5th and 97.5th percentiles.

    What is resampled is the cluster, with all its games together: the task, when `clusters`
    names the task of each game. Ratings of one task are not independent (a task one model
    fumbles costs it every pair it is in), so resampling single ratings would report intervals
    that are too narrow. Without `clusters` every game is its own cluster.

    The gap between two models is read from the same resamples, pair by pair. That is the
    right test of "is A ahead of B": two models' own intervals can overlap while the gap
    between them stays clear of zero, because their ratings move together.

    The seed is fixed, so the same ratings always give the same intervals."""
    labels = list(range(len(games))) if clusters is None else clusters
    members: dict = defaultdict(list)
    for game, label in zip(games, labels, strict=True):
        members[label].append(game)
    blocks = list(members.values())
    if len(blocks) < max(2, min_clusters):
        return Resampled({}, {}, 0, len(blocks))
    base = fit(games, prior=prior)
    players = sorted(base.strength)
    linked = [(a, b) for group in groups(games) for a, b in combinations(group, 2)]
    rng = random.Random(seed)
    samples: dict[int, list[float]] = {p: [] for p in players}
    diffs: dict[tuple[int, int], list[float]] = {pair: [] for pair in linked}
    for _ in range(rounds):
        resample = [g for _ in blocks for g in blocks[rng.randrange(len(blocks))]]
        r = fit(resample, players=players, prior=prior, start=base.strength).ratings()
        for p in players:
            samples[p].append(r[p])
        for a, b in linked:
            diffs[(a, b)].append(r[a] - r[b])

    def interval(values: list[float]) -> tuple[float, float]:
        values.sort()
        return quantile(values, 0.025), quantile(values, 0.975)

    return Resampled(
        {p: interval(v) for p, v in samples.items()},
        {pair_key_models(a, b): interval(v) for (a, b), v in diffs.items()},
        rounds,
        len(blocks),
    )


@lru_cache(maxsize=32)
def _board(games: tuple[Game, ...], tasks: tuple[str, ...]) -> dict:
    """The fit and its intervals for one set of ratings. Cached: a page asks several times."""
    base = fit(list(games))
    boot = bootstrap(list(games), list(tasks), min_clusters=MIN_TASKS)
    return {"ratings": base.ratings(), "converged": base.converged, "boot": boot, "groups": groups(list(games))}


def human_board(db: Database, suite_id: str) -> dict:
    games, tasks = matches(db, suite_id)
    stats = _board(tuple(games), tuple(tasks))
    ratings, boot = stats["ratings"], stats["boot"]
    record: dict[int, dict] = defaultdict(lambda: {"wins": 0.0, "games": 0, "ties": 0})
    h2h: dict[str, dict] = {}
    for a, b, s in games:
        for p, score in ((a, s), (b, 1 - s)):
            record[p]["wins"] += score
            record[p]["games"] += 1
            record[p]["ties"] += 1 if s == 0.5 else 0
        key, flip = (f"{a}-{b}", False) if a < b else (f"{b}-{a}", True)
        cell = h2h.setdefault(key, {"wins": 0.0, "games": 0})
        cell["wins"] += (1 - s) if flip else s  # wins of the lower id
        cell["games"] += 1
    models = {}
    for p, r in ratings.items():
        rec = record[p]
        models[p] = {
            "rating": round(r, 1),
            "ci": [round(boot.ci[p][0], 1), round(boot.ci[p][1], 1)] if p in boot.ci else None,
            "win_rate": round(rec["wins"] / rec["games"], 4) if rec["games"] else None,
            "games": rec["games"],
            "ties": rec["ties"],
        }
    return {
        "models": models,
        "h2h": h2h,
        "count": len(games),
        # rating(lower id) - rating(higher id) with its 95% interval, for every linked pair
        "gaps": {k: [round(lo, 1), round(hi, 1)] for k, (lo, hi) in boot.gaps.items()},
        "groups": stats["groups"],
        "tasks": len(set(tasks)),
        "min_tasks": MIN_TASKS,
        "converged": stats["converged"],
    }


def rating_rows(db: Database, suite_id: str | None = None, limit: int | None = None) -> list[dict]:
    sql = "SELECT * FROM ratings" + (" WHERE suite_id=?" if suite_id else "") + " ORDER BY id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = db.all(sql, (suite_id,) if suite_id else ())
    for r in rows:
        r["scores"] = json.loads(r["scores"])
        r["flags"] = json.loads(r["flags"])
        r["preference_label"] = PREFERENCE_LABELS[r["preference"]]
    return rows
