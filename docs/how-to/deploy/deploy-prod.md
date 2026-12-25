# Deploy to prod


1. Bump and promote the release version
   - merge a PR that bumps both:
     - src/dsv-app/VERSION.txt
     - `dsv_ref` in infra/ansible/dsv/inventories/prod01/group_vars/all.yml
   - https://github.com/im-kenough/DineSafeViz/actions/workflows/rel-promote.yml
     - run workflow
     - version to release = the version you just bumped
     - click Run workflow
2. Approve the deploy. Until you do, prod keeps running the old version
   - https://github.com/im-kenough/DineSafeViz/actions/workflows/rel-deploy.yml
     - open the waiting run
     - Review deployments, tick `prod01`, click Approve and deploy
     - wait for it to finish
3. Review and test prod deployment
   - if the release changed `deploy/systemd/` or `infra/ansible/`: run `make dsv-vms env=prod01`. A deploy doesn't install those
   - run `scripts/piv.sh prod01`
   - continue only after `result: PASS`

4. Sign off and publish release
   - set the release notes from draft to publish
     - https://github.com/im-kenough/DineSafeViz/actions/workflows/rel-prod.yml
     - Click Run Workflow
     - Version= release version
     - Click Run workflow

---


Prod only runs `v*` tags. Release a `main` commit only after it works on stg.

## Scripts

- `scripts/deploy.sh`: confirms the tag is on the approved commit and its images are in GHCR
  and are the ones `rel-deploy.yml` verified, checks out the tag, writes `.env` from Key Vault, starts the stack, migrates and loads data,
  then smoke-tests it. `rel-deploy.yml` runs it on the VM.

## Prerequisites

- The prod01 VM is built and the app is on it, see
  [Cut over prod](../iac/cut-over-prod01.md).

## 1. Promote the release

First merge the release PR. It bumps `src/dsv-app/VERSION.txt` and `dsv_ref`
in `infra/ansible/dsv/inventories/prod01/group_vars/all.yml`.

```bash
gh release list --limit 3    # next version is on the draft
gh workflow run rel-promote.yml -f release_version=0.5.0
gh run list --workflow ci.yml --branch v0.5.0   # find the CI run on the tag; retry if empty
gh run watch <run-id>        # wait for it to finish
```

- `rel-promote` stays running until CI passes, then starts `rel-deploy.yml`.
- `rel-promote` checks that `release_version` matches `VERSION.txt` on
  `main` and that the tag doesn't exist, tags `main` as `v0.5.0`, and
  starts `ci.yml` on the tag.
- `ci.yml` builds and scans the images, pushes `0.5` to GHCR, signs them, then
  pushes `0.5.0`. The release stays a draft until step 4.
- If a check fails, nothing is pushed. Fix it on `main` and release a new patch
  version. Never move a tag.
- If only the signing fails, `0.5.0` isn't pushed. Rerun the failed jobs.

## 2. Approve the deploy

- Open the run's **Summary**: it links the commit you're about to deploy. Check
  it's the one you released. If the tag moves to another commit after that, the
  deploy stops. A commit that isn't on `main` never gets to the approval.
- **Actions** > **Release deploy** > the waiting run > **Review deployments** >
  tick `prod01` > **Approve and deploy**
- First it verifies that `ci.yml` built and signed both images from that commit. If that fails, nothing is
  deployed. Versions up to 0.9.0 aren't signed, so they only get a warning.
- Then it snapshots the OS disk, as
  `snap-dsv-prod01-cac-001-v0.5.0-<date>-<time>` in `rg-dsv-prod01-cac-001`.
  If that fails, nothing is deployed.
- Last, it runs `scripts/deploy.sh prod01 v0.5.0` on the VM through Azure Run
  Command. No SSH.
- After a good deploy it deletes all but the newest three of its snapshots.
- To retry, or to deploy a version again:

  ```bash
  gh workflow run rel-deploy.yml -f release_version=0.5.0
  ```

- By hand instead, from your workstation: `make deploy-dsv-app env=prod01`. It
  deploys the `dsv_ref` version, takes no snapshot and doesn't verify signatures.

## 3. Verify

From your workstation, on an up-to-date `main`:

```bash
make dsv-vms env=prod01    # only if deploy/systemd/ or infra/ansible/ changed
scripts/piv.sh prod01
```

- A deploy updates the app, not the VM's systemd units. `piv.sh` fails with
  `unit files: not the ones in this checkout` when they're old.

- Publish only after it ends with `result: PASS`.
- If a check fails, see [Verify an environment](../test/verify-an-environment.md#fix-common-fails).

## 4. Publish the release

Only after step 3 ends with `result: PASS`:

```bash
gh workflow run rel-prod.yml -f release_version=0.5.0
gh release view v0.5.0       # no longer a draft
```

- `rel-prod` checks that the tag, the draft and both GHCR images exist, puts
  the `rel-notes-summary.yml` summary on top of the notes, and publishes the
  release.
- If the summary fails, it still goes ahead, without the summary.

## Roll back

Deploy the previous version, then approve the run:

```bash
gh workflow run rel-deploy.yml -f release_version=0.4.0
```

- The site keeps its data: every version uses the same database volume.

## Troubleshoot

| Error | Fix |
| --- | --- |
| `usage: deploy.sh ...` | Use a full `vX.Y.Z` tag. |
| `tag v0.5.0 doesn't exist` | Run rel-promote (step 1). |
| `VERSION.txt on main is '...', not '0.5.0'; merge the release PR first.` | Merge the release PR, or use the version on `main`. |
| `Tag v0.5.0 already exists. Pick a new version; ...` | Use the next patch version. Never move a tag. |
| `No draft release v0.5.0 (already published, or missing).` | Check `gh release list`. If it's already out, there's nothing to do. |
| `Image ... not found in GHCR. Did CI finish on the tag?` | Wait for `ci.yml` on the tag, or fix it and release a new patch version. |
| `... isn't published` | `ci.yml` is still running on the tag, or failed. Check `gh run list --branch v0.5.0`. |
| `can't verify that ci.yml signed ...` | GitHub or Sigstore may be down: rerun later. If the image really isn't signed, release a new patch version. |
| `... in GHCR, but the verified image is ...` | The tag changed during the deploy. Rerun it. |
| `v... is too old for this workflow` | The version you picked is v0.8.0 or older. Set `dsv_ref` to it and run `make deploy-dsv-app env=prod01`. |
| `Snapshot the OS disk` fails with `AuthorizationFailed` | GitHub's login has no snapshot role yet. Run `make dsv-infra env=prod01`. |
| Release deploy fails and the VM is off | Start it with [VM power](vm-power.md), then rerun. |
| `the checkout has local changes` | `git status` on the VM, then discard the changes. |
| `pipeline: recent/ is empty` | `./scripts/pipeline.sh prod01 ingest` on the VM, then rerun. |
| `pipeline: historical/ has no complete folder` | `./scripts/pipeline.sh prod01 ingest --historical`, then rerun. |
| `a container reached IMDS` | `sudo systemctl restart dsv-imds-block`, then rerun. It restarts Docker too, so the site goes down briefly. |
| `can't read dsv-dhi-...` or `can't log in to dhi.io` | Fix `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/prod01.env`, run `infra/scripts/dsv-env.sh prod01 infra/scripts/dsv-put-dhi-login.sh`, then rerun. |
| `failed to fetch anonymous token` for `dhi.io` | The first deploy that switches to these images still runs the old `deploy.sh`, which doesn't log in. The site hasn't changed. Rerun it once. |
| Fails with `dsv-tunnel` logs | Check `dsv-tunnel-token` in `kv-dsv-prod01-cac-001`. |
| SSH times out | Home IP changed, see [this guide](../../../docs/archived/docs/how-to/azure-vm/troubleshoot-home-ip-change.md). |
