/**
 * The server's arithmetic, in the browser: run summaries, Bradley-Terry ratings and their
 * bootstrap intervals (the method is written up in docs/statistics.md). Each function follows its Python original line for line (evalbench/stats.py
 * and evalbench/ratings.py), down to how Python rounds and sums, so the demo shows the numbers
 * the real app would.
 */
import type { Summary } from '../api';
import { PythonRandom } from './mt19937';

/** Python's `round`: correctly rounded, and an exact half goes to the even neighbour. */
export function pyRound(x: number, digits = 0): number {
  const [whole, frac = ''] = x.toFixed(digits + 80).split('.');
  const rounded = Number(x.toFixed(digits));
  if (frac[digits] !== '5' || /[1-9]/.test(frac.slice(digits + 1))) return rounded;
  // An exact tie: `toFixed` went away from zero, Python goes to even.
  const last = Number(digits ? frac[digits - 1] : whole[whole.length - 1]);
  if (last % 2 === 0) return Number(`${whole}.${frac.slice(0, digits) || '0'}`);
  return rounded;
}

/** Python's `sum` over floats (Neumaier since 3.12): the lost low bits are carried along. */
export function pySum(values: number[]): number {
  let sum = 0;
  let carry = 0;
  for (const v of values) {
    const t = sum + v;
    carry += Math.abs(sum) >= Math.abs(v) ? sum - t + v : v - t + sum;
    sum = t;
  }
  return sum + carry;
}

function median(values: number[]): number | null {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return pyRound(s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2, 1);
}

export interface Scored {
  status: string;
  task_id: string;
  category: string;
  passed: number | null;
  score: number | null;
  latency_ms: number | null;
  output_tokens: number | null;
}

/** An errored answer to a graded task counts as not passed (see `summarize` in stats.py). */
export function summarize(results: Scored[], unscored: ReadonlySet<string>): Summary {
  const done = results.filter((r) => r.status === 'done');
  const scored = done.filter((r) => r.passed !== null);
  const failedToAnswer = results.filter((r) => r.status === 'error' && !unscored.has(r.task_id));
  const attempted = scored.length + failedToAnswer.length;
  const passed = scored.reduce((n, r) => n + Number(r.passed), 0);
  const cats = new Map<string, number[]>();
  const add = (c: string, v: number) => cats.set(c, [...(cats.get(c) ?? []), v]);
  for (const r of scored) add(r.category, Number(r.passed));
  for (const r of failedToAnswer) add(r.category, 0);
  return {
    total: results.length,
    done: done.length,
    errors: results.filter((r) => r.status === 'error').length,
    pending: results.filter((r) => r.status === 'pending' || r.status === 'running').length,
    scored: scored.length,
    attempted,
    passed,
    pass_rate: attempted ? pyRound(passed / attempted, 4) : null,
    mean_score: attempted ? pyRound(pySum(scored.map((r) => r.score ?? 0)) / attempted, 4) : null,
    latency_ms: median(done.filter((r) => r.latency_ms !== null).map((r) => r.latency_ms as number)),
    output_tokens: done.length ? pyRound(done.reduce((n, r) => n + (r.output_tokens ?? 0), 0) / done.length) : null,
    categories: Object.fromEntries([...cats].map(([c, v]) => [c, pyRound(v.reduce((a, b) => a + b, 0) / v.length, 4)])),
  };
}

/** (model A, model B, score of A): 1 = A preferred, 0 = B preferred, 0.5 = about the same. */
export type Game = [number, number, number];

export const ROUNDS = 1000; // bootstrap resamples behind every interval
export const MIN_TASKS = 12; // judged tasks needed before an interval is shown
const TOLERANCE = 1e-10;
const ROUNDING = 1e-6; // under this, a step that is no smaller than the one before it is rounding noise
const MAX_STEPS = 100;

export interface Fit {
  /** On the reference's scale: the virtual opponent has strength 1. */
  strength: Map<number, number>;
  steps: number;
  converged: boolean;
}

/** Elo-like: 1000 is the geometric mean of the fitted models, 400 points is 10:1 odds. */
export function ratingsOf(fitted: Fit): Map<number, number> {
  const logs = [...fitted.strength].map(([p, s]) => [p, Math.log10(s)] as const);
  if (!logs.length) return new Map();
  const centre = pySum(logs.map(([, l]) => l)) / logs.length;
  return new Map(logs.map(([p, l]) => [p, 1000 + 400 * (l - centre)]));
}

function expit(x: number): number {
  if (x >= 0) return 1 / (1 + Math.exp(-x));
  const e = Math.exp(x);
  return e / (1 + e);
}

const log1pexp = (x: number) => (x > 0 ? x + Math.log1p(Math.exp(-x)) : Math.log1p(Math.exp(x)));

/** Solves a·x = b for a symmetric positive-definite `a` by elimination. Null if it is not. */
function solve(matrix: number[][], rhs: number[]): number[] | null {
  const n = rhs.length;
  const a = matrix.map((row) => [...row]);
  const b = [...rhs];
  for (let k = 0; k < n; k++) {
    const pivot = a[k][k];
    if (!(pivot > 1e-300)) return null;
    for (let i = k + 1; i < n; i++) {
      const f = a[i][k] / pivot;
      if (f) {
        for (let j = k; j < n; j++) a[i][j] -= f * a[k][j];
        b[i] -= f * b[k];
      }
    }
  }
  const x = new Array<number>(n).fill(0);
  for (let k = n - 1; k >= 0; k--) {
    let rest = b[k];
    for (let j = k + 1; j < n; j++) rest -= a[k][j] * x[j];
    x[k] = rest / a[k][k];
  }
  return x;
}

export interface FitOptions {
  players?: number[];
  prior?: number;
  start?: Map<number, number>;
}

/**
 * Bradley-Terry strengths by Newton's method on the log-likelihood: `fit` in ratings.py, step for
 * step. A tie is half a win for each side, and with a prior every model draws that many virtual
 * games against a fixed reference of strength 1, which gives the fit exactly one maximum.
 */
export function fit(games: Game[], { players = [], prior = 1, start }: FitOptions = {}): Fit {
  const names = [...new Set([...games.flatMap(([a, b]) => [a, b]), ...players])].sort((a, b) => a - b);
  const m = names.length;
  if (!m) return { strength: new Map(), steps: 0, converged: true };
  const at = new Map(names.map((p, k) => [p, k]));
  const wins = new Array<number>(m).fill(0);
  const n = names.map(() => new Array<number>(m).fill(0));
  for (const [a, b, s] of games) {
    const i = at.get(a)!;
    const j = at.get(b)!;
    wins[i] += s;
    wins[j] += 1 - s;
    n[i][j] += 1;
    n[j][i] += 1;
  }
  const target = wins.map((w) => w + prior / 2);
  const free = prior > 0 ? names.map((_, k) => k) : names.slice(1).map((_, k) => k + 1); // no prior, no scale: pin the first model
  let theta = names.map((p) => (start?.has(p) ? Math.log(start.get(p)!) : 0));
  if (prior <= 0) theta = theta.map((t) => t - theta[0]);

  const value = (t: number[]) => {
    let v = 0;
    for (let i = 0; i < m; i++) {
      v += target[i] * t[i] - prior * log1pexp(t[i]);
      for (let j = i + 1; j < m; j++) if (n[i][j]) v -= n[i][j] * (Math.max(t[i], t[j]) + Math.log1p(Math.exp(-Math.abs(t[i] - t[j]))));
    }
    return v;
  };
  const done = (steps: number, converged: boolean): Fit => ({
    strength: new Map(names.map((p, k) => [p, Math.exp(Math.max(-700, Math.min(700, theta[k])))])), // a strength with no maximum stays a number
    steps,
    converged,
  });

  if (!free.length) return done(0, true);
  let now = value(theta);
  let before = Infinity;
  for (let step = 1; step <= MAX_STEPS; step++) {
    const gradient: number[] = [];
    const curvature = free.map(() => new Array<number>(free.length).fill(0));
    free.forEach((i, row) => {
      const p0 = expit(theta[i]);
      let g = target[i] - prior * p0;
      let diagonal = prior * p0 * (1 - p0);
      for (let j = 0; j < m; j++) {
        if (!n[i][j]) continue;
        const pij = expit(theta[i] - theta[j]);
        const w = n[i][j] * pij * (1 - pij);
        g -= n[i][j] * pij;
        diagonal += w;
        if (prior > 0 || j) curvature[row][prior > 0 ? j : j - 1] = -w;
      }
      curvature[row][row] = diagonal;
      gradient.push(g);
    });
    const move = solve(curvature, gradient);
    if (!move) return done(step, false);
    const size = Math.max(...move.map(Math.abs));
    // A tiny step that stops shrinking is rounding: see `fit` in ratings.py.
    const arrived = size < TOLERANCE || (size >= before && size < ROUNDING);
    before = size;
    // Newton's step, halved until it does not go downhill; the slack absorbs rounding near the top.
    let scale = 1;
    let trial: number[];
    let then: number;
    for (;;) {
      trial = [...theta];
      free.forEach((i, row) => (trial[i] += scale * move[row]));
      then = value(trial);
      if (arrived || then >= now - 1e-12 * (1 + Math.abs(now)) || scale < 1e-9) break;
      scale /= 2;
    }
    theta = trial;
    now = then;
    if (arrived) return done(step, true);
  }
  return done(MAX_STEPS, false);
}

/** Ratings on the Elo-like scale. */
export const bradleyTerry = (games: Game[], prior = 1, players: number[] = []) => ratingsOf(fit(games, { players, prior }));

/**
 * Models that comparisons link, directly or through other models. Ratings are comparable inside
 * a group only: between two groups no judgement says anything.
 */
export function groups(games: Game[]): number[][] {
  const parent = new Map<number, number>();
  const find = (x: number): number => {
    if (!parent.has(x)) parent.set(x, x);
    while (parent.get(x) !== x) {
      parent.set(x, parent.get(parent.get(x)!)!);
      x = parent.get(x)!;
    }
    return x;
  };
  for (const [a, b] of games) {
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) parent.set(Math.max(ra, rb), Math.min(ra, rb));
  }
  const out = new Map<number, number[]>();
  for (const p of [...parent.keys()].sort((a, b) => a - b)) out.set(find(p), [...(out.get(find(p)) ?? []), p]);
  return [...out.keys()].sort((a, b) => a - b).map((k) => out.get(k)!);
}

/** The q-th quantile of sorted values, interpolated linearly between the two nearest. */
export function quantile(values: number[], q: number): number {
  const pos = q * (values.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.min(lo + 1, values.length - 1);
  return values[lo] + (pos - lo) * (values[hi] - values[lo]);
}

export interface Resampled {
  /** Each model's rating, 2.5th to 97.5th percentile. */
  ci: Map<number, [number, number]>;
  /** For each pair of linked models "low-high": rating(low id) minus rating(high id). */
  gaps: Map<string, [number, number]>;
  rounds: number;
  clusters: number;
}

export interface BootstrapOptions {
  rounds?: number;
  seed?: number;
  prior?: number;
  minClusters?: number;
}

/**
 * 95% percentile intervals from refitting on resamples, on the server's own seed. What is
 * resampled is the cluster with all its games: the task, when `clusters` names the task of each
 * game; without it, every game is its own cluster. See `bootstrap` in ratings.py.
 */
export function bootstrap(
  games: Game[],
  clusters: (string | number)[] | null = null,
  { rounds = ROUNDS, seed = 7, prior = 1, minClusters = 2 }: BootstrapOptions = {},
): Resampled {
  const members = new Map<string | number, Game[]>();
  games.forEach((g, k) => {
    const label = clusters ? clusters[k] : k;
    members.set(label, [...(members.get(label) ?? []), g]);
  });
  const blocks = [...members.values()];
  if (blocks.length < Math.max(2, minClusters)) return { ci: new Map(), gaps: new Map(), rounds: 0, clusters: blocks.length };
  const base = fit(games, { prior });
  const players = [...base.strength.keys()];
  const linked = groups(games).flatMap((group) => group.flatMap((a, i) => group.slice(i + 1).map((b) => [a, b] as const)));
  const rng = new PythonRandom(seed);
  const samples = new Map<number, number[]>(players.map((p) => [p, []]));
  const diffs = linked.map(() => [] as number[]);
  for (let round = 0; round < rounds; round++) {
    const resample = blocks.flatMap(() => blocks[rng.randrange(blocks.length)]);
    const r = ratingsOf(fit(resample, { players, prior, start: base.strength }));
    for (const p of players) samples.get(p)!.push(r.get(p)!);
    linked.forEach(([a, b], k) => diffs[k].push(r.get(a)! - r.get(b)!));
  }
  const interval = (values: number[]): [number, number] => {
    values.sort((a, b) => a - b);
    return [quantile(values, 0.025), quantile(values, 0.975)];
  };
  return {
    ci: new Map(players.map((p) => [p, interval(samples.get(p)!)])),
    gaps: new Map(linked.map(([a, b], k) => [`${a}-${b}`, interval(diffs[k])])),
    rounds,
    clusters: blocks.length,
  };
}
