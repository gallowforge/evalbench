# The statistics

Evalbench reports two kinds of number with a range beside it: a pass rate from the automatic checks, and a rating from blind judging. This page says exactly how each is computed, what the range means, and what it does not cover. The code is [`evalbench/verdict.py`](../evalbench/verdict.py) and [`evalbench/ratings.py`](../evalbench/ratings.py); the tests are [`tests/test_verdict.py`](../tests/test_verdict.py) and [`tests/test_ratings.py`](../tests/test_ratings.py).

## Pass rate

A task passes when every one of its checks passes. The pass rate is tasks passed over tasks graded. An answer that never arrived (a timeout, a rate limit) counts as graded and not passed, so a model that keeps failing to answer cannot look perfect.

**The bar.** A model clears a bar `b` on `n` graded tasks when it passes at least `ceil(b * n)` of them: 22 of 24 at 90%. The pick is the cheapest model that clears the bar. This is a rule on the measured rate, not a significance test, and the page says so by printing the range next to it.

**The range.** A 95% Wilson score interval on passed over graded. With `p = passed / n` and `z = 1.96`:

```text
centre = (p + z^2 / 2n) / (1 + z^2 / n)
half   = z * sqrt(p(1 - p) / n + z^2 / 4n^2) / (1 + z^2 / n)
```

22 of 24 gives 74% to 98%. The Wilson interval is used instead of the plain `p +/- z * sqrt(p(1-p)/n)` because it stays inside 0 to 1 and keeps its coverage near 0% and 100%, which is where a good model's pass rate sits. It treats tasks as independent draws from the kind of task the suite holds. It says nothing about tasks the suite does not contain.

## Ratings from blind judging

A judge sees two answers to the same task, sides shuffled and names hidden, and chooses on a seven-point scale. For the rating, that choice is reduced to its side: A, B, or neither.

**What blind means here.** The judging screen shows no model name, and the pair the server sends has none in it. It does carry the number of each answer's stored result, which is how the rating is filed, and every judge signs in with the install's one login, which can read every page. The run's page for the same task shows the same two answers under their models' names. So the blindness is by presentation only: it holds for a judge who does not go looking, and nothing enforces it against one who does. Nothing in the numbers below corrects for a judge who looked.

**The model.** Bradley-Terry: each model `i` has a strength `s_i > 0`, and

```text
P(i is preferred to j) = s_i / (s_i + s_j)
```

**Ties.** A tie counts as half a win for each side. Two ties between a pair weigh exactly what one win each weighs. This keeps the model at one parameter per model; it does not estimate how often judges tie (the Davidson extension would).

**The prior.** Every model also plays one virtual game against a fixed reference of strength 1, and draws it. This adds `0.5 * log(s_i) - log(1 + s_i)` to the log-likelihood for each model, which is strictly concave in `log s_i`. The plain Bradley-Terry likelihood has no maximum when a model has won, or lost, every comparison, and no unique one when the comparisons fall into separate groups. With the virtual draw there is exactly one maximum whatever the data, so an unbeaten model gets a finite rating. The price is a pull towards the middle worth one drawn game, which matters with a handful of ratings and vanishes with many.

**The fit.** Newton's method on the penalised log-likelihood in `log s`, with the step halved whenever it would not go uphill. It stops when no log-strength would move by more than `1e-10`; on the demo's 151 triage ratings, which two scripted judges gave and no person, that takes 7 steps. With thousands of one-sided judgements between two models, rounding alone can keep the steps a few times above that limit. Close to the maximum every step should be far smaller than the one before, so a step under `1e-6` that is no smaller than the last one is rounding, and the fit has arrived. The result carries a `converged` flag, false for a fit that did not get there. The tests read it; the pages and the API do not show it.

**The scale.** `rating_i = 1000 + 400 * log10(s_i / g)`, where `g` is the geometric mean of the fitted strengths. 1000 is the average model, and 400 points is 10 to 1 odds of being preferred. A rating is relative to the models it was fitted with; it is not comparable across suites.

## The range of a rating

A 95% percentile interval from a bootstrap over **tasks**:

1. Group the ratings by the task they judged.
2. Draw as many tasks as there are, with replacement, and take every rating of each drawn task.
3. Refit the model on that resample, starting from the full fit. A model that the resample happens to miss stays in, at the strength the prior gives it.
4. Repeat 1,000 times and read the 2.5th and 97.5th percentiles of each model's rating, interpolating between the two nearest values.

The random numbers are seeded, so the same ratings always give the same ranges.

**Why tasks and not single ratings.** Ratings of one task are not independent: a task one model fumbles costs it every pair it is in, with every judge. Resampling single ratings treats them as independent and reports ranges that are too narrow. Up to 2.0.1 Evalbench did that.

**Too few tasks.** Below 12 judged tasks no range is shown and no gap is called clear. A bootstrap over a handful of tasks understates the uncertainty (see the simulation below).

## Is one model ahead of another?

The page says judges *clearly* prefer A to B only when the 95% interval of the **gap** `rating_A - rating_B` stays above zero. The gap is read from the same 1,000 resamples, pair by pair.

Comparing two models' own ranges is the wrong test. Both ratings are measured against the same field, so they move together from resample to resample: two ranges can overlap while the gap between them never comes near zero, and [`test_the_gap_can_be_clear_when_the_two_ranges_overlap`](../tests/test_ratings.py) builds exactly that case.

When the interval of the gap includes zero the page says the ratings cannot separate the two yet, whichever number is higher.

## Models that nothing links

If model A was only ever judged against B, and C only against D, no judgement says anything about A against C. The fit still returns four numbers, because the prior gives it a maximum, but the gap between the two groups comes from the prior alone. Evalbench finds the connected groups of the comparison graph, reports no gap between models in different groups, and the page says they have not been compared. The judging queue always deals the least-judged pair of models next, so this only happens early in a queue or when models never answered the same task.

## What the ranges do not cover

- **Judges.** Ratings from all judges are pooled. A harsh or a careless judge is not modelled, and agreement between judges is not measured.
- **Strength of preference.** "A, slightly" and "A, clearly" count the same in the fit. Both are kept in the exports.
- **Several comparisons at once.** Each interval is 95% on its own. With five models there are ten gaps; one of them being clear by chance is not corrected for.
- **Exact coverage.** A percentile bootstrap is approximate. In a simulation with five models, six ratings per task and task-level noise, the interval of a gap contained the true gap this often:

  | Judged tasks | Resampling tasks | Resampling single ratings |
  | --- | --- | --- |
  | 4 | 80.3% | 88.2% |
  | 8 | 87.8% | 89.6% |
  | 12 | 91.1% | 91.3% |
  | 24 | 92.6% | 91.3% |
  | 48 | 93.2% | 91.0% |

  So the ranges are somewhat narrower than a true 95%, more so with few tasks, which is why none is shown under 12. Resampling tasks keeps closing in on 95% as tasks are added; resampling single ratings stops near 91%. Every interval in the simulation is made with the 1,000 resamples the product uses. `python tests/coverage_simulation.py` reproduces the table.

## How it is checked

`pytest tests/test_ratings.py tests/test_verdict.py` runs all of this:

| Claim | Test |
| --- | --- |
| Two models, 12 wins in 16, no prior: the gap is `400 * log10(3)` | `test_two_models_by_hand` |
| Records that strengths 1 : 2 : 4 predict exactly give 1 : 2 : 4 back | `test_three_models_by_hand` |
| Two ties weigh what one win each weighs | `test_a_tie_is_half_a_win_each` |
| At the maximum, observed wins equal expected wins for every model | `test_the_fit_solves_the_likelihood_equations` |
| Newton's method and Hunter's minorise-maximise iteration reach the same strengths | `test_newton_and_minorise_maximise_agree` |
| An unbeaten model is finite with the prior, and reported as not converged without it | `test_without_the_prior_an_unbeaten_model_has_no_fit_and_says_so` |
| A record of 7,991 judgements to none still converges, on the solution of its likelihood equation | `test_thousands_of_one_sided_judgements_converge_where_rounding_hides_the_last_steps` |
| Separate groups are found, and no gap is reported between them | `test_models_that_nothing_links_are_reported_as_separate_groups` |
| A bootstrap interval equals the one worked out from the binomial distribution | `test_bootstrap_interval_by_hand` |
| Same ratings, same interval; another seed, another interval | `test_bootstrap_is_seeded` |
| Whole tasks are resampled, and one task gives no interval | `test_bootstrap_resamples_whole_tasks` |
| A model missing from a resample is still counted | `test_a_model_missing_from_a_resample_is_still_counted` |
| No range below 12 judged tasks | `test_no_interval_until_enough_tasks_are_judged` |
| The Wilson interval and the bar, case by case | `tests/verdict-cases.json`, run by Python and by TypeScript |

The live demo computes the same ratings and ranges in the browser. [`web/src/demo/stats.ts`](../web/src/demo/stats.ts) follows the Python step for step, including Python's random number generator, and its tests hold it to values printed by the server.

## References

- R. A. Bradley and M. E. Terry, "Rank analysis of incomplete block designs: I. The method of paired comparisons", *Biometrika* 39 (1952).
- L. R. Ford, "Solution of a ranking problem from binary comparisons", *American Mathematical Monthly* 64 (1957): when the maximum exists.
- D. R. Hunter, "MM algorithms for generalized Bradley-Terry models", *Annals of Statistics* 32 (2004).
- E. B. Wilson, "Probable inference, the law of succession, and statistical inference", *Journal of the American Statistical Association* 22 (1927).
- B. Efron and R. J. Tibshirani, *An Introduction to the Bootstrap* (1993): percentile intervals and resampling clusters.
