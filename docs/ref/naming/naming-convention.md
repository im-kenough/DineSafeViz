# Naming convention

Azure resource names follow the Microsoft [Cloud Adoption Framework](https://learn.microsoft.com/azure/cloud-adoption-framework/ready/azure-best-practices/resource-naming) (CAF):

```text
<type>-<workload>-<environment>-<region>-<instance>
vm    -dsv       -stg01        -cac     -001
```

| Part | Values |
| --- | --- |
| Type | The [CAF abbreviation](https://learn.microsoft.com/azure/cloud-adoption-framework/ready/azure-best-practices/resource-abbreviations), such as `rg`, `vm` or `kv` |
| Workload | `dsv` (the app), `iac` (Terraform state) |
| Environment | `prod01`, `stg01`, `stg02` |
| Region | A [region code](azure-regions.md), such as `cac` for `canadacentral` |
| Instance | `001`, `002` |

Storage account names can't have hyphens, so they drop them: `stdsvstg01cac001`.

## Exceptions

- `sg-dsv-<env>-operators`, `budget-dsv-<env>-monthly` and `lock-tfstate` are made by hand or by a script, without region and instance.
- The prod subscription is still named `sub-dsv-prod01`.

## Where each env sets it

`infra/terraform/dsv/envs/<env>/naming.conf` holds the environment's workload, location, region code and instance. These read it:

| Reader | Uses it for |
| --- | --- |
| `infra/scripts/dsv-env.sh` | Passing the parts to Terraform as `TF_VAR_*` |
| `dsv_name` in `infra/scripts/lib.sh` | Building names in shell scripts |
| `infra/scripts/bootstrap/dsv-tf-state.sh` | Naming the state storage |
| `ci.yml`, `rel-deploy.yml` and `vm-power.yml` | Finding the VM and its resource group |

- **New environment:** copy another environment's `naming.conf` and edit it.
- **Ansible repeats the name** in `infra/ansible/dsv/inventories/<env>/`. `tests/test_iac_settings.py` fails until both match.

<!-- prettier-ignore -->
> [!WARNING]
> Changing `naming.conf` on a built environment renames every resource, so Terraform replaces them all. Destroy the environment first, or build a new one.
