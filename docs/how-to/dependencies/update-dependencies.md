# Update dependencies

Change a pinned version by hand, or set up the `dhi.io` login. Dependabot does the rest: see [what it updates](../../ref/20-dependencies.md#what-dependabot-updates).

Before you pick a version, check the [version standards](../../ref/20-dependencies.md#version-standards).

## Update a Python package

Each `requirements*.in` file lists the packages we chose. The `.txt` file beside it is the lock, with every package and its hashes.

1. Change the version in the `.in` file.
1. In a throwaway Python 3.14 virtual environment, install the lock tool:

   ```bash
   python3.14 -m venv /tmp/pip-tools && /tmp/pip-tools/bin/pip install pip-tools
   ```

1. From the folder of the `.in` file, rebuild its lock:

   ```bash
   PIP_UPLOADED_PRIOR_TO=P7D /tmp/pip-tools/bin/pip-compile --generate-hashes --strip-extras \
     --output-file=requirements.txt requirements.in
   ```

   `P7D` skips releases from the last 7 days, like Dependabot does. Use the matching names for the other files, such as `requirements-ci.in`.

## Update an Ansible collection

1. Change the version in `infra/ansible/requirements.yml`.
1. Run `make dsv-tools`.
1. If you changed `azure.azcollection`, `make dsv-tools` fails until you rebuild its lock. The command is at the top of `infra/ansible/requirements-azcollection.lock`.

## Update a Terraform provider

1. Change the version in the stack's `versions.tf`.
1. Update the lock file. For example, for `10-infra`:

   ```bash
   terraform -chdir=infra/terraform/dsv/10-infra init -backend=false -upgrade
   ```

1. Run `make dsv-check`.
1. Before you merge, plan it against an environment: `make dsv-plan env=stg01 stack=10-infra`.

## Update an image

1. Find the tag on the image's [tags page](../../ref/20-dependencies.md#container-images).
1. Get its digest. For example:

   ```bash
   docker buildx imagetools inspect dhi.io/nginx:<tag> --format '{{.Manifest.Digest}}'
   ```

1. Replace the tag and the digest together, everywhere the image is pinned.
1. Test it: `make dsv-e2e`.

## Set up the dhi.io login

You need a free Docker account and a read-only [access token](https://app.docker.com/settings/personal-access-tokens).

1. **Workstation:** run `docker login dhi.io` once.
1. **GitHub:** add `DHI_USERNAME` and `DHI_TOKEN` twice, as Actions secrets and as Dependabot secrets.
1. **VMs:** put `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/<env>.env`, then run:

   ```bash
   make dsv-infra env=<env>
   ```

   This copies the login to the environment's Key Vault. The next deploy uses it.
