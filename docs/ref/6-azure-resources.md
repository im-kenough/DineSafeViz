# Azure resources

Every Azure resource, by environment. Terraform builds almost all of them, so the code in `infra/terraform/dsv` is the source of truth.

- To build an environment, see [Build an environment](../how-to/iac/build-an-environment.md).
- Names follow the [naming convention](naming/naming-convention.md).

## Environments

| | `stg01` | `stg02` | `prod01` |
| --- | --- | --- | --- |
| Purpose | Staging: gets every merge to `main` | Throwaway, for the [IaC end-to-end test](../how-to/test/iac-e2e.md) | Production: gets releases |
| Site | `stg01.dinesafeviz.com` | `stg02.dinesafeviz.com` | `dinesafeviz.com`, and `www` redirects to it |
| Subscription | `sub-dsv-stg01-cac-001` | `sub-dsv-stg02-cac-001` | `sub-dsv-prod01` |
| Uptime | Deallocated most nights | Exists only during a test | Always on |
| Address space | `10.10.0.0/16` | `10.20.0.0/16` | `10.10.0.0/16` |
| Patch window | Saturday 00:00 Toronto time | Saturday 00:00 | Sunday 00:00 |
| Key Vault purge protection | Off | Off | On |
| Key Vault soft delete | 7 days | 7 days | 90 days |
| OS disk snapshots | None | None | Before each deploy, newest 3 kept |

Everything else is the same in all three.

## How the resources fit together

The diagram shows `stg01`.

```mermaid
flowchart TB
    visitor([Visitor]) -->|HTTPS| cf[Cloudflare<br/>DNS, TLS, tunnel]
    home([Home IP address])
    subgraph sub["Subscription: sub-dsv-stg01-cac-001"]
        subgraph app["rg-dsv-stg01-cac-001"]
            subgraph net["vnet and subnet, behind an NSG"]
                vm["vm-dsv-stg01-cac-001<br/>Docker Compose stack"]
            end
            kv[("kv-dsv-stg01-cac-001<br/>secrets")]
            st[("stdsvstg01cac001<br/>raw CSV data")]
        end
        subgraph iac["rg-iac-stg01-cac-001"]
            state[("stiacstg01cac001<br/>Terraform state")]
        end
    end
    cf <-. "tunnel, opened<br/>by the VM" .-> vm
    vm -->|managed identity| kv
    vm -->|managed identity| st
    home -->|SSH| vm
    home --> kv
    home --> st
    home --> state
```

No web port is open. The VM connects out to Cloudflare, and the only inbound rule is SSH from your home IP address.

## App resource group

`rg-dsv-<env>-cac-001` is built by `make dsv-infra` and `make dsv-vms`. Every resource has the tags `app`, `workload`, `env` and `managed_by=terraform`.

| Resource | Name for `stg01` | What it does |
| --- | --- | --- |
| Virtual machine | `vm-dsv-stg01-cac-001` | Runs the app with Docker Compose. `Standard_B2ats_v2`, Ubuntu 24.04, Trusted Launch |
| OS disk | `osdisk-dsv-stg01-cac-001` | 64 GiB Premium SSD |
| Network interface | `nic-dsv-stg01-cac-001` | Connects the VM to the subnet |
| Public IP address | `pip-dsv-stg01-cac-001` | Static, for outbound traffic and SSH |
| Virtual network | `vnet-dsv-stg01-cac-001` | The environment's address space |
| Subnet | `snet-dsv-stg01-cac-001` | A `/24` with service endpoints for Key Vault and Storage |
| Network security group | `nsg-dsv-stg01-cac-001` | Allows inbound SSH from your home IP address only |
| Managed identity | `id-dsv-stg01-cac-001` | Lets the VM read secrets and write CSVs with no stored password |
| Key Vault | `kv-dsv-stg01-cac-001` | Holds the [secrets](#key-vault-secrets). Reachable from the subnet and your home IP address |
| Storage account | `stdsvstg01cac001` | Holds the CSVs in the `dinesafe` container. Same firewall as Key Vault, no shared keys, versioning, 7-day soft delete |
| Maintenance configuration | `mc-dsv-stg01-cac-001` | Patches the VM weekly, in a window of 3 hours 55 minutes |

`prod01` also has snapshots in this group, named `snap-dsv-prod01-cac-001-v<version>-<date>-<time>`.

### Key Vault secrets

| Secret | Used for | Written by |
| --- | --- | --- |
| `dsv-db-password` | PostgreSQL superuser | Terraform, random |
| `dsv-db-migrator-password` | Schema migration role | Terraform, random |
| `dsv-db-app-password` | The app's database role | Terraform, random |
| `dsv-db-grafana-password` | Grafana's read-only database role | Terraform, random |
| `dsv-analytics-admin-password` | Grafana admin | Terraform, random |
| `dsv-tunnel-token` | Connecting `cloudflared` to `tunnel-dsv-<env>-cac-001` | `infra/scripts/dsv-put-tunnel-token.sh` |
| `dsv-dhi-username`, `dsv-dhi-token` | Pulling images from `dhi.io` | `infra/scripts/dsv-put-dhi-login.sh` |

## State resource group

`rg-iac-<env>-cac-001` holds the Terraform state. A script makes it, and no stack manages it. See [Create the Terraform state storage](../how-to/terraform-state/create-state-storage.md).

| Resource | Name for `stg01` |
| --- | --- |
| Storage account | `stiacstg01cac001` |
| Lock | `lock-tfstate` (`CanNotDelete`) |

## Who can do what

| Identity | Kind | Access |
| --- | --- | --- |
| `dsv-admin01` | Entra user | Owner. Runs the one-time setup scripts |
| Break-glass account | Entra user | Global Admin, used only if `dsv-admin01` is locked out |
| `sg-dsv-<env>-operators` | Entra group | Virtual Machine Contributor on the app group, Key Vault Secrets Officer, Storage Blob Data Reader |
| `sp-iac-<env>-cac-001` | Service principal | Terraform and Ansible. `dsv Terraform Contributor` and a limited RBAC Administrator role on the subscription |
| `app-dsv-<env>-cac-001-gh-vm-power` | App registration, OIDC | GitHub Actions. Virtual Machine Contributor on the app group, plus Disk Snapshot Contributor on `prod01` |
| `id-dsv-<env>-cac-001` | Managed identity | The VM. Key Vault Secrets User, Storage Blob Data Contributor |

## Budgets

Each subscription has a monthly budget of 40 CAD, named `budget-dsv-<env>-monthly`. It alerts at 50, 80 and 100% of actual spend, and at 100% of forecast spend.

## Known gaps

- **The app resource groups have no delete lock.** `rg_lock` is `false` everywhere, because the Terraform service principal can't manage locks.
- **The old prod still exists.** Its VM, `vm01-dsv-prod01`, is deallocated. The groups `rg-dsv-prod01`, `rg-dsv-prod01-snapshots` and `rg-dsv-prod01-iac` are waiting to be deleted. See [Cut over prod](../how-to/iac/cut-over-prod01.md#clean-up-the-old-prod).
