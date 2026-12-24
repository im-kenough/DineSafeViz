# Run the IaC end-to-end test on stg02

`make dsv-iac-e2e` builds stg02 from nothing on real Azure, deploys the app,
checks it, then destroys it. It proves an IaC change works before it reaches
stg01 or prod.

## What it does

Each step is one log file. In order:

1. `allow-home-ip`: lets your home IP (`TF_VAR_home_ip`) through the Terraform state's firewall.
2. `check-gone`: checks stg02 is empty. If not, destroys the leftovers first. If the check itself fails (missing settings, failed sign-in), the run stops and destroys nothing.
3. `dsv-infra`: builds the Azure resources and the Cloudflare tunnel.
4. `dsv-vms`: builds the VMs and sets them up with Ansible.
5. `deploy-dsv-app`: deploys the app.
6. `rerun-dsv-vms`: runs `dsv-vms` again. Must report `changed=0`.
7. `rerun-deploy-dsv-app`: runs `deploy-dsv-app` again. Must report `changed=0`.
8. `secrets`: checks no Terraform state holds a secret value.
9. `browser-tests`: runs `tests/e2e` against `https://stg02.dinesafeviz.com`. The search and establishment tests are skipped for now: search times out on stg02's 1 GiB VM right after a deploy. They still run locally (`make dsv-e2e`).
10. `destroy-dsv-vms`, then `destroy-dsv-infra`: destroys stg02.
11. `confirm-gone`: checks nothing is left.

- A passed run always destroys stg02.
- A build starts at least 5 min after the last destroy (by a run or by clean), so Azure can finish deleting. Set `DSV_IAC_E2E_RECREATE_WAIT` (seconds) to change it.
- A failed or stopped run never destroys stg02: the half-built env is the evidence.

## When it runs

- Only when one of these is true:
  - the issue or PR has the `iac-e2e` label
  - the user asks for it
- Every other IaC change gets `make dsv-check` (free, no Azure).

## Cost

- About $0.10–0.25 CAD a run (billed in CAD).
- A kept env (after a failed or stopped run) costs about $0.30 CAD a day until you clean it.

## Before the first run

Once per workstation, in this order:

1. `~/.config/dsv/stg02.env`: the settings file. See [Build a DineSafeViz environment](../iac/build-an-environment.md).
2. `infra/terraform/dsv/envs/stg02/backend.hcl`: the backend file, from `infra/terraform/dsv/envs/backend.hcl.example`. Same guide.
   - Both files are gitignored. Never commit them.
3. `make dsv-tools`: installs Ansible and its collections.

- `make dsv-iac-e2e` installs the browser test tools itself, before it builds anything.

## Run it

```bash
make dsv-iac-e2e
```

- One run at a time: a lock file (`~/.cache/dsv-iac-e2e/lock`) makes a second run wait.
  - It waits up to 90 min, then gives up with exit 4.

| Exit | Means |
|---|---|
| `0` | Passed. stg02 built, tested and destroyed |
| `1` | A step failed. stg02 is kept |
| `2` | Bad arguments to `infra/scripts/iac-e2e.sh` |
| `4` | Lock timeout: another run still holds the lock |
| `130` | Stopped (Ctrl-C). stg02 is kept |

## A failed run

- The run names the failed step and its log folder.
- Logs: `~/.cache/dsv-iac-e2e/logs/<UTC time>/NN-<step>.log`
  - `<UTC time>` looks like `20261130T052400Z`. `NN` is the step number.
  - Browser test screenshots: `<log folder>/browser`
  - Logs are for your user only (`umask 077`).
- stg02 is kept, and costs money until it's gone. When you're done debugging:

  ```bash
  make dsv-iac-e2e-clean
  ```

  - It destroys whatever stg02 has, then checks it's gone.

## Safety

- stg02 only. Nothing can change the env, not even `env=stg01` in your shell.
- Don't change stg02 by hand. The next run wipes it.
- A Claude guard hook for this test is planned in #440.
- Never test against `https://dinesafeviz.com`.
- The `secrets` check names a leaked secret, never its value.

## Checks on any env

The read-only checks the test uses work on any env. They change nothing.

```bash
infra/scripts/dsv-env.sh <env> infra/scripts/dsv-state-check.sh empty|gone|secrets
```

- Exit codes: `0` clean, `10` found something (leftovers or a leak), anything else means the check couldn't run.

| Check | Passes when |
|---|---|
| `empty` | No stack's state holds a resource |
| `gone` | `empty` passes and the env's resource group doesn't exist |
| `secrets` | No stack's state holds a Key Vault secret value or a storage account key |
