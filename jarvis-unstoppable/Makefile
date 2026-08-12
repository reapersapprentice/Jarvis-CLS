.PHONY: setup run test package clean lint diagnostics briefing

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

setup:
	$(MAKE) venv
	$(PIP) install -e ".[dev]"
	$(PYTHON) -m pre_commit install 2>/dev/null || true
	$(PYTHON) assets/icon_generate.py 2>/dev/null || true

venv:
	python3.14 -m venv $(VENV) 2>/dev/null || python3.11 -m venv $(VENV) 2>/dev/null || python3 -m venv $(VENV)
	$(PIP) install --upgrade pip setuptools

run:
	$(PYTHON) -m app.main

run-headless:
	$(PYTHON) -m app.cli run

test:
	$(PYTHON) -m pytest tests -v

test-quick:
	$(PYTHON) -m pytest tests -v --tb=short -q

lint:
	$(PYTHON) -m ruff check app/ tests/

typecheck:
	$(PYTHON) -m mypy app/ --ignore-missing-imports

diagnostics:
	$(PYTHON) -c "from app.resilience.manager import run_diagnostics; import json; print(json.dumps(run_diagnostics(), indent=2))"

briefing:
	$(PYTHON) -c "from app.skills.builtin.briefing import BriefingSkill; import json; r=BriefingSkill().execute({'type': 'full'}); print(r['briefing'])"

package:
	$(PYTHON) assets/icon_generate.py 2>/dev/null || true
	./scripts/package_mac.sh 2>/dev/null || powershell -File scripts/package_win.ps1

clean:
	rm -rf build dist *.egg-info .pytest_cache .mypy_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
