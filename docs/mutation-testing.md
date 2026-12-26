# Mutation testing

Mutation testing changes the code one small step at a time (a `<` becomes `<=`, a `+` becomes a `-`, a string becomes another string) and runs the tests against each changed copy, which is called a mutant. A mutant that makes a test fail is caught; one that passes every test shows something the tests do not check.

This page says what is mutated, how to run it, what the score is, and why each mutant that is still alive was left alone.

## What is run

```bash
make mutation
```

The tool is [mutmut](https://github.com/boxed/mutmut) 3.10.0, pinned in the `dev` extra, so `make setup` installs it. Its settings are in `[tool.mutmut]` in [`pyproject.toml`](../pyproject.toml). `make mutation` runs it and then [`tests/mutation_report.py`](../tests/mutation_report.py), which prints the table below and writes `mutants/report.txt`, which the sandbox leaves in `.mutation/tree/`, with the change behind every mutant that was not caught. `make mutation MUTFLAGS=--max-children=3` limits it to three at a time. A full run takes about a quarter of an hour on a desktop machine.

**What keeps a mutant in bounds.** A mutant is code that nobody has read, running with your rights: a step that deletes a folder of its own can become one that deletes `/tmp`. [`scripts/mutation-sandbox.sh`](../scripts/mutation-sandbox.sh) runs mutmut in a bubblewrap sandbox. The file system is read-only there, except for `.mutation/tree/`, a copy of the clone that stands in the clone's place. `/tmp`, `/var/tmp`, `/run` and every home folder are private and start empty. There is no network, no process but its own, and none of your environment variables but `PATH` and `TERM`. Without such a sandbox, on macOS included, `make mutation` refuses to start. On GitHub it runs directly, because the machine is thrown away afterwards. [`scripts/mutation-sandbox-test.sh`](../scripts/mutation-sandbox-test.sh) plants a step that deletes `/tmp`, the home folder, the folder above the clone and the clone, and checks that all four survive.

**What is mutated.** The modules that decide a result:

| Module | What it decides |
| --- | --- |
| `suites.py` | Whether a suite is valid, what the error says, and the YAML it is written back as |
| `checks.py` | Which part of an answer is graded, and each check's verdict and reason |
| `verdict.py` | The bar, the range of a pass rate, the cost, the pick, and the words for the terminal |
| `ratings.py` | Which pair a judge sees, what a rating may contain, the Bradley-Terry fit and its ranges |
| `stats.py` | Run summaries, the scoreboard, and what changed between two runs |
| `export.py` | Every field of the CSV and JSONL exports |
| `store.py` | What a model or a suite may be saved as |
| `auth.py` | Sign-in, sessions and the back-off after failed attempts |
| `config.py` | What each environment variable sets |

**What is not.** `app.py`, `cli.py` and `__main__.py` wire these modules to HTTP and to the terminal, and `db.py` is the schema and a few query helpers. `providers.py` and `runner.py` talk to model APIs and are tested against a fake server, not unit by unit. `demo.py` and `standin.py` replay scripted data. `sandbox/` is the one part where a surviving mutant would matter and a mutation run cannot judge it: its tests install a kernel filter and resource limits in child processes, and a mutant there fails by hanging or by being killed, not by a wrong value. It has its own tests, and CI checks it again from inside the container.

**Which tests run.** Every Python test except `tests/test_sandbox.py`, which tests the sandbox and nothing that is mutated. The tests that grade a Python check still run the answer's code in a child process on the machine, with the socket filter. Nothing needs root, Docker or the network. A mutant may run five times as long as its tests take unmutated, plus 25 seconds; after that it is stopped and counts as caught, which is what an endless loop deserves.

## The result

The score is mutants caught over mutants generated. A mutant that no test reaches counts against the score like one that survived.

| | Generated | Killed | Timed out | Survived | No test reaches it | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First run, 170 tests | 5,300 | 3,684 | 1 | 1,586 | 29 | 69.5% |
| Last full run, 411 tests | 5,334 | 5,137 | 3 | 194 | 0 | 96.4% |

The last full run was made just before release 2.1.1, which added one test and changed one line of `ratings.py`; the suite now has 412 tests.

By module, in the last full run:

| Module | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| `auth.py` | 206 | 200 | 0 | 6 | 97.1% |
| `checks.py` | 620 | 607 | 0 | 13 | 97.9% |
| `config.py` | 182 | 178 | 0 | 4 | 97.8% |
| `export.py` | 538 | 517 | 0 | 21 | 96.1% |
| `ratings.py` | 1,215 | 1,172 | 3 | 40 | 96.7% |
| `stats.py` | 802 | 768 | 0 | 34 | 95.8% |
| `store.py` | 562 | 529 | 0 | 33 | 94.1% |
| `suites.py` | 228 | 207 | 0 | 21 | 90.8% |
| `verdict.py` | 981 | 959 | 0 | 22 | 97.8% |

The first run was made on the suite as it stood, with two changes that alter no assertion: `tests/conftest.py` reads the bundled suite when a test first asks for it instead of on import, which mutmut needs, and the tests that use the demo workspace share one loaded copy.

**What the first run found.** The verdict rule, the fit and the check types were already held to cases worked by hand. The gaps were around them: no test read an export field by field, the scoreboard and the run pages were only reached through the API tests, most error messages were matched by a word or not at all, and the stores and the settings had no tests of their own. The suite has grown by 242 tests since. The new tests of the exports, the run pages and the scoreboard compare whole records from a workspace small enough to check by hand ([`tests/workspace.py`](../tests/workspace.py)).

One surviving mutant was a real fault. An `Answer:` line with the answer in bold, such as `Answer: **Monday**`, was read as `Monday**`, and an `exact` check failed a right answer. It is fixed, and the [changelog](../CHANGELOG.md) has the details.

## The 194 that are left

Each one was read. None changes what Evalbench does; they fall into eight groups.

| Group | Mutants | Why the tests cannot tell them apart |
| --- | ---: | --- |
| SQL in another letter case | 88 | `SELECT id FROM models` becomes `select id from models` or `SELECT ID FROM MODELS`. SQLite reads keywords, table names and column names in any case, so the query is the same query |
| An argument that means the same | 31 | `ensure_ascii=None` for `False`, `"UTF-8"` for `"utf-8"`, a JSON-mode dump of a model whose fields are already plain text and numbers, an empty CSV cell written from `None` instead of `""`, the objective left to its default of cost, a fraction split at its last slash instead of its first when either way two slashes are not a number |
| A default or a guard that is never reached | 23 | The fallback of a `.get()` on a key that is always there, the message for a validation error that has no message, a division guarded against a model with no games when every rated model has one, an environment default replaced by a word that is not among the accepted ones either, a rater name that only has to be nobody's |
| Arithmetic inside the rounding | 22 | `<` for `<=` where no float lands on the boundary, the two branches of the logistic helpers, which are one function written twice to avoid overflow, loops in the linear solver that add a zero, a constant added to both sides of a comparison, a YAML line width of 1,001 for 1,000 |
| Work that is done twice | 20 | `dump_suite` puts `id` and `title` first and then filters them out of the rest, and drops a default rubric that `exclude_defaults` has already dropped. The verdict keeps a model's `base_url` and `archived` flag that no line of the page reads |
| Session internals | 4 | The session fingerprint is cut to 17 characters instead of 16, or built with another filler: it only has to equal itself the next time it is computed. A token is split at its last dot instead of its first, and a token that passes has one dot |
| Speed only | 4 | The bootstrap gives each refit the full fit as a first guess. Without it every refit reaches the same maximum in more steps |
| Order kept | 2 | The count of ratings per pair goes up by 2 instead of 1. Only which pair has fewer is read |

The three that timed out are endless loops (two in the fit's step halving, one in the union-find behind `groups`), which is the right way for them to be caught.

The largest group in the fit is the test `size < tolerance` and the slack around it. Reading those showed one more fault: when one model had won about 8,000 judgements against another and lost none, the last steps were rounding noise of a few `1e-10`, just above the tolerance, and a fit that had reached its maximum was returned as not converged. The fit now recognises that, and the [changelog](../CHANGELOG.md) has the details.

## The weekly run

[`.github/workflows/mutation.yml`](../.github/workflows/mutation.yml) runs `make mutation` every Monday and when it is started by hand, and keeps `mutants/report.txt` as an artifact. It is not part of CI on a push. It fails when the score is under 95%, the bar set as `MUTATION_MIN` in the [`Makefile`](../Makefile): a little under today's score, so a change that adds code without tests for it shows up within a week.

A new survivor is either a missing test or a ninth group for the table above. Write the test, or add the line that says why not.
