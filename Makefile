# One command for everything CI runs:   make verify
# First time on a machine:              make setup
#
# PY is where the Python tools live. `make setup` creates .venv; point PY elsewhere to use another.

PY ?= .venv/bin
NPM := npm --prefix web
# Extra flags for both Playwright runs, such as PWFLAGS=--workers=1 on a small machine.
PWFLAGS ?=

.PHONY: setup verify lint test validate web e2e demo shots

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
