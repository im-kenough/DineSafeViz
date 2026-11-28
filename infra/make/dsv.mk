# DineSafeViz infrastructure. Run from the repo root: make <target> env=stg02
#
# Every env runs the same steps. Only its settings differ:
# infra/terraform/dsv/envs/<env>, infra/ansible/dsv/inventories/<env>, and
# ~/.config/dsv/<env>.env. See docs/how-to/iac/build-an-environment.md.

DSV_RUN := infra/scripts/dsv-env.sh $(env)
DSV_TF := $(DSV_RUN) infra/scripts/dsv-tf.sh
INFRA_VENV := infra/.venv
ANSIBLE_PLAYBOOK := $(INFRA_VENV)/bin/ansible-playbook
DSV_INVENTORY := infra/ansible/dsv/inventories/$(env)/azure_rm.yml
DSV_PLAYBOOKS := infra/ansible/dsv/playbooks
export ANSIBLE_CONFIG := $(CURDIR)/infra/ansible/ansible.cfg

.PHONY: dsv-tools

dsv-tools: $(ANSIBLE_PLAYBOOK) ## Install Ansible and its collections in infra/.venv

# The azure collection needs its own Python packages, so everything goes in a
# venv. The system Python (apt) can't take pip installs.
$(ANSIBLE_PLAYBOOK): infra/ansible/requirements.txt infra/ansible/requirements.yml
	python3 -m venv $(INFRA_VENV)
	$(INFRA_VENV)/bin/pip install --quiet --upgrade pip
	$(INFRA_VENV)/bin/pip install --quiet -r infra/ansible/requirements.txt
	$(INFRA_VENV)/bin/ansible-galaxy collection install --force \
	  -r infra/ansible/requirements.yml -p infra/ansible/collections
	$(INFRA_VENV)/bin/pip install --quiet \
	  -r infra/ansible/collections/ansible_collections/azure/azcollection/requirements.txt
	touch $@
