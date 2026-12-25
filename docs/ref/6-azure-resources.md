# Azure resources

This page lists every Azure resource for each environment, grouped by
subscription and resource group, with one line on what each one does.

- stg01 names follow the CAF convention `<type>-<workload>-<env>-cac-001`
  ([naming convention](naming/naming-convention.md)). Prod still uses the old
  `<type>-dsv-prod01` names until it's rebuilt.
- Storage account names can't contain hyphens, so they're `stdsvstg01cac001`.
- Every resource has the tags `workload=dsv`, `env=<prod|stg>`,
  `owner=dsv-admin01`, and `managed-by=manual`.
- To set up a new environment, see
  [Set up an Azure environment](../how-to/initial-setup/setup-azure-environment.md).

## Tenant

These Entra ID objects are shared by both environments.

- **Accounts**
  - `dsv-admin01`: cloud-only admin that creates resources, role
    assignments, and locks.
  - `dsv-ops-stg01`, `dsv-ops-prod01`: daily operators, one per environment,
    that manage secrets and snapshots through that environment's operator
    group.
  - Break-glass account: separate Global Admin used only if `dsv-admin01` is
    locked out.

## Prod

Prod runs 24/7 in the free-account subscription on the free VM and disk
allowances.

- **Subscription `sub-dsv-prod01`**: billing boundary for prod.
  - `budget-dsv-prod01-monthly`: 40 CAD budget that alerts at 50, 80, and 100%
    actual and 100% forecast spend.
  - `sg-dsv-prod01-operators` (Entra group): gives operators Reader on the
    resource group, secrets access, snapshots, and VM start and stop.
  - **Resource group `rg-dsv-prod01`**: holds every prod resource below.
    - **Managed identity**
      - `id-dsv-prod01-vm`: lets the VM read vault secrets and the CSV
        container without stored credentials.
    - **Compute**
      - `vm01-dsv-prod01`: `Standard_B2ats_v2` Ubuntu 24.04 Trusted Launch VM
        that runs the app with Docker Compose.
      - `osdisk-vm01-dsv-prod01`: 64 GiB Premium SSD OS disk, kept when the VM
        is deleted.
      - `mc-dsv-prod01-vms01`: Update Manager maintenance configuration that
        patches the VM Sundays from midnight Eastern.
      - `mc-dsv-prod01-vms01assignment`: enrolls the VM in the maintenance
        configuration.
    - **Network**
      - `vnet-dsv-prod01`: virtual network, `10.10.0.0/24`.
      - `snet-dsv-prod01-app`: `/27` VM subnet with service endpoints for Key
        Vault and Storage.
      - `nsg-dsv-prod01-app`: subnet firewall whose only allow rule admits SSH
        from your home IP address.
      - `pip-dsv-prod01`: static public IP address for outbound traffic and
        SSH.
      - `nic-dsv-prod01`: VM network interface that keeps the public IP address
        across VM rebuilds.
    - **Key Vault**
      - `kv-dsv-prod01`: RBAC-model vault with purge protection, reachable only
        from the VM subnet and your home IP address.
        - `dsv-db-password`: PostgreSQL superuser password.
        - `dsv-db-migrator-password`: password for the schema migration role.
        - `dsv-db-app-password`: password for the role the app connects as.
        - `dsv-db-grafana-password`: password for Grafana's read-only database role.
        - `dsv-analytics-admin-password`: Grafana admin password.
        - `dsv-tunnel-token`: token `cloudflared` uses to connect as the prod
          tunnel.
        - `dsv-dhi-username`, `dsv-dhi-token`: login that pulls images from `dhi.io`.
    - **Storage**
      - `stdsvprod01`: StorageV2 account with shared keys and public access
        off, reachable only from the VM subnet and your home IP address.
        - `dinesafe`: private blob container for the DineSafe CSVs, with
          versioning and 7-day soft delete, for blobs and the container.
    - **Locks**
      - `lock-rg-dsv-prod01`: `CanNotDelete` lock on the whole resource group
        (to do, after the first deploy works).
  - **Resource group `rg-dsv-prod01-snapshots`**: holds OS disk snapshots,
    with no lock so old ones can be pruned.
    - `snap-dsv-prod01-<yyyymmdd-hhmm>`: incremental OS disk snapshot taken
      before each deploy; keep the newest three.

## Stg

Stg runs in a pay-as-you-go subscription. The VM and its OS disk exist only
while you're testing; everything else persists.

- **Subscription `sub-dsv-stg01-cac-001`**: billing boundary for stg. It
  holds two workloads, each in its own resource group.
  - `budget-dsv-stg01-monthly`: 40 CAD budget that alerts at 50, 80, and 100%
    actual and 100% forecast spend.
  - `sg-dsv-stg01-operators` (Entra group): gives operators VM Contributor on
    the app resource group, secrets access, and read access to the CSVs.
  - `sp-iac-stg01-cac-001` (Entra service principal): the login Terraform and
    Ansible run as.
  - **Resource group `rg-iac-stg01-cac-001`** (`iac` workload): Terraform
    state. Made once by `infra/scripts/bootstrap/dsv-tf-state.sh`; no stack
    manages it.
    - `stiacstg01cac001`: state storage account, no shared keys, versioning
      and 14-day soft delete, reachable only from your home IP address. Container `tfstate`.
    - `lock-tfstate`: `CanNotDelete` lock on the resource group.
  - **Resource group `rg-dsv-stg01-cac-001`** (`dsv` workload): the app. Built
    by Terraform (`make dsv-infra`, `make dsv-vms env=stg01`).
    - **Managed identity**
      - `id-dsv-stg01-cac-001`: lets the VM read vault secrets and the CSV
        container without stored credentials.
    - **Compute**
      - `vm-dsv-stg01-cac-001`: `Standard_B2ats_v2` Ubuntu 24.04 Trusted
        Launch VM that runs the app with Docker Compose.
      - `osdisk-dsv-stg01-cac-001`: 64 GiB Premium SSD OS disk.
      - `nic-dsv-stg01-cac-001`, `pip-dsv-stg01-cac-001`: VM network
        interface and static public IP (outbound traffic and SSH).
      - `mc-dsv-stg01-cac-001`: Update Manager maintenance configuration that
        patches the VM Saturdays from midnight Eastern.
    - **Network**
      - `vnet-dsv-stg01-cac-001`: virtual network, `10.10.0.0/16`.
      - `snet-dsv-stg01-cac-001`: VM subnet, `10.10.0.0/24`, with service
        endpoints for Key Vault and Storage.
      - `nsg-dsv-stg01-cac-001`: subnet firewall whose only allow rule admits
        SSH from your home IP address.
    - **Key Vault**
      - `kv-dsv-stg01-cac-001`: RBAC-model vault, reachable only from the VM
        subnet and your home IP address.
        - `dsv-db-password`: PostgreSQL superuser password.
        - `dsv-db-migrator-password`: password for the schema migration role.
        - `dsv-db-app-password`: password for the role the app connects as.
        - `dsv-db-grafana-password`: password for Grafana's read-only database role.
        - `dsv-analytics-admin-password`: Grafana admin password.
        - `dsv-tunnel-token`: token `cloudflared` uses to connect as
          `tunnel-dsv-stg01-cac-001` (`stg01.dinesafeviz.com`).
        - `dsv-dhi-username`, `dsv-dhi-token`: login that pulls images from `dhi.io`.
    - **Storage**
      - `stdsvstg01cac001`: StorageV2 account with shared keys and public
        access off, reachable only from the VM subnet and your home IP address.
        - `dinesafe`: private blob container for the DineSafe CSVs, with
          versioning and 7-day soft delete, for blobs and the container.

## Stg02

Stg02 is the throwaway env for `make dsv-iac-e2e`. It has its own
subscription, laid out like stg01, with `stg02` in place of `stg01` in every
name.

- **Subscription `sub-dsv-stg02-cac-001`**: billing boundary for stg02.
  - `budget-dsv-stg02-monthly`: copy of stg01's budget.
  - `sg-dsv-stg02-operators` (Entra group): same members and access as
    stg01's group, in stg02.
  - `sp-iac-stg02-cac-001` (Entra service principal): the login Terraform
    and Ansible run as. Has rights only in this subscription.
  - **Resource group `rg-iac-stg02-cac-001`** (`iac` workload): Terraform
    state in `stiacstg02cac001`, with `lock-tfstate`.
  - **Resource group `rg-dsv-stg02-cac-001`** (`dsv` workload): the app,
    built and destroyed by Terraform. Address space `10.20.0.0/16`;
    hostname `stg02.dinesafeviz.com`.
