# Verify an environment after a deploy

Run `scripts/piv.sh` after every deploy. It checks Azure, the containers, the data, the VM's network isolation and the public site. It only reads, so it's safe on prod.

## Before you begin

- Update your checkout. The version check compares the VM with it:

  ```bash
  git switch main && git pull
  ```

- For `dev`, start the stack: `scripts/deploy.sh dev`.
- For a VM (`stg01`, `stg02`, `prod01`), check that:
  - the settings file works: `infra/scripts/dsv-env.sh stg01 true && echo settings-ok`. If not, see [Before you begin](../iac/build-an-environment.md#before-you-begin).
  - you've run `make dsv-vms env=<env>` on this workstation, which writes the SSH entry
  - the VM is [on](../deploy/vm-power.md)
  - your home IP address [is allowed](../iac/build-an-environment.md#update-your-home-ip-address)

## Run the checks

From the repo root:

```bash
scripts/piv.sh stg01
```

Use the environment you deployed: `dev`, `stg01`, `stg02` or `prod01`. The first run takes a minute longer, because it installs the browser test tools.

On prod, publish the release only after `result: PASS`.

## Read the result

Each check prints one row:

```text
app      PASS  ssh: connected
app      FAIL  dsv-app: running, unhealthy
result: FAIL (1 failed)
```

| Result | Meaning |
| --- | --- |
| `PASS` | Healthy |
| `FAIL` | There's a problem, or the check couldn't run |
| `SKIP` | The check doesn't apply. Only on `dev`, which has no VM or HTTPS |

**Fix the first `FAIL` first.** Rows that say `not run: ...` failed because of an earlier one.

| Exit code | Meaning |
| --- | --- |
| 0 | Nothing failed |
| 1 | At least one check failed |
| 2 | Wrong usage |
| 130 | You stopped it with Ctrl+C |

## Find the logs

The last line prints the folder: `~/.cache/dsv-piv/<env>/<UTC time>/`.

| File | Holds |
| --- | --- |
| `summary.txt` | The rows and the result |
| `<check>.log` | One check's full output, like `ssh.log` |
| `browser/<test file>/` | Screenshots and HTML of failed browser tests |

The full logs can hold IDs and IP addresses. Share only `summary.txt`, and read it first.

## Fix common FAILs

### Azure and SSH

| Text | Fix |
| --- | --- |
| `VM power: VM is off (...)` | [Start the VM](../deploy/vm-power.md), wait a few minutes, then rerun |
| `VM power: can't read it, see azure.log` | Read `azure.log`. `ResourceNotFound` means there's no VM: [build it](../iac/build-an-environment.md#build-the-environment) |
| `VM power: missing from ~/.config/dsv/<env>.env ...` | Fill in the [settings](../iac/build-an-environment.md#before-you-begin) it names |
| `VM power: ~/.config/dsv/<env>.env is mode ...` | `chmod 600 ~/.config/dsv/<env>.env` |
| `ssh: no entry for ...` | `make dsv-vms env=<env>` |
| `ssh: can't connect ...` | If your home IP address changed, [update it](../iac/build-an-environment.md#update-your-home-ip-address). If not, read `ssh.log` |

### Containers and data

| Text | Fix |
| --- | --- |
| `<service>: running, unhealthy`, `exited` or `no container` | On the VM, in `~/DineSafeViz`: `docker compose logs --tail 50 <service>`. Fix the cause, then deploy again |
| `version: ..., but dsv_ref is ...` (prod) | Run `git pull` on `main` and rerun. If it still fails, check the **Release deploy** run. After a rollback, it fails until `dsv_ref` in `infra/ansible/dsv/inventories/prod01/group_vars/all.yml` names the version you rolled back to |
| `version: ... isn't a commit on origin/main` (stg) | Deploy `main` again |
| `last pipeline run: exit-code, ...` | On the VM: `journalctl -u dsv-pipeline.service -n 50` |

### Isolation and the site

| Text | Fix |
| --- | --- |
| `unit files: not the ones in this checkout: ...` | `make dsv-vms env=<env>`. If it lists `dsv-imds-block.service`, Docker restarts and the site goes down briefly |
| `IMDS from a container: reachable. ...` | A container can get the VM's Azure tokens. On the VM: `sudo systemctl restart dsv-imds-block`. Docker restarts too. Then rerun |
| `/healthz: expected 200, got ...` | Fix any `app` row first. If there are none, check the `dsv-tunnel` logs on the VM |
| `test_<name>: <failed tests>` | Read `test_<name>.log` and the screenshots. The tests come from your checkout, so on prod, a test for an unreleased change can fail |
