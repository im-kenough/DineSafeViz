# About the delivery pipeline

How a change gets from a pull request to stg and prod, and why it works this way. For the exact jobs and checks, see [Continuous integration](../ref/4-ci.md).

```mermaid
flowchart TB
    pr["Pull request<br/>lint, tests, scans"] -->|merge| main["Push to main"]
    main --> build["Build and scan<br/>both images"]
    build --> sign["Push to GHCR,<br/>then sign"]
    sign --> stg["Deploy to stg01<br/>automatic"]
    stg -->|"you promote it"| tag["Tag vX.Y.Z<br/>CI runs again"]
    tag --> gate{"You approve"}
    gate --> snap["Snapshot<br/>the OS disk"]
    snap --> prod["Deploy to prod01"]
```

## Stg is automatic, prod needs a person

Stg exists to find problems, so every merge goes there with no one in the way. Prod has visitors, so a deploy waits for an approval.

The approval is for one commit, not for a version number. If someone moves the tag afterwards, the deploy stops.

## The image that was scanned is the image that runs

Rebuilding an image can give a different result, even from the same code. So CI builds each image once and passes that same image along:

1. `build-scan` builds and scans it.
2. `publish-images` pushes that exact image, and signs it.
3. `deploy.sh` runs it by digest, which is a fingerprint of its content. A tag can be moved to another image, but a digest can't.

## Signatures prove where an image came from

Anyone with push access to the registry could upload an image. Signatures close that gap. Before a deploy touches the VM, `scripts/verify-images.sh` checks that `ci.yml` built both images from the commit being deployed.

- CI signs two things: the **build provenance** (which repository, commit and run built it) and the **SBOM** (the list of packages inside).
- The `X.Y.Z` tag is pushed last. If it exists, the image is signed.
- Signatures go to a public log and can't be deleted. Never sign by hand, because that can put your email address in the log. CI also removes package maintainers' names and email addresses from the SBOM.

Versions up to 0.9.0 are from before signing. They still deploy, with a warning, so a rollback works.

## Deploys need no open port

GitHub deploys through Azure Run Command, which reaches the VM through Azure instead of the network. The VM needs no SSH from GitHub, and GitHub stores no key.

- GitHub logs in with OIDC, a short-lived token that Azure trusts only from this repository's environment.
- Each environment has its own login, which reaches only that environment's resource group.

The trade-off is that Run Command returns only the last 4 KB of output, and reports success even when the script fails. The workflow works around that by printing the script's exit code and checking it.

## A deploy that can't finish leaves the old version running

`deploy.sh` does its checks before it changes anything: the images exist, the checkout is clean, and the digests match. If the data load fails, the site keeps serving the data it has.

Prod also gets a snapshot of the OS disk first, as the way back if a release damages the database. Only the newest three are kept.

## Known limits

- A deploy by hand on a VM, or with `make deploy-dsv-app`, skips the signature check.
- Only the provenance is checked at deploy time, not the SBOM.
- If GitHub or Sigstore is down, publishing and deploying stop.
