"""How often does the 95% interval of a rating gap contain the true gap?

Not part of the test run (it takes a few minutes):  python tests/coverage_simulation.py

Five models with known skills. Each task shifts every model's skill by its own random amount, so
the ratings of one task are correlated, the way real judgements are. Each task gets six ratings on
random pairs, 15% of them ties. For every simulated set of ratings the gap between each pair of
models is bracketed twice: resampling whole tasks (what Evalbench does) and resampling single
ratings (what it did before 2.1). Every interval is made the way the product makes it, with
the product's own number of resamples (ratings.ROUNDS). The truth is the fit on 40,000 tasks.

docs/statistics.md quotes the output of this file."""

import math
import random

from evalbench import ratings

SKILL = [1.2, 0.5, 0.2, -0.4, -1.5]
PAIRS = [(a, b) for a in range(5) for b in range(a + 1, 5)]


def judgements(rng: random.Random, tasks: int, per_task: int = 6, noise: float = 1.0):
    games, labels = [], []
    for t in range(tasks):
        shift = [rng.gauss(0, noise) for _ in SKILL]
        for _ in range(per_task):
            a, b = rng.sample(range(5), 2)
            p = 1 / (1 + math.exp((SKILL[b] + shift[b]) - (SKILL[a] + shift[a])))
            games.append((a, b, 0.5 if rng.random() < 0.15 else 1.0 if rng.random() < p else 0.0))
            labels.append(t)
    return games, labels


def main() -> None:
    rng = random.Random(11)
    big, _ = judgements(rng, 40_000)
    truth = ratings.fit(big, prior=0).ratings()
    for tasks in (4, 8, 12, 24, 48):
        hit = {"tasks": 0, "ratings": 0}
        width = {"tasks": 0.0, "ratings": 0.0}
        n = 0
        for _ in range(300):
            games, labels = judgements(rng, tasks)
            for name, boot in (
                ("tasks", ratings.bootstrap(games, labels)),
                ("ratings", ratings.bootstrap(games)),
            ):
                for a, b in PAIRS:
                    if f"{a}-{b}" not in boot.gaps:
                        continue
                    lo, hi = boot.gaps[f"{a}-{b}"]
                    hit[name] += lo <= truth[a] - truth[b] <= hi
                    width[name] += hi - lo
                    n += name == "tasks"
        print(
            f"{tasks:3d} tasks: resampling tasks covers {hit['tasks'] / n:.1%} (mean width {width['tasks'] / n:.0f});"
            f" resampling ratings covers {hit['ratings'] / n:.1%} (mean width {width['ratings'] / n:.0f})",
            flush=True,
        )


if __name__ == "__main__":
    main()
