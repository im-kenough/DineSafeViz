# Task runner. Each app's targets live in infra/make/<app>.mk.
# Run `make` with no target to list them.
SHELL := /bin/bash
.DEFAULT_GOAL := help

include infra/make/*.mk

.PHONY: help
help: ## List the targets
	@grep -hE '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | sort
