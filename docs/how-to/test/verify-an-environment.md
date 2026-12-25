# Verify an environment after a deploy

Run `scripts/piv.sh` after every deploy. It checks Azure, the containers, the
data, the VM's network isolation and the public site. It only reads: it changes
nothing on the VM or in Azure.

## What you need first

- An up-to-date checkout of `main`. The version check compares the VM with it:

  ```bash
  git switch main && git pull
  ```

- For `dev`: Docker, and the dev stack running (`scripts/deploy.sh dev`)
- For a VM env (`stg01`, `stg02`, `prod01`):
  - The settings file `~/.config/dsv/<env>.env`, mode 600. See
    [Before you begin](../iac/build-an-environment.md#before-you-begin). To check it:

    ```bash
    infra/scripts/dsv-env.sh stg01 true && echo settings-ok
    ```

  - The SSH entry that `make dsv-vms env=<env>` writes on your workstation
  - The VM on: [start it](../deploy/vm-power.md) if it's off
  - Your home IP allowed: the VM only accepts SSH from `TF_VAR_home_ip` in the settings file

The first run also installs the browser test tools, which takes a minute.

## Run it

From the repo root, pick the environment you deployed:

```bash
scripts/piv.sh dev
scripts/piv.sh stg01
scripts/piv.sh prod01
```

- `stg02` works too, while it exists.
- On prod, publish the release only after `result: PASS`.

## Read the result

Each check prints one row: its group, its result, and what it found.

```text
app      PASS  ssh: connected
app      FAIL  dsv-app: running, unhealthy
result: FAIL (1 failed)
```

| Result | Meaning |
| --- | --- |
| `PASS` | The check ran and is healthy |
| `FAIL` | The check found a problem, or couldn't run |
| `SKIP` | The check doesn't apply. Only on `dev`, which has no VM or HTTPS |

- A failed check doesn't stop the later ones.
- **Fix the first FAIL first.** Rows that say `not run: ...` failed because of an earlier one.
- The `result:` line sums it up: `result: PASS`, or `result: FAIL (<n> failed)`.

| Exit code | Meaning |
| --- | --- |
| 0 | Nothing failed |
| 1 | At least one check failed |
| 2 | Wrong usage |
| 130 | You stopped it with Ctrl-C |

## Find the logs

The last line prints the folder: `~/.cache/dsv-piv/<env>/<UTC time>/`.

- `summary.txt`: the rows and the result line
- `<check>.log`: each check's full output, like `ssh.log` or `test_search.log`
- `browser/<test file>/`: screenshots and page HTML of failed browser tests

The full logs can hold IDs and IP addresses. Share only `summary.txt`, and read it first.

## Fix common FAILs

| FAIL text | Fix |
| --- | --- |
| `VM power: VM is off (...)` | [Start the VM](../deploy/vm-power.md), wait a few minutes, then rerun |
| `VM power: can't read it, see azure.log` | Read `azure.log`. `ResourceNotFound` means the VM doesn't exist: [build it](../iac/build-an-environment.md#build-the-environment) |
| `VM power: missing from ~/.config/dsv/<env>.env (or the environment): ...` | The settings file is missing or incomplete. Fill in the [settings](../iac/build-an-environment.md#before-you-begin) it names |
| `VM power: ~/.config/dsv/<env>.env is mode ...` | `chmod 600 ~/.config/dsv/<env>.env` |
| `ssh: no entry for ... Run make dsv-vms env=<env>` | Run that command. It writes the SSH entry |
| `ssh: can't connect. Your home IP may have changed, see ssh.log` | If your IP changed, update `TF_VAR_home_ip` in the settings file, then run `make dsv-infra env=<env>`. If not, read `ssh.log` |
| `<service>: running, unhealthy`, `<service>: exited` or `<service>: no container` | On the VM, in `~/DineSafeViz`: `docker compose logs --tail 50 <service>`. Fix the cause, then deploy again |
| `version: ..., but dsv_ref is ...` (prod) | Run `git pull` on `main`, then rerun. If it still fails, the deploy didn't finish: check the **Release deploy** run. After a rollback it fails until `dsv_ref` in `infra/ansible/dsv/inventories/prod01/group_vars/all.yml` matches the version you rolled back to |
| `version: ... isn't a commit on origin/main` (stg) | Deploy `main` again. A commit that's only behind `main` still passes |
| `last pipeline run: exit-code, started ...` | On the VM: `journalctl -u dsv-pipeline.service -n 50` |
| `unit files: not the ones in this checkout: ...` | The VM has old systemd units: a deploy doesn't install them. Run `make dsv-vms env=<env>`. If `dsv-imds-block.service` is listed, it restarts Docker, so the site goes down briefly |
| `IMDS from a container: reachable. ...` | A container can get the VM's Azure tokens. On the VM: `sudo systemctl restart dsv-imds-block`. It restarts Docker too, so the site goes down briefly. Then rerun |
| `/healthz: expected 200, got ...` | Fix any `app` FAIL first. If there are none, check the `dsv-tunnel` logs on the VM |
| `test_<name>: <failed tests>` | Open `test_<name>.log` and the screenshots in `browser/test_<name>/`. The tests come from your checkout, so on prod a test for an unreleased change can fail |
