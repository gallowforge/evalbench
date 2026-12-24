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

.PHONY: setup verify lint test validate web e2e demo shots mutation

setup:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"
	$(NPM) ci
	cd web && npx playwright install chromium

verify: lint test validate web e2e demo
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

# Mutation testing of the Python core (docs/mutation-testing.md). Not part of verify: it takes a while.
mutation:
	$(PY)/mutmut run $(MUTFLAGS)
	$(PY)/python tests/mutation_report.py --min-score $(MUTATION_MIN)
