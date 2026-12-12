# Naming Convention

Use the following naming convention

```{type}-{workload}-{environment}-{region}-{instance}```


https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/azure-best-practices/resource-abbreviations

https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/azure-best-practices/resource-naming

type: azure resource type

workload: dsv, iac

instance: 001, 002

environment: prod01, stg01, stg02, stg03, etc.

subscription: sub-dsv-prod-cac-001, sub-dsv-stg01-cac-001, sub-dsv-stg02-cac-001
## Where each env sets it

- `infra/terraform/dsv/envs/<env>/naming.conf` holds the env's name parts:
  - workload, location, region code, instance
  - region codes: [azure-regions.md](azure-regions.md)
- Read by:
  - `infra/scripts/dsv-env.sh`: Terraform gets them as `TF_VAR_*`; `dsv_name` in `infra/scripts/lib.sh` builds names from them
  - `infra/scripts/bootstrap/dsv-tf-state.sh`: the env's state storage
  - `.github/workflows/ci.yml` (deploy-stg) and `vm-power.yml`: the VM and resource group names
- New env: copy another env's `naming.conf` and edit it
- Changing it on a built env renames every resource, so Terraform replaces them all
  - destroy the env first, or build a new env instead
  - the Ansible inventory (`infra/ansible/dsv/inventories/<env>/`) repeats the name; `tests/test_iac_settings.py` fails until it matches
