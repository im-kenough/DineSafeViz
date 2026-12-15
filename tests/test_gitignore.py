"""Real environment files stay out of git wherever they are; examples don't."""
import pytest

from helpers import ignored


@pytest.mark.parametrize("path", [
    ".env",
    ".env.local",
    ".env.Ab12Cd",  # fetch-secrets.sh temp file
    "deploy/stg.env",
    "deploy/prod.env",
    "deploy/dev.env",
    "src/dsv-app/.env",
    "infra/some/dir/prod.env",
    "deploy/stg02.env",
    "infra/terraform/dsv/envs/stg02/backend.hcl",
    "infra/terraform/modules/network/.terraform.lock.hcl",
    "infra/terraform/dsv/10-infra/.terraform/terraform.tfstate",
    "infra/ansible/collections/ansible_collections/azure/azcollection/README.md",
    "infra/.venv/bin/python",
    "tests/e2e/.artifacts/x.png",
])
def test_real_env_files_are_ignored(path):
    assert ignored(path)


@pytest.mark.parametrize("path", [
    "deploy/dev.env-example",
    "deploy/stg.env-example",
    "deploy/prod.env-example",
    "tests/compose/local.env-test",
    "infra/terraform/dsv/10-infra/.terraform.lock.hcl",
    "infra/terraform/dsv/envs/stg02/10-infra.tfvars",
    "infra/terraform/dsv/envs/backend.hcl.example",
    "infra/scripts/dsv.env-example",
    "tests/e2e/e2e.env-test",
    "tests/e2e/ci-dataset/inspections.csv.gz",
])
def test_examples_and_fixtures_are_not_ignored(path):
    assert not ignored(path)
