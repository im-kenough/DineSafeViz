# Local testing: browser tests on a throwaway stack, and CI's checks before a
# push. See docs/how-to/test/local-testing.md.

E2E_VENV := $(HOME)/.cache/dsv-e2e/venv
E2E_READY := $(E2E_VENV)/.installed
# infra/scripts/iac-e2e.sh runs the browser tests with this venv's python.
export E2E_VENV

# Browser test tools, reinstalled when tests/e2e/requirements.txt changes.
$(E2E_READY): tests/e2e/requirements.txt
	python3 -m venv $(E2E_VENV)
	$(E2E_VENV)/bin/pip install -q --require-hashes -r tests/e2e/requirements.txt
	$(E2E_VENV)/bin/python -m playwright install chromium
	touch $@

.PHONY: dsv-snapshot dsv-ci-dataset dsv-e2e dsv-e2e-ci-dataset dsv-e2e-clean dsv-local-ci

# The stg02 test (dsv.mk) installs the browser test tools before it builds
# anything, so a failed install never leaves stg02 running.
dsv-iac-e2e: $(E2E_READY)

dsv-snapshot: ## Copy the dev database's real data for the browser tests
	scripts/e2e.sh snapshot

dsv-ci-dataset: ## Write a small sample of the dev database for the browser tests in CI
	scripts/e2e.sh ci-dataset

dsv-e2e: $(E2E_READY) ## Run the browser tests on a throwaway stack for this checkout
	scripts/e2e.sh run

dsv-e2e-ci-dataset: $(E2E_READY) ## Run the browser tests on the committed CI dataset, not the snapshot
	scripts/e2e.sh run --ci-dataset

dsv-e2e-clean: ## Remove every leftover dsv-e2e-* stack (never dev)
	scripts/e2e.sh clean

dsv-local-ci: $(E2E_READY) ## Run CI's checks here, plus the browser tests if the app changed
	scripts/local-ci.sh
