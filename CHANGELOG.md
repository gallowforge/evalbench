# Changelog

## 2.1.2

- **`make mutation` runs only in a sandbox.** This concerns only people who run `make mutation` in a clone; using Evalbench was never affected. That command runs the tests against the code with one step changed at a time, and in 2.1.1 nothing kept a changed step from deleting or overwriting files outside the tests. No such change is known in this project; in another one, Verbatim, a run deleted everything its user had in `/tmp`. The run now sees a read-only file system, a private `/tmp` and home folder and no network, and can change only a copy of the clone. It needs Linux with bubblewrap. Without a sandbox, on macOS included, it refuses to start and says why.

## 2.1.1

- An `Answer:` line whose answer is in bold or italics is read without the marks. `Answer: **Monday**`, `**Answer: Monday**` and `Answer: *Monday*` were read as `Monday**`, `Monday**` and `Monday*`, so an `exact` check failed a right answer with `expected "Monday", got "Monday**"`. A number passed anyway, because a lone number is compared by value. `**Answer:** Monday` was already read correctly, and an answer that starts with an underscore or an asterisk of its own, such as `Answer: __init__`, now keeps it.
- The Bradley-Terry fit marks itself as converged when it has reached its maximum, also when one model has won thousands of judgements and lost none. From 7,991 wins to 0, rounding could keep the last steps just above the fit's tolerance, so its `converged` flag was false although the ratings were right. No page and no API response carries that flag. The fit now also stops when a step under 1e-6 is no smaller than the one before. The server and the demo changed together, and a record that converged before keeps its rating to within a millionth of a point.
- Fitting ratings without the prior (`fit(prior=0)`) no longer crashes on some records in which models never lost. Their strengths have no maximum and could run past what a float can hold; the fit now reports `converged` as false with finite numbers, as its documentation says. Evalbench itself always fits with the prior, so no page was affected.
- The Python core is mutation-tested. `make mutation` changes the modules that decide a result, one small step at a time, and runs the tests against every change; [docs/mutation-testing.md](docs/mutation-testing.md) has the scope, the score and the reason for every change the tests do not catch. A workflow runs it once a week and on request, and fails if the score drops.
- The Python suite grew from 170 tests to 412, written against the changes the first mutation run let through: the exports record by record, the run pages and the scoreboard, the model and suite stores, the settings, sign-in, the wording of every error a suite or a rating can produce, and the fit's edge cases worked by hand.
- [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up a clone, what each test suite needs, what CI runs and what a change needs before it is merged.
- The README counts the tests that run now: 570 in CI (412 Python, 107 web unit, 19 end-to-end and 32 demo smoke).

## 2.1.0

- The judges' ranges now come from resampling whole tasks. Ratings of one task rise and fall together, so resampling single ratings, as every version up to 2.0.1 did, gave ranges that were too narrow. A range is a 95% interval from 1,000 seeded resamples of the judged tasks (it was 200 resamples of ratings), and none is shown until 12 tasks have been judged.
- "Judges clearly prefer A to B" has a proper test: the 95% interval of the gap between the two ratings must stay above zero. Comparing the two models' own ranges, as before, could call a clear lead noise, because both ratings move together from resample to resample. The sentence for a lead that is not clear now says the gap is within the noise.
- The Bradley-Terry fit converges. It is fitted by Newton's method to a tolerance of 1e-10 in a handful of steps; the earlier iteration stopped at a fixed number of steps, up to 0.2 rating points short on the demo data. A fit that does not converge is reported as such instead of being shown.
- Models that no chain of judgements links are found and reported as not compared, instead of being ranked against each other on the strength of the prior alone.
- Model-written code cannot open a socket. Before the code starts, a seccomp filter makes `socket()` fail for every address family and refuses `io_uring`, on Linux x86-64 and arm64. Until now the only thing between that code and the network was the sandbox container's internal network, so `EVALBENCH_SANDBOX=local` ran it with this machine's network. If the filter cannot be installed, nothing is run.
- A new page, [docs/statistics.md](docs/statistics.md), gives the formulas, the fitting method, what the ranges do not cover, a coverage simulation, and the test behind each claim.
- The judging screen's hand-drawn ring closes on itself and circles the chosen verdict only. In Chromium it was drawn about three quarters of the way round and crossed the key hint under the label.
- On screens between 1024 and 1280 pixels wide the head-to-head grid sits under the ratings at full width. Beside them it was cut off at its last column.
- `make verify` runs everything CI runs except the Docker job: lint, types, both unit suites, the bundled suites, the end-to-end tests and the demo smoke tests. `make setup` prepares a fresh clone.
- CI runs the Python suite on arm64 as well as x86-64, and its Docker job checks that code in the sandbox cannot open a socket. The workflows use the current major versions of their actions.
- The README is rebuilt: what it is in one sentence, straight captures of the running demo in place of the composed pictures, how it is tested with a command per suite, and a Limits section that says which platforms are tested and which are not. `make shots` takes the pictures again.
- Dependencies: DOMPurify 3.5.2 and Vite 8.4.5, which clears the one advisory `npm audit` reported.
- `evalbench stand-in` serves the demo's five invented models on your own machine, so `evalbench run` can be tried with no key and no model. It is not a model: it replays their scripted answers to the bundled triage suite, with the token counts the demo records, and refuses any other prompt or model name. The README's terminal session was made with a server of this kind that the package did not ship; now the README says how to redo it, and a test replays the session and holds the README to what is printed.
- The demo says that its judges are scripted. Its 239 ratings come from two scripted judges, not from people, and the README, the demo's standing note, the first-visit card and the settings page now say so. Before, only the answers were called scripted. The note says the data is scripted on a phone as well.
- No screen prints a calendar date. The verdict page's last line and the history chart's tooltip gave the day of a run, so the README's first picture carried a date; both now say how long ago it was, like every other screen. The date formatter is gone from the app, the demo smoke tests fail on a printed date, and `make shots` refuses to take a picture of one. The verdict and phone pictures were taken again.
- The coverage simulation behind [docs/statistics.md](docs/statistics.md) makes its intervals with the product's 1,000 resamples. It used 400, so its table did not measure the intervals the product shows. The table is from the new run: with whole tasks resampled, coverage goes from 80.3% at 4 judged tasks to 93.2% at 48.
- The limit of blind judging is stated in the README's Limits and in the statistics page: a pair carries the number of each answer's stored result, and every judge shares the one login, which opens the run's pages, so the blindness is in what the judging screen shows and is not enforced. The README said the server sends a pair as two answers and nothing else; it sends those numbers too.
- The README counts the tests that run now: 326 in CI (170 Python, 105 web unit, 19 end-to-end and 32 demo smoke).

## 2.0.1

- Text is no longer cut short in four places that had room to show it. On a wide screen the Models page shows each endpoint whole, where `https://api.example.com/v1` used to lose its last characters to an ellipsis. A JSON answer shown in its fields gives a field name room for 24 characters instead of 14, so the core battery's `population_millions` is no longer `population_m…`. The task list of a suite and the reveal at the end of a judging queue give the task id a wider column, so `j04-embedded-instruction` fits. In each of those places, text that is still too long carries the whole of it as a tooltip.
- The demo workspace's two local models sit at `192.0.2.40`, an address reserved for documentation, instead of a private one. The sample data behind the live demo was captured again from that seed: every answer, check result, rating, date and verdict is the same, byte for byte, and only the address differs.

## 2.0.0

Evalbench now answers one question: which model should do this job? It names the cheapest model that is good enough, and shows the proof.

- The home page is the verdict. It opens on one sentence, such as "Use Orion Mini.", with the reasons under it: every model as a dot on accuracy against cost, the bar as a line you can drag, who clears it and who falls short, what to know before you ship, the misses example by example, what the blind judges say, and whether the answer held on earlier runs. When nothing clears the bar it says "No model is good enough yet." and names the closest one. The overview and the scoreboard are gone; old scoreboard links land on the matching verdict.
- A suite sets its bar, the share of examples a model must get right (`bar: 0.9` by default), and a model can carry a price in dollars per million tokens in and out. The pick is the cheapest model that clears the bar, or the fastest if you ask. A model with no price is never called the cheapest.
- Every pick comes with its caveats: how many examples it has to spare, the range its true pass rate could lie in on a sample this size, and what a million answers would cost next to the most accurate model.
- `evalbench run` prints the same verdict in the terminal and takes `--price`, `--bar` and `--fastest`. `--require-pick` exits non-zero when no model clears the bar, so a build can fail on it. `/api/verdict/{suite}` serves it as JSON.
- Text checks can grade one field of a JSON answer: `exact`, `contains`, `not_contains`, `regex` and `length` take a `field` (a dotted path such as `customer.name`), so a job that returns a category, an urgency and a reply is graded label by label. An answer that is one flat JSON object is shown as its fields on the task page and while judging.
- The demo holds two jobs with different answers at the same bar: support ticket triage for an invented invoicing tool, five models over three runs, and the core battery. Nine runs, 820 answers and 239 blind ratings in all. The static demo computes the verdict in the browser with a twin of the server's rule, and both are held to the same 33 shared cases.
- Every page follows the home page: runs, a run, two answers side by side, judging, suites, a suite, models, data and settings are ruled sheets with one left edge instead of stacks of cards. The new run dialog offers the job that was run last, the first visit explains the three steps and offers the demo workspace, and failure text and small counts meet AA contrast in both themes.
- Databases from before prices and bars are upgraded in place. Suites written for 1.x run unchanged.
- The README is rewritten around the verdict with a new set of pictures, and the starter suite shows a bar and a field check.
- Only finished work counts. A model is judged on the latest run it finished: a run that was cancelled or is still going does not move the verdict, so three right out of three so far is never mistaken for a result. An archived model leaves the verdict, and its runs stay on the runs page.
- The names on the verdict chart are placed, not just printed. Each one sits beside its own dot and moves only when it has to: never across the bar, over a dot, the scale or another name, next to a dot it does not belong to, or off the edge of the drawing. That holds at every bar position on a 360-pixel phone as well as a wide screen.
- The README counts the tests that run now: 291 in CI (142 Python, 19 end-to-end, 98 web unit and 32 demo smoke).

## 1.3.0

- A live demo, now at [gallowforge.dev/evalbench](https://gallowforge.dev/evalbench/): the web app itself, built as a static site and answering in the browser from the demo workspace's own data. Every screen works. Ratings, model edits and settings are kept for the visit and forgotten on reload.
- Starting a run in the demo replays the recorded answers and check results for the models you pick, cell by cell, so the result matrix fills the way a real run does; stopping, resuming and deleting work too. What needs the server says so in one sentence instead of failing: saving a suite, testing a model's connection, and accounts.
- A quiet line at the foot of every demo page says it is sample data, that nothing is saved, and links to the source.
- `npm --prefix web run build:demo` builds the demo into `web/dist` for the `/evalbench/` path, with a `404.html` copy so deep links and reloads work on GitHub Pages, and `serve:demo` serves it locally the way Pages does. `capture:demo` regenerates the sample data from a running demo server, so it is never edited by hand. A workflow deploys the demo to GitHub Pages on every push to main.
- The server build behaves as before, and it now stops if the demo's adapter or sample data would be bundled into it.
- Tests: the in-browser adapter is held to the numbers the server computed for the same data, and a browser smoke test loads every route of the built demo under `/evalbench/` in dark and light, at 1280 and 390 pixels wide, with reloads on deep links, and fails on any console error, failed request or sideways overflow.
- The picture at the top of the README is now a loop instead of a still. It opens on the overview, the centre window plays a new run of the core battery from queued to done while the four pass rates fill in, and the overview comes back. The frames are captures of the demo replaying that run, and `docs/readme/src/build.sh` photographs the same moments of it on every build. The other README images were captured again from the current app, so the phone ones show the sections row.
- The README counts the tests that run now: 171 in CI (93 Python, 17 end-to-end, 33 web unit and 28 demo smoke).

## 1.2.1

- Phones: the sections get a full-width row of their own under the logo, with the page you are on scrolled into view, instead of one name beside a strip nobody knew scrolled. The scoreboard no longer forces the page wider than the screen, the head-to-head grid fits, a run's verdict grid puts each task's name above its verdicts so all of them show, and the task list keeps the titles readable. The new-run dialog fits the screen with its Start button, the provider choice wraps, and the judging buttons are a little larger under a thumb.
- A run, task or suite that does not exist now says so at once and links back, instead of a bare error or, for a suite, a spinner that never ended. Unknown addresses get the same page.
- Accessibility: the YAML editor, the check and rubric fields, and the tables that scroll sideways all have names or a tab stop. A wrapped line of run details no longer starts with a dot.
- A browser test on a phone-sized screen guards all of this: the sections row with the current page in view, no screen running off the side, the new-run dialog with its Start button, and the pages for things that do not exist.
- The README counts the tests that run now: 116 in CI (93 Python, 17 end-to-end and 6 web unit).

## 1.2.0

- A dark theme: the same editorial scorecard printed the other way round, ink-black stock with warm off-white type. Azure still marks only what you can click and red only the judge's marks; both are stepped up so every line of text keeps AA contrast.
- Light, dark or system, from the sun or moon in the top bar, the sign-in page, or Settings. System is the default and follows the device live; a fixed choice is remembered in this browser and applied before the first paint, so pages never flash the wrong theme.
- Charts, the head-to-head ramp, model colours, code, the YAML editor, the judging cards, the reveal and the sign-in card each have their own dark values rather than an inverted copy. Model colours take the categorical palette's validated dark step.
- Accessibility: axe runs on every screen in both themes in the browser tests, including the sign-in steps, a marked-up judging card, the reveal and the theme menu. That run fixed four things that were already there in light: verdict buttons whose spoken name differed from their text, an unlabelled run picker and suite filter, code blocks that could not be scrolled from the keyboard, and a muted grey that fell just short of AA on segmented controls. Chart end labels are now set in ink beside a stroke of the model's colour, and reduced motion lands every animation at once.
- A few light-theme values moved for contrast too: the head-to-head cells from 60% to 80% now use ink on their pale azure, zero regressions on the overview read at 3:1 instead of fading out, and code comments are a shade darker.
- The theme menu also opens from the arrow keys, and on a phone the top bar's sideways-scrolling menu keeps the page you are on in view.

## 1.1.0

- Sign-in is now a username and a password, so password managers save and fill the whole login. The first-visit page creates the owner account; `EVALBENCH_USERNAME` sits beside `EVALBENCH_PASSWORD` to set it from the environment.
- A wrong username gets exactly the answer a wrong password gets: the same message, delay and back-off, with both checked in constant time. Usernames ignore case.
- The sign-in forms read their values when submitted and never wait for typing, so autofill that sets values without key events works. A browser test proves it.
- Installs from 1.0 keep their password: after upgrading, everyone signs in once more, and the owner picks a username.

## 1.0.0

First release.

- Suites of tasks, automatic checks and rubrics, written in YAML or edited in the browser, with field-level validation.
- Seven check types: exact answer, contains, avoids, regular expression, length, JSON and Python tests.
- Models: Anthropic and OpenAI through their official SDKs, and any OpenAI-compatible server such as LM Studio or Ollama. Keys are read from the environment, never stored, and bound to their provider's own API.
- Runs with frozen suite and model settings, per-model parallel limits, live progress, cancel and resume.
- Side-by-side answers with every check's verdict and reason.
- Blind pairwise rating: shuffled anonymous pairs, rubric scores, issue flags, a seven-point preference, justification and confidence, with a balanced queue per rater, and a reveal of who wrote what once a rater's queue is done.
- Scoreboard with pass rates, Bradley-Terry human ratings with bootstrap intervals, win rates, categories, history and regressions between runs.
- Exports: ratings as CSV or JSONL, DPO-ready preference pairs, and run results.
- A sandbox container for model-written code: no route out, read-only, a separate user per execution, refused by the app.
- Sign-in on by default, with first-visit password setup.
- The core battery: 20 tasks across reasoning, constraint following and debugging, and a demo workspace.
- An editorial scorecard design: paper and ink, large type, scores in a slab face, an overview that writes its own headline, judging on tasting cards, AA contrast throughout, and layouts that hold at phone width.
- One Docker image for amd64 and arm64, one compose file, and `evalbench run` for headless CI gates.
