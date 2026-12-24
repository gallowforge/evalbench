import { describe, expect, it } from 'vitest';
import { PythonRandom } from './mt19937';
import { bootstrap, bradleyTerry, fit, type Game, groups, pyRound, pySum, quantile, summarize } from './stats';

// Every expected value here was printed by Python 3.14, the interpreter the server runs on.

describe('python arithmetic', () => {
  it('draws the numbers random.Random(7) draws', () => {
    const a = new PythonRandom(7);
    expect(Array.from({ length: 12 }, () => a.randrange(88))).toEqual([41, 19, 50, 83, 6, 9, 68, 12, 46, 74, 7, 64]);
    const b = new PythonRandom(7);
    expect(Array.from({ length: 12 }, () => b.randrange(5))).toEqual([2, 1, 3, 0, 0, 4, 0, 2, 4, 0, 4, 1]);
  });

  it('rounds an exact half to the even neighbour, and everything else to the nearest', () => {
    expect(pyRound(0.03125, 4)).toBe(0.0312);
    expect(pyRound(12.5)).toBe(12);
    expect(pyRound(13.5)).toBe(14);
    expect(pyRound(2.675, 2)).toBe(2.67);
    expect(pyRound(0.85, 4)).toBe(0.85);
    expect(pyRound(1046.449, 1)).toBe(1046.4);
    expect(pyRound(-0.5)).toBe(-0);
  });

  it('sums floats without losing the low bits', () => {
    expect(pySum([0.1, 0.2, 0.3])).toBe(0.6);
    expect(pySum([1, 1e100, 1, -1e100])).toBe(2);
    expect(pySum([])).toBe(0);
  });
});

describe('summaries and ratings', () => {
  const row = (task_id: string, status: string, passed: number | null, score: number | null, latency_ms: number | null = 1000) => ({
    task_id,
    status,
    passed,
    score,
    latency_ms,
    category: task_id[0] === 'r' ? 'reasoning' : 'debugging',
    output_tokens: 10,
  });

  it('counts a failed answer to a graded task as not passed, and leaves ungraded tasks out', () => {
    const s = summarize(
      [
        row('r1', 'done', 1, 1, 900),
        row('r2', 'done', 0, 0.5, 1100),
        row('d1', 'error', null, null, null),
        row('d2', 'done', null, null),
        row('d3', 'error', null, null),
        row('d4', 'pending', null, null),
      ],
      new Set(['d2', 'd3']),
    );
    expect(s).toMatchObject({
      total: 6,
      done: 3,
      errors: 2,
      pending: 1,
      scored: 2,
      attempted: 3,
      passed: 1,
      pass_rate: 0.3333,
      mean_score: 0.5,
      latency_ms: 1000,
    });
    expect(s.categories).toEqual({ reasoning: 0.5, debugging: 0 });
  });

  it('has no rate before anything is graded', () => {
    expect(summarize([row('r1', 'pending', null, null, null)], new Set())).toMatchObject({
      pass_rate: null,
      mean_score: null,
      latency_ms: null,
      output_tokens: null,
    });
  });

  const games: Game[] = [
    [1, 2, 1],
    [2, 1, 0.5],
    [1, 3, 0],
    [3, 2, 1],
    [2, 3, 1],
    [1, 3, 1],
  ];

  it('rates models as the server does', () => {
    const r = bradleyTerry(games);
    expect(r.get(1)).toBeCloseTo(1050.575217989159, 9);
    expect(r.get(2)).toBeCloseTo(949.4247820108409, 9);
    expect(r.get(3)).toBeCloseTo(1000, 9);
    expect(bradleyTerry([]).size).toBe(0);
    const fitted = fit(games);
    expect(fitted.converged).toBe(true);
    expect(fitted.steps).toBe(4);
    expect(fitted.strength.get(1)).toBeCloseTo(1.3379443347863518, 12);
  });

  it('gives the closed form for two models without the prior, and a model with no games the middle', () => {
    const r = bradleyTerry([...Array<Game>(12).fill([1, 2, 1]), ...Array<Game>(4).fill([1, 2, 0])], 0);
    expect(r.get(1)! - r.get(2)!).toBeCloseTo(400 * Math.log10(3), 9);
    const withBystander = bradleyTerry([[1, 2, 1]], 1, [1, 2, 5]);
    expect(withBystander.get(1)).toBeCloseTo(1131.3840891122143, 9);
    expect(withBystander.get(5)).toBeCloseTo(1000, 9);
  });

  it('converges on thousands of one-sided judgements, and still not without the prior', () => {
    const record = Array<Game>(7991).fill([1, 2, 1]);
    const fitted = fit(record);
    expect(fitted.converged).toBe(true);
    expect(fitted.steps).toBeLessThan(20);
    expect(fitted.strength.get(1)).toBeCloseTo(127.412147944, 6);
    expect(bradleyTerry(record).get(1)).toBeCloseTo(1842.0843349, 6);
    expect(fit(record, { prior: 0 }).converged).toBe(false);
  });

  it('reports a chain of unbeaten models without a prior as finite numbers', () => {
    // The strengths run off to infinity here, past what a float can hold in either direction.
    const chain: Game[] = [
      [2, 6, 1],
      [5, 2, 0],
      [3, 6, 1],
      [2, 6, 1],
      [4, 5, 0],
      [3, 2, 0],
      [5, 4, 1],
      [1, 2, 1],
    ];
    for (const record of [chain, chain.map(([a, b, s]): Game => [a, b, 1 - s])]) {
      const result = fit(record, { prior: 0 });
      expect(result.converged).toBe(false);
      expect([...result.strength.values()].every((s) => s > 0 && Number.isFinite(s))).toBe(true);
      expect([...bradleyTerry(record, 0).values()].every(Number.isFinite)).toBe(true);
    }
  });

  it('keeps models that nothing links in separate groups', () => {
    const apart: Game[] = [...Array<Game>(5).fill([1, 2, 1]), [3, 4, 0], [3, 4, 0], [3, 4, 1]];
    expect(groups(apart)).toEqual([
      [1, 2],
      [3, 4],
    ]);
    expect(groups([...apart, [2, 3, 0.5]])).toEqual([[1, 2, 3, 4]]);
    const r = bradleyTerry(apart);
    expect(r.get(1)).toBeCloseTo(1239.400869259051, 9);
    expect(r.get(4)).toBeCloseTo(1050.891721506773, 9);
    expect([...bootstrap(apart, null, { rounds: 20 }).gaps.keys()]).toEqual(['1-2', '3-4']);
  });

  it('reads quantiles between the two nearest values', () => {
    expect(quantile([1, 2, 3, 4, 5], 0.025)).toBeCloseTo(1.1, 12);
    expect(quantile([10, 20], 0.975)).toBeCloseTo(19.75, 12);
    expect(quantile([7], 0.5)).toBe(7);
  });

  it('resamples on the same seed, so the intervals match too', () => {
    const { ci, gaps, rounds, clusters } = bootstrap(games);
    expect([rounds, clusters]).toEqual([1000, 6]);
    expect(ci.get(1)![0]).toBeCloseTo(858.4874962965068, 7);
    expect(ci.get(1)![1]).toBeCloseTo(1274.916956460923, 7);
    expect(ci.get(2)![0]).toBeCloseTo(725.0830435390769, 7);
    expect(ci.get(2)![1]).toBeCloseTo(1135.8438778044397, 7);
    expect(ci.get(3)![0]).toBeCloseTo(727.6995832256662, 7);
    expect(ci.get(3)![1]).toBeCloseTo(1273.7223637578068, 7);
    expect(gaps.get('1-2')![0]).toBeCloseTo(-224.07915119265726, 7);
    expect(gaps.get('1-2')![1]).toBeCloseTo(431.0352415053735, 7);
    expect(gaps.get('2-3')![0]).toBeCloseTo(-493.62478582847154, 7);
    expect(bootstrap([[1, 2, 1]]).ci.size).toBe(0);
  });

  it('resamples whole tasks when the tasks are named', () => {
    const { ci, gaps, clusters } = bootstrap(games, ['a', 'a', 'b', 'b', 'c', 'c']);
    expect(clusters).toBe(3);
    expect(ci.get(1)![0]).toBeCloseTo(842.8831961192062, 7);
    expect(ci.get(3)![1]).toBeCloseTo(1314.2336077615876, 7);
    expect(gaps.get('1-2')![0]).toBeCloseTo(0, 7);
    expect(gaps.get('1-2')![1]).toBeCloseTo(172.53956975592564, 7);
    expect(bootstrap(games, ['a', 'a', 'b', 'b', 'c', 'c'], { minClusters: 4 }).ci.size).toBe(0);
  });
});
