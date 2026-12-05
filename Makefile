PYTHON ?= python3
.PHONY: run test frameworks
run:
	$(PYTHON) -m src.audit
test:
	$(PYTHON) tests/check_fixtures.py
	$(PYTHON) -m unittest discover -s tests
frameworks:
	$(PYTHON) -m src.audit --engine nemo --output results-nemo
	PYTHONPATH=. inspect eval evals/voice_safety.py --model mockllm/model
.PHONY: benchmark
benchmark:
	$(PYTHON) -m src.benchmark
