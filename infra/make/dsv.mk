# DineSafeViz infrastructure. Run from the repo root: make <target> env=stg02
#
# Every env runs the same steps. Only its settings differ:
# infra/terraform/dsv/envs/<env>, infra/ansible/dsv/inventories/<env>, and
# ~/.config/dsv/<env>.env. See docs/how-to/iac/build-an-environment.md.

DSV_RUN := infra/scripts/dsv-env.sh $(env)
DSV_TF := $(DSV_RUN) infra/scripts/dsv-tf.sh
INFRA_VENV := infra/.venv
ANSIBLE_PLAYBOOK := $(INFRA_VENV)/bin/ansible-playbook
# Touched last, so a failed install reruns instead of leaving a half venv.
INFRA_TOOLS := $(INFRA_VENV)/.tools-installed
DSV_INVENTORY := infra/ansible/dsv/inventories/$(env)/azure_rm.yml
DSV_PLAYBOOKS := infra/ansible/dsv/playbooks
export ANSIBLE_CONFIG := $(CURDIR)/infra/ansible/ansible.cfg
# The repo .venv's pytest (Python 3.14, like CI) if it's there, else the one
# on PATH. scripts/local-ci.sh picks its tools the same way.
DSV_PYTEST := $(if $(wildcard .venv/bin/python),.venv/bin/python -m pytest,pytest)

.PHONY: dsv-tools dsv-check dsv-infra dsv-vms deploy-dsv-app dsv-plan destroy-dsv-vms destroy-dsv-app destroy-dsv-infra dsv-iac-e2e dsv-iac-e2e-clean

## Build or update the env's Azure resources and Cloudflare tunnel
## - Allow my home IP to the Terraform state's and the env's KV firewalls
## - Build AZ infra + Cloudflare tunnel with terraform
## - Point the env's GitHub Environment at its new VM power login
## - Upload Cloudflare tunnel token and the dhi.io login to the env's KV
dsv-infra:
	$(DSV_RUN) infra/scripts/dsv-state-allow-home-ip.sh
	$(DSV_RUN) infra/scripts/dsv-kv-allow-home-ip.sh
	$(DSV_TF) 10-infra apply
	$(DSV_RUN) infra/scripts/dsv-gh-vm-power-vars.sh
	$(DSV_TF) 15-cloudflare apply
	$(DSV_RUN) infra/scripts/dsv-put-tunnel-token.sh
	$(DSV_RUN) infra/scripts/dsv-put-dhi-login.sh

## Build or update the env's VMs, then set them up with Ansible
## - Build VMs with terraform
## - Configure SSH access to the VMs
## - Run Ansible playbook to set up the VMs
dsv-vms: $(INFRA_TOOLS)
	$(DSV_RUN) infra/scripts/dsv-state-allow-home-ip.sh
	$(DSV_TF) 20-vms apply
	$(DSV_RUN) infra/scripts/dsv-vm-access.sh add
	$(DSV_RUN) $(ANSIBLE_PLAYBOOK) -i $(DSV_INVENTORY) $(DSV_PLAYBOOKS)/vm-setup.yml

## Deploy the app to the env's VMs
deploy-dsv-app: $(INFRA_TOOLS)
	$(DSV_RUN) $(ANSIBLE_PLAYBOOK) -i $(DSV_INVENTORY) $(DSV_PLAYBOOKS)/deploy-dsv-app.yml

## Plan one stack: make dsv-plan env=stg02 stack=10-infra
dsv-plan:
	$(DSV_RUN) infra/scripts/dsv-state-allow-home-ip.sh
	$(if $(filter 10-infra,$(stack)),$(DSV_RUN) infra/scripts/dsv-kv-allow-home-ip.sh)
	$(DSV_TF) $(stack) plan

## Destroy the env's VMs and forget their SSH host keys
destroy-dsv-vms:
	$(DSV_RUN) infra/scripts/dsv-state-allow-home-ip.sh
	$(DSV_TF) 20-vms destroy
	$(DSV_RUN) infra/scripts/dsv-vm-access.sh remove

## Purge the app from the env's VMs, then make deploy-dsv-app starts it over
## - Asks you to type the env name first
## - Deletes every container, volume (with the analytics data) and image, and the repo checkout
destroy-dsv-app: $(INFRA_TOOLS) ## Purge the app from the env's VMs (asks first)
	$(DSV_RUN) $(ANSIBLE_PLAYBOOK) -i $(DSV_INVENTORY) $(DSV_PLAYBOOKS)/destroy-dsv-app.yml

## Destroy the env's tunnel and Azure resources (VMs first)
destroy-dsv-infra:
	$(DSV_RUN) infra/scripts/dsv-state-allow-home-ip.sh
	$(DSV_RUN) infra/scripts/dsv-vm-access.sh none
	$(DSV_TF) 15-cloudflare destroy
	$(DSV_RUN) infra/scripts/dsv-kv-allow-home-ip.sh
	$(DSV_TF) 10-infra destroy

# Opt-in: issues labelled iac-e2e, or when asked.
dsv-iac-e2e: $(INFRA_TOOLS) ## Build stg02 on Azure, deploy, test, destroy (about $0.25 CAD)
	infra/scripts/iac-e2e.sh run

dsv-iac-e2e-clean: $(INFRA_TOOLS) ## Destroy what a failed dsv-iac-e2e kept in stg02
	infra/scripts/iac-e2e.sh clean

dsv-check: $(INFRA_TOOLS) ## Run every check that needs no Azure
	terraform fmt -check -recursive infra/terraform
	set -e; for dir in infra/terraform/modules/* infra/terraform/dsv/*-*; do \
	  echo "== $$dir"; \
	  terraform -chdir=$$dir init -backend=false -input=false >/dev/null; \
	  terraform -chdir=$$dir validate -no-color; \
	  terraform -chdir=$$dir test -no-color; \
	done
	cd infra/terraform && tflint --recursive --config "$$PWD/.tflint.hcl"
	cd infra/ansible && ../.venv/bin/ansible-lint dsv/playbooks dsv/roles roles
	source scripts/ci-checks.sh && lint_shell # same files as CI's Lint job
	$(DSV_PYTEST) -q tests -n auto --dist loadgroup

dsv-tools: $(INFRA_TOOLS) ## Install Ansible and its collections in infra/.venv

# The azure collection needs its own Python packages, so everything goes in a
# venv. The system Python (apt) can't take pip installs.
# Python 3.14, same as CI: the pinned ansible-core needs 3.13 or newer.
$(INFRA_TOOLS): infra/ansible/requirements.txt infra/ansible/requirements.yml \
  infra/ansible/requirements-azcollection.lock
	command -v python3.14 >/dev/null || { echo "python3.14 not found: install Python 3.14 (CI and the repo .venv use it)" >&2; exit 1; }
	python3.14 -m venv $(INFRA_VENV)
	$(INFRA_VENV)/bin/pip install --quiet --upgrade pip
	$(INFRA_VENV)/bin/pip install --quiet --require-hashes -r infra/ansible/requirements.txt
	$(INFRA_VENV)/bin/ansible-galaxy collection install --force \
	  -r infra/ansible/requirements.yml -p infra/ansible/collections
	$(INFRA_VENV)/bin/pip install --quiet \
	  --require-hashes -r infra/ansible/requirements-azcollection.lock
	touch $@
