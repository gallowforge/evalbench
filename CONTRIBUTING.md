# Contributing to Evalbench

Evalbench names the cheapest model that is good enough for your own job, and shows the proof.

Bug reports, fixes and pull requests are welcome. So are new check types, clearer error messages, support for another platform or browser, and anything that makes a number on the verdict page easier to check by hand. For a change that adds a feature or moves a number the verdict uses, open an issue first, so the rule is agreed before the code is written.

Some things Evalbench will not take, because the README promises the opposite:

- storing the value of an API key, or sending a key anywhere but its own provider;
- looking a price up, or calling a model with no price the cheapest;
- substituting another model when the one that was asked refuses or fails;
- telemetry, or fonts and scripts loaded from another server;
- running model-written code outside the sandbox without the user opting in;
- a model's name on the judging screen.

## What you need

- Linux on x86-64 or arm64. macOS and Windows are not tested; use Docker there.
- Python 3.12 or newer. CI runs 3.12 and 3.14.
- Node.js 24 or newer, with npm. CI runs 24.
- `make` and `git`.
- Docker only for the container image and the compose stack. No test in `make verify` needs it.

No test needs root, an API key or a model. The end-to-end tests download Chromium once, during `make setup`.

## Your first change

```bash
git clone https://github.com/gallowforge/evalbench && cd evalbench
make setup      # .venv with the package and its dev tools, the web app's packages, Chromium for Playwright
make verify     # everything CI runs except the Docker job
```

`make verify` ends with `All checks passed.` On a small machine, `make verify PWFLAGS=--workers=2` keeps the browser tests to two at a time.

Then run the tool once, with no key and no model. `evalbench stand-in` serves the demo's five invented models on your own machine:

```bash
.venv/bin/evalbench stand-in
```

In a second terminal, from the same folder, run the triage suite against them:

```bash
URL=http://127.0.0.1:8486/v1
.venv/bin/evalbench run evalbench/data/suites/support-triage.yaml \
  --model "openai-compatible:Nimbus Pro@$URL" --model "openai-compatible:Orion Mini@$URL" \
  --model "openai-compatible:Atlas 70B@$URL" --model "openai-compatible:Lyra Flash@$URL" \
  --model "openai-compatible:Vega 8B@$URL" \
  --price "Nimbus Pro=3/15" --price "Orion Mini=0.15/0.6" --price "Atlas 70B=0/0" \
  --price "Lyra Flash=0.8/4" --price "Vega 8B=0/0" \
  --require-pick --ephemeral
```

It prints one line per model and then the verdict: `Use Orion Mini: 22 of 24 right at the 90% bar, $0.12 per 1,000 answers.`

To see the web app, build it and start the server with the demo workspace. It asks you to create the owner account on the first visit, and keeps its data in `./data`:

```bash
npm --prefix web run build
EVALBENCH_DEMO=1 EVALBENCH_HOST=127.0.0.1 .venv/bin/evalbench serve     # http://localhost:8484
```

If the port is taken, add `EVALBENCH_PORT=8494`.

While you work on the web app, `npm --prefix web run dev:demo` serves it with hot reload and answers every API call in the browser from the demo's sample data, so it needs no server.

## Where things are

```text
evalbench/          the Python package: the suite format, checks, runs, ratings, the verdict, the API
evalbench/sandbox/  the socket filter and the service that runs model-written code
evalbench/data/     the two bundled suites and the scripted demo answers
tests/              the Python tests, and verdict-cases.json, which the web tests run too
web/src/            the React app
web/src/lib/        the verdict rule's twin in TypeScript, and the sentences the page says
web/src/demo/       the live demo: an in-browser stand-in for the API, and its sample data
web/e2e/            Playwright tests against the built app
web/e2e-demo/       Playwright smoke tests for the static demo
docs/               the statistics, the mutation testing results, and the generator for the README's images
examples/           a suite template that uses every field and every check type
```

The README's "Stack and layout" lists the Python modules one by one.

## The tests

| Suite | Command | Needs |
| --- | --- | --- |
| Python | `.venv/bin/pytest` | Nothing else. `tests/test_sandbox.py` runs model-style code in a child process with the socket filter, on Linux |
| Web unit | `npm --prefix web test` | Nothing else |
| End to end | `make e2e` | Chromium from `make setup`. Builds the web app and serves it with the Python package on a local port |
| Demo smoke | `make demo` | Chromium. Builds the static demo and serves it locally |
| Lint and types | `make lint` | Nothing else |
| Bundled suites | `make validate` | Nothing else |
| Mutation | `make mutation` | Linux with bubblewrap, and patience: see below |
| The sandbox of the mutation run | `make sandbox` | Linux with bubblewrap; without it there is nothing to test |

One file or one test: `.venv/bin/pytest tests/test_checks.py`, `.venv/bin/pytest -k wilson`, `npm --prefix web test -- verdict`.

The Python tests use no network. The API tests talk to the real Anthropic and OpenAI SDKs against a fake server inside the test process, and the terminal session above is replayed against the stand-in models. Nothing calls a paid API.

Two rules hold the parts together, and a change that touches either side must keep both:

- The verdict rule exists in Python (`evalbench/verdict.py`) and in TypeScript (`web/src/lib/`). Both run the cases in `tests/verdict-cases.json`. Change the rule in both, and add the case there.
- The live demo's sample data is recorded from a running demo workspace with `npm --prefix web run capture:demo`. If a change moves a number in the demo, record it again, and take the README's pictures again with `make shots`.

### Mutation testing

`make mutation` changes the Python core one small step at a time and runs the tests against each change; a change no test notices is a gap. It covers the modules that decide a result, not the server or the sandbox. [docs/mutation-testing.md](docs/mutation-testing.md) has the scope, the current score and the reason for every mutant left alive.

```bash
make mutation                              # one worker for every core
make mutation MUTFLAGS=--max-children=3    # three at a time
```

It prints the score for each module and writes `.mutation/tree/mutants/report.txt`, with the change behind every mutant that was not caught, and it fails when the score is under the bar in the `Makefile`. A full run takes about a quarter of an hour on a desktop machine; a run that is stopped carries on where it left off. It is not part of `make verify` or of CI on a push: a workflow runs it once a week and on request.

**A changed step can delete files.** The run executes code that nobody has read, with your rights. So it happens in a sandbox, [scripts/mutation-sandbox.sh](scripts/mutation-sandbox.sh): the file system is read-only, `/tmp` and every home folder are private and empty, there is no network, and the one folder it can change is a copy of the clone in `.mutation/tree/`. That needs Linux with bubblewrap installed. Where there is no sandbox, macOS included, `make mutation` refuses to start; run the `mutation` workflow in your fork instead. Do not run mutmut without the sandbox.

If your change adds a survivor, write the test that catches it, or add it to the table in the doc with the reason it cannot be caught.

## What CI runs

Every push and pull request runs three jobs ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

- **Python**, on x86-64 with Python 3.12 and 3.14 and on arm64 with 3.14: `ruff check evalbench tests`, `pytest`, and `evalbench validate` on the bundled suites and the template.
- **Web app and end-to-end**, with Node.js 24: Prettier, the TypeScript check, the unit tests, the build, Playwright against the built app, the static demo's build and its smoke tests.
- **Docker image and compose stack**: builds the image, starts the stack, signs in, loads the demo through the sandbox container and checks the sandbox's isolation from inside it.

`make verify` is the first two. The third needs Docker and runs only in CI.

## Before a change is merged

- **A test that fails without it.** A fix comes with the test that would have caught the bug. A new rule or message comes with a case worked by hand.
- **`make verify` passes.**
- **The words are still true.** The README, [docs/statistics.md](docs/statistics.md) and the comments in [`examples/suite-template.yaml`](examples/suite-template.yaml) describe what the code does. If you change what it does, change them in the same pull request. The README's test table states how many tests each suite holds: update it when you add one.
- **A line in [CHANGELOG.md](CHANGELOG.md)**, under `Unreleased` at the top, saying what changed for someone who uses Evalbench. Add the heading if it is not there.
- **Formatting.** Ruff for Python (`.venv/bin/ruff check --fix evalbench tests`), Prettier for the web app (`npm --prefix web run format`).

Keep a pull request to one change. Commit messages here are plain sentences that say what is now true, such as `Model-written code cannot open a socket`.

## Bugs and security

Report a bug as a [GitHub issue](https://github.com/gallowforge/evalbench/issues) with the version (`evalbench --version`), how you run it (Docker or not, the operating system), what you did, what you expected and what happened. A suite file or an answer that shows the problem helps most; remove anything private from it first.

Do not open an issue for a vulnerability. [SECURITY.md](SECURITY.md) says how to report one and what counts.

## Licence

Evalbench is released under the [MIT licence](LICENSE). By contributing, you agree that your contribution is released under the same licence.
