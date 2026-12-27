# Deploy to prod

Release a version that works on stg, and deploy it to `prod01`. Prod only runs `vX.Y.Z` tags.

```mermaid
flowchart LR
    pr["1. Merge the<br/>release PR"] --> promote["2. rel-promote.yml<br/>tags main, runs CI"]
    promote --> approve{"3. You<br/>approve"}
    approve --> deploy["rel-deploy.yml<br/>verify, snapshot,<br/>deploy"]
    deploy --> piv["4. scripts/piv.sh<br/>prod01"]
    piv --> publish["5. rel-prod.yml<br/>publishes the notes"]
```

The examples release `0.10.0`. To run a workflow from the browser instead of `gh`, open **Actions** > the workflow > **Run workflow**.

## Before you begin

- The change works on `stg01`.
- `prod01` is built and has the app on it. See [Build an environment](../iac/build-an-environment.md).

## 1. Merge the release PR

Bump both files to the new version. The draft release shows which version is next: `gh release list --limit 3`

| File | Value |
| --- | --- |
| `src/dsv-app/VERSION.txt` | `0.10.0` |
| `dsv_ref` in `infra/ansible/dsv/inventories/prod01/group_vars/all.yml` | `v0.10.0` |

## 2. Promote the release

```bash
gh workflow run rel-promote.yml -f release_version=0.10.0
```

It tags `main`, runs CI on the tag, then starts the deploy. If CI fails, nothing is deployed: fix it on `main` and release the next patch version. Never move a tag.

## 3. Approve the deploy

1. Open **Actions** > **Release deploy** > the waiting run.
2. On its **Summary**, check that the commit is the one you want to release.
3. Select **Review deployments**, tick `prod01`, then select **Approve and deploy**.

The run then verifies the images' signatures, takes a snapshot of the OS disk, and runs `scripts/deploy.sh` on the VM. If the verification or the snapshot fails, nothing is deployed.

## 4. Verify the site

From your workstation, on an up-to-date `main`:

```bash
make dsv-vms env=prod01    # only if deploy/systemd/ or infra/ansible/ changed
scripts/piv.sh prod01
```

Continue only after `result: PASS`. If a check fails, see [Verify an environment](../test/verify-an-environment.md#fix-common-fails).

## 5. Publish the release notes

```bash
gh workflow run rel-prod.yml -f release_version=0.10.0
gh release view v0.10.0      # no longer a draft
```

## Roll back

Deploy the previous version, then approve the run:

```bash
gh workflow run rel-deploy.yml -f release_version=0.9.0
```

- The site keeps its data, because every version uses the same database volume.
- After the deploy, purge Cloudflare's cache: in the dashboard, open **Caching** > **Configuration**, then select **Purge Everything**.
  - Static files are cached for a year under `?v=<file time>`, and the old version brings back its old URLs. A request for one during the upgrade can have cached the newer file under it.
- Set `dsv_ref` back to that version too. Until you do, `scripts/piv.sh prod01` fails its version check.
- The workflow can't deploy `v0.8.0` or older. Set `dsv_ref` to that version and run `make deploy-dsv-app env=prod01`.

## Retry, or deploy by hand

- **Retry:** `gh workflow run rel-deploy.yml -f release_version=0.10.0`
- **By hand:** `make deploy-dsv-app env=prod01` deploys the version in `dsv_ref`. It takes no snapshot and verifies no signatures, so use it only when GitHub is down.

## Check an image's signature yourself

```bash
gh attestation verify oci://ghcr.io/im-kenough/dsv-app:main -R im-kenough/DineSafeViz \
  --signer-workflow im-kenough/DineSafeViz/.github/workflows/ci.yml
```

## Troubleshooting

### Before the deploy

| Error | Fix |
| --- | --- |
| `VERSION.txt on main is '...'` | Merge the release PR, or use the version on `main`. |
| `Tag v0.10.0 already exists` | Use the next patch version. |
| `Tag v0.10.0 doesn't exist` | Run step 2 first. |
| `No draft release v0.10.0` | Check `gh release list`. If it's already published, there's nothing to do. |
| `Image ... not found in GHCR`, or `... isn't published` | CI on the tag is still running, or failed: `gh run list --branch v0.10.0` |

### During the deploy

| Error | Fix |
| --- | --- |
| `can't verify that ci.yml built and signed ...` | GitHub or Sigstore may be down, so rerun later. If the image isn't signed, release a new patch version. |
| `... in GHCR, but the verified image is ...` | The image tag changed during the deploy. Rerun it. |
| `v... is too old for this workflow` | See [Roll back](#roll-back). |
| `Snapshot the OS disk` fails with `AuthorizationFailed` | GitHub's login lacks the snapshot role. Run `make dsv-infra env=prod01`. |
| The run fails and the VM is off | [Start the VM](vm-power.md), then rerun. |
| `can't read dsv-dhi-...`, or `can't log in to dhi.io` | Fix `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/prod01.env`, run `infra/scripts/dsv-env.sh prod01 infra/scripts/dsv-put-dhi-login.sh`, then rerun. |

### On the VM

Connect with `ssh vm-dsv-prod01-cac-001`, then `cd ~/DineSafeViz`.

| Error | Fix |
| --- | --- |
| `the checkout has local changes` | Run `git status`, then discard the changes. |
| `pipeline: recent/ is empty` | `./scripts/pipeline.sh prod01 ingest`, then rerun the deploy. |
| `pipeline: historical/ has no complete folder` | `./scripts/pipeline.sh prod01 ingest --historical`, then rerun. |
| `a container reached IMDS` | `sudo systemctl restart dsv-imds-block`, then rerun. It restarts Docker, so the site goes down briefly. |
| The deploy fails and prints `dsv-tunnel` | Check `dsv-tunnel-token` in `kv-dsv-prod01-cac-001`. |
| SSH times out | [Update your home IP address](../iac/build-an-environment.md#update-your-home-ip-address). |
