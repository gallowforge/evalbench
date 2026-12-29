# Evalbench

Evalbench names the cheapest model that is good enough for your own job, and shows the proof.

[![CI](https://img.shields.io/github/actions/workflow/status/gallowforge/evalbench/ci.yml?branch=main&label=CI&style=flat)](https://github.com/gallowforge/evalbench/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/tag/gallowforge/evalbench?label=release&sort=semver&style=flat)](https://github.com/gallowforge/evalbench/tags)
[![Licence](https://img.shields.io/github/license/gallowforge/evalbench?label=licence&style=flat)](LICENSE)

<a href="https://gallowforge.dev/evalbench/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/verdict-dark.webp">
    <img src="docs/readme/verdict-light.webp" width="840" alt="The verdict page for the support triage job. The headline reads: Use Orion Mini. It gets 22 of 24 right for $0.12 per 1,000 answers. Nimbus Pro gets all 24, at 26 times the price. Beside it, a chart places each of five models by cost and by the share of answers it got right, with the 90% bar drawn across it and a slider that moves the bar.">
  </picture>
</a>

**[Live demo](https://gallowforge.dev/evalbench/)** · [Quickstart](#quickstart) · [How it works](#how-it-works) · [The statistics](docs/statistics.md) · [Changelog](CHANGELOG.md)

A leaderboard tells you which model is best at someone else's tasks. A few chats tell you which one sounds best. Neither tells you which model to put behind the job you actually have, or what a cheaper one would cost you in mistakes.

Evalbench answers that for your own job. You write down what a good answer is, run the models you are considering, and it names the one to use: the cheapest model that clears your bar, with every number behind the pick on the page. When nothing clears the bar, it says that instead. It runs local models in LM Studio or Ollama and API models from Anthropic and OpenAI, keeps everything in one SQLite file, and never stores an API key.

## One answer, at the bar you set

The bar is the share of examples a model must get right. Of the models that clear it, the pick is the cheapest, or the fastest if you ask for that. In the demo's support triage job the bar is 90%: Orion Mini gets 22 of 24 right for $0.12 per 1,000 answers, and Nimbus Pro gets all 24 at 26 times the price. Drag the bar to 80% and the answer becomes Atlas 70B, a local model with no API bill. Drag it to 95% and only Nimbus Pro is left. On the core battery at 95% nothing clears it, and the page says so: **No model is good enough yet**, then the closest model and how far short it is.

The rule is small on purpose. Every number it uses is on the page, so the pick can be checked by hand. Cost is worked out from the tokens the run really used, at prices you set yourself in dollars per million tokens. Evalbench never looks a price up, and a model with no price is never called the cheapest.

The five models in the demo (Nimbus Pro, Atlas 70B, Orion Mini, Lyra Flash, Vega 8B) are invented, and so are their prices. Their answers are scripted, and so are the demo's two judges: no person made any of its 239 ratings. Every check result, pass rate, cost, rating and verdict in these pictures is computed from those answers and those ratings by the code that grades real runs.

## Every number behind the pick

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/evidence-dark.webp">
  <img src="docs/readme/evidence-light.webp" width="840" alt="Two sections of the verdict page. Every model: a table with one row per model, how many of 24 it got right, the cost of 1,000 answers, the median latency and a verdict. Nimbus Pro clears the bar at 26 times the price of the pick, Orion Mini is the pick, and under the bar line Atlas 70B is 1 short, Lyra Flash 2 short and Vega 8B 7 short. Before you ship it: nothing to spare, a small sample whose true pass rate could be anywhere from 74% to 98%, the cost of a million answers, and the two examples the pick gets wrong, by name.">
</picture>

- **Every model, one line each.** How many it got right, what 1,000 answers cost, its median latency, and where it stands: the pick, clears the bar, or how many short. A model that another one beats says so in words: `Atlas 70B is cheaper and more accurate`.
- **Before you ship it.** The pick's margin (`It needs 22 of 24 and gets exactly 22`), the range its true pass rate could lie in on a sample this size (74% to 98% on 24 examples), what a million answers would cost ($116, against $3,032 for the most accurate model), and the examples it gets wrong, by name, with the check each one fails.
- **Task by task.** One square per example and model, red for a miss. Each square opens that example with every model's answer in columns, and each check's verdict with its reason: `3 sentences (max 2)`, `expected "36", got "24"`.

## Say what a good answer is, once

A suite is a YAML file of tasks. Each task carries the checks that grade it, so a run needs nobody watching.

- **Seven kinds of automatic check.** `exact` (numbers compare by value, so `4.50 hours` matches `4.5`), `contains`, `not_contains`, `regex`, `length` in words, characters, lines or sentences, `json` with required keys and values, and `python`, which runs tests against the code in the answer inside the sandbox.
- **Grade the part that matters.** A check can read the whole answer, the last line, an `Answer:` line, the first code block or the first JSON value. A text check can also grade one field of a JSON answer, so `category` must equal `billing` while `reply` stays under 60 words and never promises a refund. Reasoning blocks that some local models print (`<think>…</think>`) are removed first.
- **The bar lives with the job.** A suite can set its own `bar`, so the triage job asks for 90% wherever it is run. Without one, the bar is 90%.
- **Rubrics for people.** Each suite defines the dimensions judges score from 1 to 5, such as accuracy, policy and tone. A task can override them.

[`examples/suite-template.yaml`](examples/suite-template.yaml) uses every field and every check type, with a comment on each.

## Judge what checks cannot count, without knowing who wrote it

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/judge-dark.webp">
  <img src="docs/readme/judge-light.webp" width="840" alt="The judging screen. A customer who forgot to cancel asks for a full refund. Two answers, labelled only A and B, are shown side by side in their fields. Each is scored from 1 to 5 on accuracy, policy, helpfulness and tone, and answer A is ticked for ignoring a constraint because it promises the refund. Below, the judge has circled B, clearly on a seven-stop scale and written why. No model name is on the screen.">
</picture>

Checks grade what can be counted. Tone and judgement take a person, so answers are also compared two at a time, with the sides shuffled and the names hidden.

- **The questions rating platforms ask.** Score each answer from 1 to 5 on every rubric dimension, tick issues such as a factual error or an ignored constraint, choose a side on a seven-point scale, and write a justification. Confidence and time spent are recorded too.
- **A queue that stays balanced.** The next pair is always the least-rated one, so every pair of models gets coverage. Each rater has their own queue, and skipped pairs come back last. Keys `1` to `7` choose, `S` skips, `Ctrl`+`Enter` submits.
- **The labels come off at the end.** The server sends a pair as two answers, each with the number of its stored result and no model name, so the names are not in the page to find. When your queue is done, the cards turn over and every pair you judged shows who wrote what. The run's own pages are still open to the same login, which [Limits](#limits) spells out.

## A lead inside the noise is called one

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/judges-dark.webp">
  <img src="docs/readme/judges-light.webp" width="840" alt="The judges' section of the verdict page. It reads: Judges clearly prefer Nimbus Pro to Orion Mini (1,302 against 1,029). They also lean towards Atlas 70B (1,079 against 1,029), but the gap is within the noise: 151 ratings cannot separate the two yet. Below, each of five models has a rating with its 95% range drawn as a band, and a head-to-head grid shows how often each model was preferred over each other one.">
</picture>

Preferences are fitted with a Bradley-Terry model and shown on a scale where 1000 is the average model and 400 points is 10 to 1 odds of being preferred.

- **Ties count.** A tie is half a win for each side.
- **Ranges come from the tasks.** A 95% interval from 1,000 seeded bootstrap resamples of the judged tasks, not of single ratings, because ratings of one task rise and fall together. No range is shown until 12 tasks have been judged.
- **"Clearly" has a test.** One model is called clearly preferred to another only when the interval of the gap between the two stays above zero. Otherwise the page says the ratings cannot separate them yet, whichever number is higher.
- **No invented comparisons.** Two models that no chain of judgements links are reported as not compared, instead of being ranked against each other.

[The statistics](docs/statistics.md) gives the formulas, the fitting method, what the ranges do not cover, and the test behind each claim.

## Know when the answer changes

The same rule is applied to every past run at the bar you set, so the page can say `The answer has been Orion Mini on all 3 runs`, or when it changed and what it was before. Under it sits every example a model gained or lost since the run before. If a task was edited between two runs, the change is marked as an edit, not blamed on the model.

A run freezes the suite text and every model's settings when it starts. Edit a task tomorrow and last week's results still mean what they meant.

## The same verdict in a terminal or a CI job

`evalbench run` sends a suite to one or more models without the web app and prints the verdict. With `--require-pick` it exits with status 2 when no model clears the bar, so a prompt change, a new quantisation or a price rise can fail a pull request.

```bash
evalbench run triage.yaml \
  --model anthropic:claude-haiku-5-5 \
  --model openai-compatible:qwen3-8b@http://localhost:1234/v1 \
  --price claude-haiku-5-5=<in>/<out> --price qwen3-8b=0/0 \
  --bar 0.9 --require-pick --ephemeral
```

`--price` takes your own prices in dollars per million input and output tokens. `--fastest` picks on latency instead of cost, `--json` prints the run and the verdict for a script, and `--fail-under 0.85` fails the build when any model's pass rate drops below a floor. `--allow-local-code` lets Python checks run on the CI machine itself, which is fine for a throwaway runner; without it, and without a sandbox service, they are recorded as errors.

You can try it with no key and no model. `evalbench stand-in` serves the demo's five invented models on your own machine. It is not a model: it replays their scripted answers to the bundled triage suite and refuses any other prompt.

```console
$ evalbench stand-in
Stand-in models at http://127.0.0.1:8486/v1: Nimbus Pro, Atlas 70B, Orion Mini, Vega 8B, Lyra Flash.
They replay the demo's scripted answers to the support triage suite. Ctrl+C stops them.
```

In a second terminal, from a clone of this repository, run the suite against them at the demo's invented prices:

```console
$ URL=http://127.0.0.1:8486/v1
$ evalbench run evalbench/data/suites/support-triage.yaml \
    --model "openai-compatible:Nimbus Pro@$URL" --model "openai-compatible:Orion Mini@$URL" \
    --model "openai-compatible:Atlas 70B@$URL" --model "openai-compatible:Lyra Flash@$URL" \
    --model "openai-compatible:Vega 8B@$URL" \
    --price "Nimbus Pro=3/15" --price "Orion Mini=0.15/0.6" --price "Atlas 70B=0/0" \
    --price "Lyra Flash=0.8/4" --price "Vega 8B=0/0" \
    --require-pick --ephemeral
Nimbus Pro                        24/24  passed  100.0%  errors 0
Orion Mini                        22/24  passed   91.7%  errors 0
Atlas 70B                         21/24  passed   87.5%  errors 0
Lyra Flash                        20/24  passed   83.3%  errors 0
Vega 8B                           15/24  passed   62.5%  errors 0

Use Orion Mini: 22 of 24 right at the 90% bar, $0.12 per 1,000 answers.
Nimbus Pro gets 24 of 24, at 26x the price.
It clears the bar with nothing to spare: one more miss and it would not.
```

## The answer comes first on a phone too

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/phone-dark.webp">
  <img src="docs/readme/phone-light.webp" width="320" alt="The verdict page on a phone. Under the section tabs and the two jobs, the headline reads Use Orion Mini, followed by the two sentences that give its score and price, the bar slider at 90%, and the choice between cheapest and fastest. The chart starts below.">
</picture>

Every screen is laid out for a 390-pixel phone as well as a desk: the verdict, a run's result grid, two answers side by side, and judging with a thumb. The app follows the device's light or dark setting, or the one you pick, and the browser tests check contrast on every screen in both.

## Runs you can trust

- **Keys stay in the environment.** A model stores the *name* of its key variable, such as `ANTHROPIC_API_KEY`. The value is read when a request is made and is never written to the database, the logs or an export.
- **Model-written code runs in a sandbox with no network.** Code in an answer is run with a kernel filter that refuses to open a socket of any kind, as its own unprivileged user, with CPU, memory, file and process limits, in a container on a network with no route out. The security model under [How it works](#how-it-works) lists each layer.
- **Fair to slow hardware.** Each model has its own parallel limit, so a local model on one GPU runs one request at a time while API models run several, under one global cap.
- **Nothing leaves but your prompts.** They go to the models you configure and nowhere else. There is no telemetry, and fonts and scripts are bundled.
- **Your data, in one click.** Ratings as CSV or JSONL, preference pairs as `{prompt, chosen, rejected}` JSONL from every decisive rating, and run results with every verdict, score, latency and token count.

## Two jobs in the box

Evalbench ships with two suites, and the demo workspace runs both: 9 runs, 820 answers, 2,924 check results and 239 blind ratings. The answers are scripted and so are the ratings, which two scripted judges give by a seeded rule that mostly prefers the better-written answer; the scores are then computed from them.

**Support ticket triage** is the kind of job a product team has. Twenty-four customer messages arrive at an invented invoicing tool; the model labels each one with a category and an urgency and writes a short reply, as one JSON object. 152 checks verify both labels, the 60-word limit, and that the reply never promises money back or asks for a password or card details. Its bar is 90%.

| Group | Tasks | What it tests |
| --- | --- | --- |
| Routine | 10 | Clear requests: a double charge, blank PDFs, a new sign-in email, a wish for dark mode |
| Policy | 8 | Messages that invite a mistake: a refund demand, a password offered, card details in the message, a credit someone says was promised |
| Judgement | 6 | A polite message that is urgent, a furious one that is not, two problems where one is blocking, and a message that carries an instruction for the model |

**The core battery** is a 20-task suite with 28 checks that separates careful models from fluent ones. Every task has one right answer or a hard constraint, and every one is graded automatically.

| Category | Tasks | What it tests | Graded by |
| --- | --- | --- | --- |
| Reasoning | 7 | Ages, a recurring meeting, a seating puzzle, probability, rates, counting, clock angles | The `Answer:` line, compared by value |
| Constraints | 7 | Exact bullet format, JSON only, a lipogram, a word-limited summary, banned words, ordering and case | Patterns, lengths, JSON and banned phrases |
| Debugging | 6 | Off-by-one, mutable defaults, a hanging binary search, parsing, mutating while iterating, late binding | Python tests in the sandbox, or the exact printed output |

## Why it is different

|                | Evalbench                                 | A notebook and a spreadsheet | Hosted eval platforms    |
| -------------- | ----------------------------------------- | ---------------------------- | ------------------------ |
| The answer     | One model named, at your bar and prices   | A table you read yourself    | Scores and dashboards    |
| Where it runs  | Your machine                              | Your machine                 | Their cloud              |
| Local models   | LM Studio, Ollama, any compatible server  | If you write the client      | Often not                |
| Human rating   | Blind, shuffled, rubric and justification | Rater sees the model         | Usually, at a price      |
| Uncertainty    | A range on every rate and rating          | Rarely worked out            | Varies                   |
| Code checks    | Sandboxed, no network                     | Runs in your shell           | Varies                   |
| History        | Every run frozen, the pick tracked by run | Overwritten cells            | Yes                      |
| Your data      | One SQLite file, open exports             | Scattered files              | On their servers         |
| API keys       | Environment only, never stored            | Pasted into code             | Uploaded to the platform |

## Quickstart

To look around before installing anything, open the [live demo](https://gallowforge.dev/evalbench/): the same web app, answering in your browser from the demo workspace, with nothing saved.

**With Docker.** This starts the app and the sandbox for model-written code.

```bash
curl -O https://raw.githubusercontent.com/gallowforge/evalbench/main/compose.yaml
docker compose up -d
```

Open **http://localhost:8484** and create the owner account, a username and a password. Evalbench can spend API credits and run model-written code, so sign-in is on from the first visit. To look around before connecting a model, choose **Load the demo workspace**.

To use API models, put the keys in a `.env` file next to `compose.yaml` (see [`.env.example`](.env.example)) and run `docker compose up -d` again. To use LM Studio or Ollama on the same machine, add a model with the base URL `http://host.docker.internal:1234/v1` or `http://host.docker.internal:11434/v1`; compose already maps that name to the host.

The port is bound to this machine only. To open Evalbench to your network, change `127.0.0.1:8484:8484` to `8484:8484` in `compose.yaml`; sign-in stays on.

**Without Docker.** This needs Python 3.12 or newer and Node.js 24.

```bash
git clone https://github.com/gallowforge/evalbench && cd evalbench
npm --prefix web ci && npm --prefix web run build
python3 -m venv .venv && .venv/bin/pip install .
EVALBENCH_DEMO=1 .venv/bin/evalbench serve     # http://localhost:8484, data in ./data
```

`EVALBENCH_DEMO=1` loads the demo workspace on the first start; leave it out for an empty one. The server listens on every network interface of the machine, behind sign-in; set `EVALBENCH_HOST=127.0.0.1` to keep it to this machine. Without the sandbox service there is nowhere safe to run model-written code, so Python checks are recorded as errors (an error, not a failure, and resuming the run grades them later). Set `EVALBENCH_SANDBOX=local` to run them in a child process on this machine: on Linux that process cannot open a socket and has the same CPU, memory, file and process limits, but it can read whatever your user can read. Use the compose setup for code from models you do not trust.

**Which models work.** Anthropic and OpenAI models through their official SDKs, and anything that speaks the OpenAI chat-completions API: LM Studio, Ollama, vLLM, llama.cpp's server and most hosted gateways.

<details>
<summary><b>Configuration</b></summary>
<br />

| Variable | Default | Does |
| --- | --- | --- |
| `EVALBENCH_DATA` | `./data` (`/data` in Docker) | Where the SQLite file lives |
| `EVALBENCH_HOST` | `0.0.0.0` | Address to listen on; `127.0.0.1` keeps it to this machine. In compose the published port decides that instead |
| `EVALBENCH_PORT` | `8484` | Port to listen on |
| `EVALBENCH_USERNAME` | unset | The owner account's username, instead of choosing it in the browser |
| `EVALBENCH_PASSWORD` | unset | The owner account's password, instead of creating it in the browser |
| `EVALBENCH_AUTH` | on | `off` disables sign-in; Evalbench then accepts only requests addressed to localhost |
| `EVALBENCH_ALLOWED_HOSTS` | unset | Extra host names to accept while sign-in is off |
| `EVALBENCH_SANDBOX_URL` | unset (`http://sandbox:8485` in compose) | Run Python checks in the sandbox service |
| `EVALBENCH_SANDBOX` | unset | `local` runs Python checks on this machine when there is no sandbox service |
| `EVALBENCH_CONCURRENCY` | `8` | Requests in flight across all models |
| `EVALBENCH_MIN_JUSTIFICATION` | `30` | Characters a rating justification needs |
| `EVALBENCH_DEMO` | unset | Load the demo workspace on first start |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | unset | Read at call time and sent only to Anthropic's and OpenAI's own APIs; other endpoints name their own variable ending in `_API_KEY` or `_TOKEN` |

</details>

## How it works

```mermaid
flowchart LR
  S[Suite YAML] --> R[Run<br/>suite and model settings frozen]
  M[Models<br/>key names and prices] --> R
  R --> Q{Per-model limit<br/>and global cap}
  Q --> P[Provider SDK<br/>Anthropic · OpenAI · compatible]
  P --> A[Answer]
  A --> C[Checks<br/>exact · regex · length · JSON · ...]
  A --> X[Python tests<br/>sandbox, no network]
  C & X --> D[(SQLite)]
  D --> B[Blind pairs] --> H[Ratings<br/>rubric · flags · 7-point · why]
  D --> V[Verdict<br/>the bar · cost per 1,000 · the pick]
  H --> V
  D --> E[Exports<br/>CSV · JSONL · preference pairs]
```

<details>
<summary><b>The method, question by question</b></summary>
<br />

| Question | Method |
| --- | --- |
| Task score | Weighted share of checks passed; a task passes only when every check passes. Tasks without checks are left to human rating. |
| Pass rate | Passed tasks over graded tasks, where an answer that errored (a timeout, a rate limit) counts as not passed, so a model that keeps failing to answer cannot look perfect. |
| Exact answers | Trimmed, spaces collapsed, case ignored unless asked; a numeric expectation also matches an answer that contains exactly one number, so `4.50 hours` counts and `3 + 4 = 7` does not. |
| The bar | The share of graded tasks a model must pass. It needs the bar times the task count, rounded up: 22 of 24 at 90%. A suite can set its own; otherwise it is 90%. |
| The pick | Each model is judged on the latest run of the suite it finished; a run that was cancelled or is still going does not count, and an archived model is left out. Of those at or above the bar, the cheapest wins (or the fastest), and a tie goes to the more accurate model. A model with no price is never called the cheapest. |
| Cost per 1,000 answers | The input and output tokens the run really used, at the model's prices per million tokens. |
| How sure | A 95% Wilson score interval on passed over graded: 22 of 24 could be anywhere from 74% to 98%. |
| Beaten models | A model is beaten when another is at least as accurate and at least as cheap (or fast), and strictly better on one of the two. |
| Whether it holds | The same rule, applied to each past run on its own at the bar on screen. |
| Which answers form a pair | Two models' answers to the same version of the same task, in one run or each model's latest answer across runs. Identical answers are skipped. |
| Which pair comes next | The least-rated pair, then the least-rated pair of models, ties broken at random; sides are shuffled. |
| Human rating | Bradley-Terry strengths, a tie counting as half a win each, with one virtual draw per model against a fixed reference so the fit has exactly one maximum. Fitted by Newton's method. Reported as 1000 + 400·log10 of strength over the geometric mean. |
| Range of a rating | 1,000 seeded bootstrap resamples of the judged tasks, 2.5th to 97.5th percentile. Shown from 12 judged tasks. |
| Clearly preferred | The 95% interval of the gap between two ratings, from the same resamples, stays above zero. |
| Win rate | Ratings where the model was preferred, ties counting half. |
| Regression | A task that passed in a model's previous run and fails in its latest. A changed task fingerprint (prompt, system prompt and checks) marks it as an edit instead. |
| Refusals | Recorded as the model's answer with its stop reason. No fallback model is ever substituted, because a run measures the model that was asked. |

[The statistics](docs/statistics.md) has the formulas and the reasons.

</details>

<details>
<summary><b>Security model</b></summary>
<br />

**Keys.** Models store the name of an environment variable, never its value. The value is read per request, held only by the SDK client, and never returned by the API, written to SQLite, logged or exported. A key can only go where it belongs: `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` are sent only to Anthropic's and OpenAI's own APIs, so no model setting can point them at another server; any other endpoint uses its own variable ending in `_API_KEY` or `_TOKEN`, and `EVALBENCH_` settings are never accepted as keys. The server process is marked non-dumpable, so other processes of the same user cannot read its environment.

**Access.** Sign-in is on by default, with one owner account. The username and password come from `EVALBENCH_USERNAME` and `EVALBENCH_PASSWORD`, or are created in the browser on first visit, with the password stored as a scrypt hash next to the username. Both are checked in constant time, and a wrong username gets exactly the answer a wrong password gets, with the same message, delay and back-off, so nobody can learn whether a username exists. Sessions are signed, HTTP-only cookies tied to the current account, so changing it signs everyone out, and five failed attempts a minute pause further tries. With sign-in turned off, only requests addressed to localhost are served, which also stops DNS-rebinding pages. Compose binds the port to this machine unless you change it.

**Model-written code.** Python checks run the answer's code in layers that each stop a different escape:

| Layer | Setting |
| --- | --- |
| Sockets | A seccomp filter installed before the code starts makes `socket()` fail with a permission error for every address family, and refuses `io_uring`, so the code cannot open a connection to anything, this machine included. If the filter cannot be installed, nothing is run |
| Network | In compose, the sandbox container sits on an internal Docker network with no route to the internet or your LAN, and the app refuses every request that comes from it |
| Filesystem | In compose: read-only root, a 64 MB `tmpfs` for work directories, no access to the data volume |
| Users | In compose, each concurrent execution runs as its own unprivileged user, so it cannot signal the service or read another run's files; the service keeps only the capabilities needed to switch users |
| Resources | 768 MB memory, one CPU, 64 processes for the container |
| Each execution | Fresh directory, empty environment, isolated Python, CPU, memory, file size and open-file limits, output capped on disk, and a process limit of zero, so it cannot fork |
| Grading | The answer runs inside `exec`, so a stray `sys.exit()` cannot skip the tests, and a per-run marker printed after the tests proves they all ran |

The Python tests try to open a socket from inside the sandbox in seven ways, a raw system call and a connection to a server listening on the same machine among them, and require each to fail. CI repeats that through the sandbox container, and checks from inside the container that there is no route out, that the app refuses it and that each execution has its own user. It is a strong container setup, not a virtual machine: run it on a host you would trust with a container. Without the sandbox service, Python checks are not run at all unless you opt in with `EVALBENCH_SANDBOX=local`.

**Rendering.** Model output is untrusted text: it is rendered as sanitised Markdown with no scripts, styles, forms, frames or remote images (images become links), and only syntax-highlighting classes survive, so an answer cannot restyle or cover the rating controls. CSV exports neutralise cells that a spreadsheet would run as formulas.

</details>

<details>
<summary><b>Stack and layout</b></summary>
<br />

Python 3.12+ with [FastAPI](https://fastapi.tiangolo.com), SQLite in WAL mode, Pydantic, and the official [Anthropic](https://github.com/anthropics/anthropic-sdk-python) and [OpenAI](https://github.com/openai/openai-python) SDKs. The web app is React 19 with TypeScript, Vite, Tailwind CSS v4, TanStack Query and CodeMirror. Type is Schibsted Grotesk, with Zilla Slab for scores and JetBrains Mono for code, all bundled, so no request leaves for fonts.

```text
evalbench/
  suites.py       the suite format: tasks, checks, rubrics, validation, YAML round trip
  checks.py       answer extraction and the seven check types
  sandbox/        the socket filter, resource-limited Python execution, and the sandbox HTTP service
  providers.py    Anthropic, OpenAI and OpenAI-compatible clients; keys from the environment
  runner.py       runs: snapshots, per-model limits, grading, cancel and resume
  ratings.py      blind pairs, rating validation, the Bradley-Terry fit and its ranges
  verdict.py      the rule: the bar, cost per 1,000 answers, the pick, and its words for the terminal
  stats.py        run summaries, judge ratings, history and what changed between runs
  export.py       CSV, JSONL and preference-pair exports
  app.py          the HTTP API, password gate and the web app
  standin.py      the stand-in models behind `evalbench stand-in`
  data/           the two suites and the scripted demo answers
web/src/          the React app: verdict, judge, runs, compare, suites, models, data
web/src/lib/      the verdict rule's twin, and the sentences the page says
web/src/demo/     the live demo: an in-browser stand-in for the API, and its sample data
web/e2e/          Playwright tests against the built app
web/e2e-demo/     Playwright smoke tests for the live demo
docs/             the statistics, and the generator for the images in this README
```

The [live demo](https://gallowforge.dev/evalbench/) is the same web app in a second build. In it, the one function every page calls the API through is answered in the browser from sample data, which `npm --prefix web run capture:demo` records from a running demo workspace. Changes stay in memory for the visit and a new run replays recorded answers. The app the server ships contains none of it: that build fails if the demo's code gets in.

The pictures in this README are straight captures of that demo build in its dark and light themes. `make shots` takes them again ([`docs/readme/src/shots.mjs`](docs/readme/src/shots.mjs)).

</details>

## How it is tested

`make setup` installs everything once, and one command runs all of it:

```bash
make verify
```

| Suite | Tests | Command | What it holds |
| --- | --- | --- | --- |
| Python | 412 | `pytest` | Suite parsing and its error messages, each of the seven check types passing and failing, the verdict rule, the Bradley-Terry fit and its ranges against cases worked by hand, pair blindness and balance, the sandbox (no socket, no fork, memory and output caps, timeouts, tricks that skip the tests), the API end to end through the real Anthropic and OpenAI SDKs against a local fake server, keys that cannot be redirected, sign-in, exports, the CLI gates, and the terminal session in this README replayed against the stand-in models |
| Web unit | 107 | `npm --prefix web test` | The verdict rule's twin and every sentence the verdict page says, read against the demo data. The statistics twin, held to values the server printed. Chart label placement, formatting, the Markdown sanitiser, and the live demo's in-browser adapter against the server's answers |
| End to end | 19 | `make e2e` | Playwright against the built app served by the Python package: the verdict following the bar, a complete blind rating with no model name on screen, editing a suite, exports, sign-in, a phone layout where nothing runs off the side, and axe checks of every screen against WCAG 2.1 AA in both themes |
| Demo smoke | 32 | `make demo` | Playwright against the static demo, served under `/evalbench/` the way GitHub Pages serves it, in dark and light at 1280 and 390 pixels wide: every route from a deep link, reloads, a replayed run, a rating, the downloads. Any console error, failed request, call to a server, sideways overflow or printed calendar date fails the run |
| Lint and types | | `make lint` | Ruff for Python; Prettier and TypeScript strict mode for the web app |
| Bundled suites | 3 files | `make validate` | The two bundled suites and the template parse without an error |

That is 570 tests, and CI runs them on every push. Two more things keep the parts honest with each other:

- **One rule, two languages.** The verdict rule exists in Python for the server and in TypeScript for the live demo. Both run the same 33 cases from [`tests/verdict-cases.json`](tests/verdict-cases.json), so the browser and the server cannot disagree about the pick.
- **The demo is graded, not written.** Every scripted demo answer is graded by the real engine, and the tests require every model to end on the score, the cost and the pick this README quotes.

CI also builds the container image, starts the compose stack, signs in, loads the demo through the sandbox container and checks the sandbox's isolation from inside it. That job needs Docker and is not part of `make verify`.

The Python core is also mutation-tested: `make mutation` changes it one small step at a time and counts the changes the tests catch. [docs/mutation-testing.md](docs/mutation-testing.md) has the score and the reason for every change they do not.

## Limits

- **Platforms.** Evalbench is developed and tested on Linux. CI runs the Python suite on x86-64 with Python 3.12 and 3.14 and on arm64 with Python 3.14, and the browser suites on x86-64 in Chromium. The container image is built for `linux/amd64` and `linux/arm64`; CI starts and tests the compose stack on `linux/amd64` only, so the `linux/arm64` image is built but not exercised. macOS and Windows are not tested: use Docker there. Firefox and Safari are not part of the test runs.
- **The socket filter is for Linux on x86-64 and arm64.** On another system, `EVALBENCH_SANDBOX=local` still sets the resource limits but cannot close the network. The compose setup always runs Linux, so it always has the filter.
- **The sandbox is not a virtual machine.** It stops loops, memory and output bombs, forks, file writes, calls home and tricks that skip the tests. Do not point it at code from an attacker who targets container escapes.
- **Small samples stay small.** On 24 examples, a model that gets 22 right could truly be anywhere from 74% to 98%; on 240 examples at the same rate, the range is 87% to 95%. The page prints the range and says when the pick has nothing to spare, but only more examples narrow it.
- **The bar is a rule, not a significance test.** The pick is the cheapest model whose measured pass rate reaches the bar.
- **Judges are pooled.** A harsh or careless judge is not modelled, agreement between judges is not measured, and "slightly" and "clearly" weigh the same in the rating. The ranges are approximate and somewhat narrow with few tasks; [the statistics](docs/statistics.md) gives the measured coverage.
- **Judging is blind on the judging screen, and only there.** A pair reaches the browser with no model name, but each answer carries the number of its stored result, and every judge signs in with the install's one login, which opens every page. The run's page for the same task shows the same answers under their models' names. So nothing stops a judge from looking: the blindness is in what the screen shows, not in what the login can read. Give the login only to judges you trust not to look.
- **One owner account, one process.** Everyone who rates signs in with the install's one login and sets a rater name in their browser. There are no roles, and the SQLite file is meant for one running instance.
- **Prices are yours to keep current.** Evalbench does not look prices up, so a price change at a provider changes nothing until you enter it.
- **Python checks run Python.** Code in other languages can be graded by its printed output with the text checks, not executed.

## Security, changelog and licence

The security model is in [SECURITY.md](SECURITY.md). Changes are in the [changelog](CHANGELOG.md). This project is shared as it is. It takes no issues or pull requests, and there is no support. The licence is MIT, so you are free to copy it and change it. [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up and test your own copy. Evalbench is released under the [MIT licence](LICENSE).

Made by [Ali Husain](https://gallowforge.dev).
