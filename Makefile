# One command for everything CI runs:   make verify
# First time on a machine:              make setup
#
# PY is where the Python tools live. `make setup` creates .venv; point PY elsewhere to use another.

PY ?= .venv/bin
NPM := npm --prefix web
# Extra flags for both Playwright runs, such as PWFLAGS=--workers=1 on a small machine.
PWFLAGS ?=
# Mutation testing: flags for mutmut, such as MUTFLAGS=--max-children=2 on a small machine, and the
# lowest score that passes, a little under the score in docs/mutation-testing.md.
MUTFLAGS ?=
MUTATION_MIN ?= 95

.PHONY: setup verify lint test sandbox validate web e2e demo shots mutation

setup:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"
	$(NPM) ci
	cd web && npx playwright install chromium

verify: lint test sandbox validate web e2e demo
	@echo "All checks passed."

lint:
	$(PY)/ruff check evalbench tests
	$(NPM) run format:check
	$(NPM) run typecheck

test:
	$(PY)/pytest
	$(NPM) test

validate:
	$(PY)/evalbench validate evalbench/data/suites/*.yaml examples/*.yaml

web:
	$(NPM) run build

# Playwright against the built app, served by the Python package.
e2e: web
	cd web && EVALBENCH_BIN=$(abspath $(PY))/evalbench npx playwright test $(PWFLAGS)

# The static demo, built and smoke-tested the way GitHub Pages serves it.
demo:
	$(NPM) run build:demo
	$(NPM) run e2e:demo -- $(PWFLAGS)

# Every image in the README, captured from the static demo.
shots:
	$(NPM) run build:demo
	$(NPM) run readme:shots

# Shows that a changed step cannot get out of the sandbox `make mutation` runs in. Status 77: no sandbox can be made
# on this machine, so there is nothing to test, and `make mutation` refuses to start.
sandbox:
	@scripts/mutation-sandbox-test.sh || test $$? -eq 77

# Mutation testing of the Python core (docs/mutation-testing.md). Not part of verify: it takes a while. A changed
# step can delete files, so mutmut only ever runs through scripts/mutation-sandbox.sh.
MUTATION_SANDBOX = scripts/mutation-sandbox.sh --read "$$($(PY)/python -c 'import sys; print(sys.prefix)')" \
	--read "$$($(PY)/python -c 'import sys; print(sys.base_prefix)')" \
	--read "$$($(PY)/python -c 'import os, sys; print(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable))))')"
mutation:
	@scripts/mutation-sandbox.sh true  # refuses here, before anything is installed
	$(MUTATION_SANDBOX) $(PY)/python -m mutmut run $(MUTFLAGS)
	$(MUTATION_SANDBOX) $(PY)/python tests/mutation_report.py --min-score $(MUTATION_MIN)
