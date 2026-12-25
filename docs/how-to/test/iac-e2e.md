# Run the infrastructure test on stg02

`make dsv-iac-e2e` builds `stg02` from nothing on real Azure, deploys the app, tests it, then destroys it. It proves an infrastructure change works before it reaches `stg01` or `prod01`.

<!-- prettier-ignore -->
> [!NOTE]
> This costs about $0.10 to $0.25 CAD a run. A `stg02` that's left running after a failure costs about $0.30 CAD a day.

## When to run it

Only when the issue or PR has the `iac-e2e` label, or when the owner asks. For every other infrastructure change, run `make dsv-check`, which is free.

## Before the first run

Once per workstation:

1. Create `~/.config/dsv/stg02.env` and `infra/terraform/dsv/envs/stg02/backend.hcl`. See [Build an environment](../iac/build-an-environment.md#before-you-begin). Never commit them.
1. Install Ansible: `make dsv-tools`.

## Run it

```bash
make dsv-iac-e2e
```

Only one run can go at a time. A second one waits for up to 90 minutes.

| Exit code | Meaning | `stg02` is |
| --- | --- | --- |
| 0 | Passed | Destroyed |
| 1 | A step failed | Kept, so you can debug it |
| 2 | Wrong usage | Unchanged |
| 4 | Another run still holds the lock | Unchanged |
| 130 | You stopped it with Ctrl+C | Kept |

## Clean up after a failed run

1. Read the log of the step that failed, in `~/.cache/dsv-iac-e2e/logs/<UTC time>/`. Browser screenshots are in its `browser` folder.
1. When you're done, destroy `stg02`:

   ```bash
   make dsv-iac-e2e-clean
   ```

## What it does

```mermaid
flowchart LR
    clean["Destroy any<br/>leftovers"] --> build["Build:<br/>dsv-infra,<br/>dsv-vms"]
    build --> deploy["Deploy<br/>the app"]
    deploy --> rerun["Run both again:<br/>nothing may<br/>change"]
    rerun --> test["Check state for<br/>secrets, run<br/>browser tests"]
    test --> destroy["Destroy, then<br/>check it's gone"]
```

- It only ever touches `stg02`, whatever `env` is set to in your shell. Don't change `stg02` by hand: the next run wipes it.
- If it can't tell whether `stg02` is empty, it stops and destroys nothing.
- It waits at least 5 minutes after the last destroy, so that Azure can finish. To change that, set `DSV_IAC_E2E_RECREATE_WAIT`, in seconds.
- It skips the search and restaurant tests. Right after a deploy, search has timed out on `stg02`'s 1 GiB VM. `make dsv-e2e` still runs them.

## Check the state of any environment

The test's own checks are read-only and work on every environment:

```bash
infra/scripts/dsv-env.sh <env> infra/scripts/dsv-state-check.sh empty|gone|secrets
```

| Check | Passes when |
| --- | --- |
| `empty` | No Terraform state holds a resource |
| `gone` | `empty` passes, and the resource group doesn't exist |
| `secrets` | No Terraform state holds a secret value. A failure names the secret, not its value |

Exit code 0 means clean, 10 means it found something, and anything else means it couldn't check.
