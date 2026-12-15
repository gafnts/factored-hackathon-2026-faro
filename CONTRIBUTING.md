# Contributing

This guide takes you from a fresh clone to a working setup for whichever part of the project you're touching. The repo holds the Python package, the web app, and the Terraform infrastructure for Faro, which runs on AWS in two environments: `local`, for iterating from a laptop, and `prototype`, the hosted environment anyone can open at [faro.gabriel.com.gt](https://faro.gabriel.com.gt).

Setup commands are idempotent, so re-running one after a failure is always safe, and `make doctor` tells you at any point which steps are done and which are left.

## Contents

- [Pick your path](#pick-your-path)
- [How the project ships](#how-the-project-ships)
  - [Environments](#environments)
  - [Branches](#branches)
  - [Guardrails](#guardrails)
- [Setup](#setup)
  - [1. Install the toolchain](#1-install-the-toolchain)
  - [2. Restore the dataset](#2-restore-the-dataset)
  - [3. Deploy your own copy](#3-deploy-your-own-copy)
- [Reproduce the results](#reproduce-the-results)
- [Day-to-day workflow](#day-to-day-workflow)
  - [Make a change](#make-a-change)
  - [Run the quality gates](#run-the-quality-gates)
  - [Iterate on infrastructure](#iterate-on-infrastructure)
  - [Evaluate](#evaluate)
  - [Promote to prototype](#promote-to-prototype)
  - [Record decisions](#record-decisions)
- [Troubleshooting](#troubleshooting)
- [Teardown](#teardown)
- [Reference](#reference)
  - [Configuration](#configuration)
  - [What's pinned](#whats-pinned)
  - [Files](#files)

---

## Pick your path

Most contributions need no AWS access at all. Find the row that matches what you want to do:

| You want to | You need | Follow |
|---|---|---|
| Change code, tests, or docs | Only the toolchain | [Step 1](#1-install-the-toolchain) |
| Explore or process the organizers' dataset | A copy of it, since it can no longer be downloaded | [Steps 1 and 2](#2-restore-the-dataset) |
| Run the whole stack in your own AWS account | Admin access to an AWS account, and your own fork of this repository | [Steps 1 and 3](#3-deploy-your-own-copy), plus step 2 when you need the data |
| Check our reported numbers | The toolchain to start; a copy of the dataset and your own stack for the later checks | [Reproduce the results](#reproduce-the-results) |

No path depends on our AWS account or credentials. Resource names are derived from the account you sign in to, so a second copy of the project never collides with the first.

Found a vulnerability? Don't open an issue or a pull request: report it privately, as [SECURITY.md](SECURITY.md) says.

---

## How the project ships

### Environments

| Environment | Deployed by | When | Purpose |
|---|---|---|---|
| `local` | You, from your laptop | When you run `make apply` | Iterating on infrastructure |
| `prototype` | GitHub Actions | On every promotion, a merge to `main` | The hosted prototype, open to visitors |

Both live in the same AWS account. Each has its own Terraform state file, its own deploy role, and its own `Environment=<env>` tag, and a deploy role is denied any resource tagged for the other environment. `prototype` runs on synthetic data and mock banking tools, and is deliberately not called production.

> [!NOTE]
> Tag-based isolation is partial: it doesn't reach untagged resources, or actions that ignore resource tags (S3 object reads and writes among them). The state bucket, and each environment's own buckets and CloudFront functions, are covered by explicit denies instead (see [Guardrails](#guardrails)). A separate AWS account per environment is the standard boundary, and where a project with real customers should start. We keep one account by choice: the gap is between our own development stack and a prototype on synthetic data, and closing it now would mostly mean moving a running environment between accounts.

### Branches

Feature branches merge into `develop`, which runs the quality gates and deploys nothing. A commit lands on `develop` only once the gates have passed on it, so even a small docs change goes through a PR. `main` mirrors what is live on `prototype` and only accepts merges from `develop`, so promoting is a deliberate step and a half-finished feature never reaches the prototype by accident. `develop` is the default branch: fresh clones start on it and new PRs target it, Dependabot's included, so only a promotion picks `main`.

```mermaid
flowchart LR
    feature[Feature branch] -->|PR| develop[develop]
    develop -->|CI runs| qualityGates{{Quality gates}}

    develop -->|PR| main[main]
    main -->|CI plans prototype| planPrototype{{Plan prototype}}
    planPrototype -->|merge| applyPrototype[CI applies, verifies, and checks prototype]
    applyPrototype -->|make release| release[Tag and release]
```

### Guardrails

The operations that can hurt are hard to trigger by mistake:

| Risk | What stops it |
|---|---|
| Applying or destroying `prototype`, or deploying its site, from a laptop | `make` refuses without `I_KNOW=1`; CI owns `prototype` |
| A `local` target running as your admin profile | `make` refuses the targets that deploy or test `local` while `AWS_PROFILE` is unset, instead of falling back to the default profile |
| `make destroy` hitting the wrong environment | It requires an explicit `ENV`, and each environment keeps its own Terraform working directory (`infra/.terraform/<env>`), which it checks against that environment's backend |
| Unfinished work reaching the prototype | A workflow fails any PR into `main` that doesn't come from `develop`, or whose release isn't cut |
| A commit that skipped the gates | `develop`'s ruleset requires `Pre-commit (all stages)`, `Regression set (in process)`, and `Known advisories` on every commit it takes, merged or pushed, and blocks force pushes and deletion; no one bypasses it |
| A dependency with a known advisory reaching the prototype | `Known advisories` checks both lockfiles on every PR, every push, and every week, and `main` and `develop` require it; an advisory we accept is listed in `osv-scanner.toml` with a reason and an end date at most 90 days away ([ADR-0010](docs/adr/0010-gate-merges-on-advisories.md)) |
| Deploying from an unreviewed branch | The prototype deploy role only trusts jobs in the `prototype` GitHub Environment, which only `main` can use |
| Write credentials on pull requests | PR plans run under a read-only role, without taking the state lock; the plan's comment is posted by a job with no AWS credentials |
| Build code running with a deploy role | The build job, which runs `make build` and the web app's install and build, holds no credentials; the plan and apply jobs download what it made and run only Terraform, the AWS CLI, jq, and git ([ADR-0009](docs/adr/0009-release-checked-deploys.md)) |
| A deploy that runs something other than its build, or breaks the chat or the guest entry | `make verify` compares what each Lambda and the Runtime run with the build's zips, and `make smoke` asks about the smoke user's cards and enters as a guest; either failing turns the run red, and a red run gets no release |
| A release tag that moves | Releases are immutable once published, and a ruleset lets only administrators create, move, or delete a `v*` tag |
| CI changing its own permissions | `infra/iam/` is applied by hand with admin credentials; the deploy roles are denied IAM changes to themselves, and every role they create must carry a permissions boundary that excludes IAM |
| One environment touching another's state | Each role is denied every other prefix in the state bucket (including the IAM and dataset roots'), and any change to the bucket itself; the roles they create are denied the bucket entirely |
| One environment writing another's site, zips, or staff allowlist | Each deploy role, and every role it creates, is denied the other environment's buckets, CloudFront functions, and Parameter Store entries by name, since S3 object writes ignore tags, functions can't carry them, and the allowlist's entries are written untagged |
| Deleting shared state | `iam-destroy` and `dataset-destroy` need `I_KNOW=1`, `dataset-destroy` stops while the data bucket holds anything, and `make teardown` makes you type the bucket name |
| Secrets in commits | `gitleaks` and `detect-private-key` run on every commit, and `gitleaks-history` rescans the full history on every push and in CI |
| The model key reaching state, plans, or CI | The IAM root creates each environment's secret empty, `make model-key` stores the key from your `.env`, and the stack only looks the secret up by name ([step 3.7](#37-verify-and-deploy-local)) |
| The dataset changing under an evaluation | `make data` checks every file against `dataset.lock` and copies in only files that match it, and the data bucket rejects any write that would overwrite a snapshot |

---

## Setup

### 1. Install the toolchain

[mise](https://mise.jdx.dev/getting-started.html) installs the tools that build and check Faro (Python, uv, Node.js, pnpm, Terraform, tflint, trivy, and osv-scanner) at the versions `mise.toml` pins, and checks each download against `mise.lock`. Install mise 2026.10.19 or later, activate it in your shell, and trust the repository's config once:

```bash
echo 'eval "$(mise activate zsh)"' >> ~/.zshrc   # For another shell, see mise's guide
mise trust                                      # In the repository, from a new shell
```

Editors and scripts that don't start an interactive shell find the tools through mise's shims: add `eval "$(mise activate zsh --shims)"` to `~/.zshenv`. nvm, pyenv, or tfenv can stay installed; in the repository, mise's tools come first on the `PATH`.

Besides mise:

| Tool | Version | Needed for |
|---|---|---|
| [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/install-cliv2.html) | Recent (2.37 works) | Steps 2 and 3 only |
| [GitHub CLI](https://cli.github.com) | Recent | Step 3 only |
| [jq](https://jqlang.org) | Recent (1.7 works) | Step 3 only: uploading the site |
| [direnv](https://direnv.net) | Optional | Setting `AWS_PROFILE` when you enter the repo |

Then install the toolchain, the dependencies, and the hooks, and run every check once:

```bash
make install   # The toolchain, Python and web deps, both hook stages, tflint plugins
make check     # Every hook against every file, as CI's pre-commit job runs them
```

If `make check` passes, your machine runs the same tools and hooks as CI; CI also plays the regression set, which `make regression` runs locally, and checks the lockfiles for known advisories, which `make advisories` runs. Re-run `make install` after pulling changes to `mise.toml`, `pyproject.toml`, `web/package.json`, `.pre-commit-config.yaml`, or `.tflint.hcl`.

From now on, hooks run on their own:

| Stage | What runs | When |
|---|---|---|
| `pre-commit` | Hygiene checks (whitespace, YAML, merge conflicts, large files, private keys), `terraform fmt`, `tflint`, `gitleaks`, `actionlint`, `zizmor`, `shellcheck`, `pyproject-fmt`, `ruff check`, `ruff format`, `mypy`; for the web app, Prettier, ESLint, and `tsc` | On `git commit` |
| `pre-push` | `terraform validate`, `trivy`, `gitleaks-history` (the full history), `pytest` (with an 80% coverage floor); for the web app, Vitest (with the same floor) and a production build | On `git push` |

### 2. Restore the dataset

> [!IMPORTANT]
> **The dataset is no longer available.** Since late October 2026, the organizers' dataset can't be downloaded. We keep the snapshot Faro was built and evaluated on, `b3b8b248f604ef9a`, but the data isn't ours to share.
>
> What still works without it: the tests, the quality gates, and `make regression`, which run on team-written fixtures. What needs it: the pipeline, the exports, the analysis, the eval sets, and filling a stack of your own.

[`dataset.lock`](dataset.lock) lists every file of the snapshot the code is pinned to, with its size, the organizers' ETag, and a SHA-256 ([ADR-0002](docs/adr/0002-mirror-dataset-into-pinned-snapshots.md)). If you have a copy of the organizers' `data/` prefix (5.35 GB), restore it into `data/`:

```bash
make data FROM=<folder>
```

`FROM` is the folder that holds `customers.csv` and the table folders. `make data` refuses a folder that lacks any of the lock's files or holds one with the wrong size, copies only the files the lock lists into `data/snapshots/<snapshot-id>/`, and checks each one's SHA-256 before putting it in place, so your copy holds exactly the bytes the evaluation reports were computed from. A rerun copies only what's missing or damaged, and `make data` on its own checks the local copy against the lock.

With the snapshot in place, analyze it:

```bash
make analysis
```

It reads exactly the files in the lock, with no AWS access, and writes four reports to [docs/analysis/](docs/analysis/), stamped with the snapshot ID: the data quality profile, the workflow selection [ADR-0003](docs/adr/0003-choose-workflow-from-evidence.md) rules on, the card support analysis the policy cites, and the traffic analysis behind [ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md)'s capacity limits. The last three read the snapshot as of the instant the profile dates and add SVG figures; the card support and traffic analyses read development customers only. Each report carries the same numbers as JSON, publishes aggregates only (row counts under 10 suppressed), and writes the same bytes on a rerun, which takes about five minutes. `uv run python -m faro.analysis <profile|select|cards|traffic>` writes one report.

### 3. Deploy your own copy

This stands up the full stack in an AWS account you control: a Terraform state bucket, three deploy roles, the dataset bucket, the `local` environment, and CI deployments of `prototype`. It happens once per account, with admin credentials.

#### 3.1 Before you start

- Work from a GitHub repository you administer, with `origin` pointing at it: your own fork, unless you maintain this one. The prototype pipeline runs in that repository's Actions, and its CI roles trust only that repository. When you fork, untick **Copy the `develop` branch only**: CI deploys from `main`, so the fork needs both branches. On a fork, enable workflows once under the **Actions** tab; GitHub disables them on new forks.
- Sign in to the GitHub CLI with `gh auth login`. `make bootstrap` uses it to read your repository's OIDC subject, and step 3.5 to set its variables.
- Sign in to the account as an admin: `aws login`, SSO, and access keys all work. The one-time steps use the `default` profile; set `AWS_ADMIN_PROFILE` to use another.
- The account needs GitHub's OIDC provider, once per account and shared across projects. If `aws iam list-open-id-connect-providers` doesn't list `token.actions.githubusercontent.com`, create it:

  ```bash
  aws iam create-open-id-connect-provider \
    --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com
  ```

- `make doctor` should report `ok` for the admin profile, and name your repository under "GitHub repository" with an `ok` for its OIDC subject.

#### 3.2 Bootstrap the state backend

```bash
make bootstrap
```

This creates the state bucket (private, versioned, encrypted, with S3 native locking, so no DynamoDB table), regenerates the backend files, writes `infra/iam/iam.tfvars` with your principal ARN and your repository's OIDC subject prefix, and writes a `.envrc` that sets `AWS_PROFILE=banking-agent-local`. Hold off on `direnv allow` until step 3.4 creates that profile.

The bucket is named `banking-agent-tfstate-<account-id>-us-east-1-an`, in your account's [regional namespace](https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html): only your account can own that name. The script always runs as the admin profile, whatever `AWS_PROFILE` says.

The OIDC subject prefix is what the CI roles trust. The script reads it from GitHub for the repository `origin` points at, and prints it; check that it names your repository. Repositories created after 2026-07-15 carry the owner and repository IDs in it (`repo:<owner>@<owner-id>/<repo>@<repo-id>`), so it can't be written from the name alone. The names in it still follow a rename, and the roles match the whole prefix, so after renaming the repository run `make doctor`, write the prefix it prints into `iam.tfvars`, and run `make iam-apply`; until then CI can't reach AWS. To set it without the GitHub CLI, export `GITHUB_OIDC_SUBJECT_PREFIX` before running the script.

> [!NOTE]
> Deploying from a fork? The regenerated backend files name your bucket, so commit them to your fork: every clone of it then points at your state, as `make doctor` checks. CI regenerates them on its own.

#### 3.3 Create the deploy roles

```bash
make provision
```

This applies `infra/iam/`, then `infra/dataset/` (Terraform asks you to confirm each), and initializes the `local` stack. The first creates the deploy roles:

| Role | Assumed by | Permissions |
|---|---|---|
| `banking-agent-local-deploy` | You, from your laptop | Write, scoped to `local` |
| `banking-agent-prototype-deploy` | The apply job, only from the `prototype` GitHub Environment | Write, scoped to `prototype` |
| `banking-agent-prototype-plan` | The plan job on PRs into `main` | Read-only |

`make iam-output` prints their ARNs whenever you need them. The IAM root also creates an empty secret for each environment's model key, `banking-agent-<env>-anthropic-api-key`, which you fill in [step 3.7](#37-verify-and-deploy-local), the account's monthly budget, whose topic you subscribe to once ([Spend limits](#spend-limits)), and CloudWatch Transaction Search, without which the Runtime's spans don't reach X-Ray: every environment's spans go to the account's `aws/spans`, kept 30 days. The second creates the data bucket, `banking-agent-data-<account-id>-us-east-1-an`, which holds the dataset snapshots and the exports of the tools' data ([step 3.6](#36-copy-the-dataset-snapshot-and-the-tools-data)), and the log group DynamoDB's imports write to. It lives outside the environment stacks, so destroying one never deletes the data.

#### 3.4 Configure your local deploy profile

Point a profile at the local deploy role, on top of your admin sign-in:

```bash
aws configure set role_arn <local_role_arn> --profile banking-agent-local
aws configure set source_profile default --profile banking-agent-local
aws configure set region us-east-1 --profile banking-agent-local
```

Use your `AWS_ADMIN_PROFILE` as `source_profile` if it isn't `default`. Then activate the profile for the repo with `direnv allow`, or `export AWS_PROFILE=banking-agent-local` without direnv.

#### 3.5 Connect GitHub

The deploy workflow needs a `prototype` environment, two repository variables, and the smoke user's secret and variable. Until the variables exist, its plan and apply jobs are skipped rather than failed, so CI stays green before AWS is ready.

1. In **Settings → Environments → New environment**, create `prototype`. Under **Deployment branches and tags**, choose **Selected branches and tags** and add `main`. The prototype deploy role only trusts jobs in this environment, which makes a merge to `main` the only path to a prototype apply. Leave required reviewers off: merges deploy straight away.
2. Store the plan and deploy role ARNs from `make iam-output` as repository variables. They're variables, not secrets, because role ARNs aren't sensitive on their own:

   ```bash
   gh variable set AWS_ROLE_ARN_PROTOTYPE_PLAN --body "<prototype_plan_role_arn>"
   gh variable set AWS_ROLE_ARN_PROTOTYPE --body "<prototype_role_arn>"
   ```

   Or add them under **Settings → Secrets and variables → Actions → Variables**.
3. Give the check after each deploy its customer, once `prototype` is deployed. With Terraform initialized for `prototype` (`AWS_PROFILE=default make init ENV=prototype`, once, in a working directory of its own beside `local`'s), create the smoke user with admin credentials, then store its password as the environment's secret and its username as the environment's variable:

   ```bash
   AWS_PROFILE=default make smoke-user ENV=prototype
   jq -r .password data/smoke/prototype.json | gh secret set SMOKE_PASSWORD --env prototype
   gh variable set SMOKE_USERNAME --env prototype --body "$(jq -r .username data/smoke/prototype.json)"
   ```

   Without them, the check is skipped with a notice, and `make release` refuses the deploy. To rotate the password, run the three commands again. The smoke user is in the `evaluation` group, so its turns are counted apart from visitors' and the check runs while the chat is paused.

The deploy runs on merges to `main` that touch the stack's code (`infra/`, `src/`, `web/`), its lockfiles and toolchain pins, or the changelog, which every promotion changes. A build job without credentials makes the zips and the site; the apply job deploys them, uploads the site once Terraform has applied, and checks that AWS runs the build's zips; and the check job asks about the smoke user's cards and enters as a guest. The deployment then links the site's URL from the `prototype` environment, on your fork's own CloudFront domain. Store `prototype`'s model key before its first deploy ([step 3.7](#37-verify-and-deploy-local)), or the apply fails. If `main` already has the infrastructure when you set the variables, trigger the first deploy by hand: **Actions → Deploy · Prototype → Run workflow** on `main`, or `gh workflow run deploy-prototype.yml --ref main`.

#### 3.6 Copy the dataset snapshot and the tools' data

With the snapshot from [step 2](#2-restore-the-dataset) in `data/` and `AWS_PROFILE=banking-agent-local` active:

```bash
make snapshot
```

This runs `make data` to check the local copy, then uploads it to `snapshots/<snapshot-id>/` in the data bucket. S3 checks each file's SHA-256 on arrival and rejects any write that would overwrite an object, and the lock goes up last, so a snapshot in the bucket is complete once `make doctor` sees it. Pipelines and the prototype read this copy with the project's own roles, never the organizers' bucket.

The stack's plan reads an export of the tools' data from the same bucket ([ADR-0006](docs/adr/0006-batch-medallion-pipeline.md)), so upload one before the first deploy. The [pipeline](pipeline/README.md) builds it from the snapshot:

```bash
make pipeline  # Build bronze, silver, and gold, with every check
make export    # Export gold's items and upload them to the data bucket
```

On a recent laptop, `make pipeline` takes under a minute and `make export` about a minute and a half before its upload. Both read the snapshot in `data/` and print counts, never a customer's ID or values; what they write under `data/` stays out of git. `make export` prints the export's snapshot and pipeline version, which `tools_data_export` in `infra/envs/<env>.tfvars` must name. The version is a hash of the code that shapes the export, so the same code gives the same version on every machine, and the committed value works in your fork once your bucket holds the export. The first import in an account logs to `/aws-dynamodb/imports`, which [step 3.3](#33-create-the-deploy-roles) created with a retention.

For a faster first deploy, a tiny export holds only the two journey personas' items: run `make personas` and `make tiny-export`, and set the version it prints instead. The personas' items are the same in both exports.

#### 3.7 Verify and deploy `local`

The agent calls Anthropic's API with a key that Terraform never sees. [Step 3.3](#33-create-the-deploy-roles) created an empty secret for it, and you store the key there from a `.env` file that git ignores, before the first apply: AgentCore reads the key when the apply creates the stack's key provider.

```bash
make doctor            # Every line but the model keys' should read ok
cp .env.example .env   # Then set ANTHROPIC_API_KEY in .env
make model-key         # Store it in banking-agent-local-anthropic-api-key
make plan              # Build the zips, then preview and save the plan
make apply             # Apply the saved plan
make site              # Build the web app and upload it to the site
```

`make model-key` sends the key straight to Secrets Manager, without printing it or putting it on a command line. Store `prototype`'s key the same way before its first deploy, with `AWS_PROFILE=default make model-key ENV=prototype`, since the local deploy role can't reach its secret; `make doctor` reports both. The secrets outlive `make destroy`, so the key is stored once per environment; `make iam-destroy` deletes them.

From here on, every merge to `main` deploys `prototype` (see [Promote to prototype](#promote-to-prototype)).

A fully configured machine looks like this:

```text
Admin profile: default (bootstrap, IAM roles, teardown)
  ok    arn:aws:iam::<account-id>:user/<you>
  ok    state bucket banking-agent-tfstate-<account-id>-us-east-1-an exists
  ok    infra/envs/local.backend.tfbackend points at it
  ok    infra/envs/prototype.backend.tfbackend points at it
  ok    infra/iam/backend.tfbackend points at it
  ok    infra/dataset/backend.tfbackend points at it

GitHub repository: <owner>/<repo> (CI runs here; the CI roles trust it)
  ok    OIDC subject repo:<owner>@<owner-id>/<repo>@<repo-id>
  ok    infra/iam/iam.tfvars trusts it

Local deploy profile: banking-agent-local (make plan/apply)
  ok    arn:aws:sts::<account-id>:assumed-role/banking-agent-local-deploy/<session>

Model keys (make model-key stores them from .env, before each env's first apply)
  ok    banking-agent-local-anthropic-api-key holds a key
  ok    banking-agent-prototype-anthropic-api-key holds a key

Dataset snapshot: dataset.lock (make data, make snapshot)
  ok    dataset.lock pins snapshot <snapshot-id> (7671 files)
  ok    data/snapshots/<snapshot-id> holds every file (make data checks them)
  ok    s3://banking-agent-data-<account-id>-us-east-1-an/snapshots/<snapshot-id>/ is complete

AWS_PROFILE in this shell: banking-agent-local

No failures.
```

---

## Reproduce the results

These checks rerun what our reports rest on (OPS-07). Each needs a little more than the one before it: the first runs on the toolchain alone, the last on your own stack from [step 3](#3-deploy-your-own-copy) with a model key, and the ones between on the snapshot from [step 2](#2-restore-the-dataset). Since the dataset can no longer be downloaded, only the first runs without a copy of it. The rest still says exactly what our numbers rest on: `dataset.lock` pins every file by its SHA-256, and each run's manifest names its commit, snapshot, and pipeline version.

| What you check | Run | What you should see |
|---|---|---|
| The control logic, as CI checks it | `make regression` | It passes: no safety check fails, and every finding has an open entry in the [disagreement log](docs/evaluation/disagreements.md) |
| The four analysis reports | `make data FROM=<folder>`, then `make analysis` | The same bytes: `git status` shows no change under `docs/analysis/` |
| The development sets | `make pipeline`, then `make eval-sets` | The same cases: each manifest under `docs/evaluation/sets/` keeps its `sha256`, and only `versions.generator`, your commit, changes. `git restore docs/evaluation/sets/` puts ours back |
| The deterministic baseline | `make eval-play SET=selection MODELS=baseline` | The same counts on every rerun, since no model runs, in about 15 seconds |
| The system, end to end | `make eval-run SET=selection` | Rates near our reported selection runs' (in [runs.md](docs/evaluation/runs.md)), not their counts: those played an earlier draw of the set, and the model's answers vary between runs. A run costs about a dollar |

Every number in the [results](docs/evaluation/results.md) comes from the submission's held-out set, `held_out`, which today's code no longer draws or plays. Its [manifest](docs/evaluation/sets/held_out.json) names the commit that drew it, and each reported run's manifest under [docs/evaluation/runs/](docs/evaluation/runs/) names the commit, the snapshot, the pipeline version, and each prompt's hash, so rerunning one starts from checking out its commit. Today `make eval-sets HELD_OUT=600` draws `held_out_2`, the next agent's set, from wording that stays sealed and out of the repository ([its study](docs/evaluation/studies/held-out-2.md)), so a fork can't rebuild it. Once a run names it, the draw is kept when it matches the committed manifest's hash and refused otherwise, so no one can change the set under its name. Like every set's cases, its cases stay out of the repository, and so does the runs' evidence, since both hold the snapshot's row-level values (SEC-03).

---

## Day-to-day workflow

### Make a change

Branch from `develop`, push, and open a PR back into `develop`:

```bash
git switch develop && git pull
git switch -c feature/my-change
git push -u origin feature/my-change
```

CI runs the quality gates, and the PR merges once they pass. Nothing deploys from `develop`.

A few habits keep PRs quick to review:

- Write commit subjects in the imperative mood, as the history does ("Add IAM bootstrap module for deploy roles").
- Cite the requirement IDs from [docs/prerequisites.md](docs/prerequisites.md) (for example `SEC-05`) in the PR description and in the tests that cover them, so every change traces back to a requirement.
- Mirror the package in `tests/`: the tests for `src/faro/<path>/<module>.py` live in `tests/faro/<path>/test_<module>.py`, and fixtures shared by a folder go in its `conftest.py`. The web app's tests mirror `web/src/` in `web/tests/` the same way (`<module>.test.ts`).
- Add an ADR when the change makes a decision someone could reasonably question later (see [Record decisions](#record-decisions)).
- Add a line under `Unreleased` in [CHANGELOG.md](CHANGELOG.md) when someone using the prototype, or maintaining it, would notice the change.
- Keep work for later in [GitHub Issues](https://github.com/gafnts/factored-hackathon-2026-faro/issues), and close it from the PR that does it (`Closes #12`). It closes when the PR merges into `develop`, before the change is deployed; the changelog shows what isn't yet: `Unreleased`, and a version with no release.

### Run the quality gates

Hooks run on commit and push, and you can run them on demand:

```bash
make check        # Every hook against every file, both stages
make advisories   # Check both lockfiles for known advisories
make format       # Apply ruff's, Prettier's, and ESLint's fixes
make lint         # Run ruff check and ESLint
make type         # Run mypy and tsc
make test         # Run pytest and Vitest, each with its coverage floor
make integration  # Test ENV's deployed stack
make browser      # Play the chat and the console in Chromium
make suites       # Both, browser first: a promotion's full check
make regression   # Play and grade the regression set, as CI does
make tf-format    # Format the Terraform files
```

`make integration` and `make browser` need credentials, the stored model key, and `make personas`, so `make test` leaves their tests out; `make browser` also installs Chromium. They run as the stack's role for the suites, which your credentials assume and refresh as the run goes, so a run outlasts your session's own keys; only the tests that read role policies run as you, since the boundary every role of the stack carries excludes IAM ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), access controls). Against a stack that predates the role, they run as you and say so. `make regression` needs no credentials.

CI's quality gates are `make check`, `make regression`, and `make advisories`, so a green local run of the three predicts a green PR. What each suite checks, and which test stops each attack we expect, is in [tests/README.md](tests/README.md). In an emergency, skip a single hook with `SKIP=<hook-id> git commit`; CI still runs it.

`make advisories` runs osv-scanner over `uv.lock` and `web/pnpm-lock.yaml`, and fails on any known advisory, whatever its severity and whether or not your change added the package ([ADR-0010](docs/adr/0010-gate-merges-on-advisories.md)). It sends each package's name and version to OSV's API. CI runs it on every PR and push, and every Monday on `develop`, for advisories published between merges. When it fails, update the package to its fixed version (`uv lock --upgrade-package <name>`, or `pnpm --dir web update <name>` for one the app pulls in), in the PR it blocks or in one of its own. If no fixed version fits what depends on it, accept the advisory in `osv-scanner.toml`: its ID, a `reason` that says why it can't reach us, and an `ignoreUntil` at most 90 days away, which a test checks. When the date passes, the scan fails again and we decide again. Dismiss the matching Dependabot alert with the same reason, so an open alert always means a decision not yet taken. On this public repository, GitHub's CodeQL scans the code too; it isn't a required check, since a private copy of this setup can't have it.

Inside `web/`, each tool runs on its own: `pnpm lint`, `pnpm format`, `pnpm typecheck`, `pnpm test`, and `pnpm build`, and `pnpm vitest` watches the tests as you work. The chat's TypeScript types are generated from its contract, `src/faro/contracts/chat.schema.json`: after changing the contract, run `pnpm --dir web contracts` and commit `web/src/contracts/chat.ts`, or a test fails.

### Iterate on infrastructure

With `AWS_PROFILE=banking-agent-local` active (direnv sets it when you enter the repo):

```bash
make init               # Initialize the local backend (safe to re-run)
make plan               # Build, preview, and save the plan to build/
make apply              # Apply the saved plan
make site               # Build the web app, upload it, and clear the cache
make verify             # Check that the Lambdas and the Runtime run the zips in build/
make integration        # Test the stack (SLOW=1 waits out a token, 15 min)
make browser            # Play the chat and the console in Chromium
make suites             # Both, browser first, as a promotion's full check
make smoke              # Ask about the smoke user's cards and enter as a guest, as the check after a deploy does
make probe              # Time the Runtime and check what it stores and traces
make judges             # Manage the invited users, customers and staff, kept in data/judges/
make smoke-user         # Create or reset the check's customer, kept in data/smoke/
make staff WHO=<user>   # Put a staff user on the staff allowlist (WHAT=remove takes one off)
make label-users        # Once per environment: label the users made before the labels (DRY=1)
make guest-list         # Choose the guest entry's customers and write them to the stack (DRY=1)
make cap                # Print the day's cap and today's counts (TURNS=<n> sets it, 0 pauses; GUESTS=<n>)
make web-dev            # Serve the web app on localhost:5173 (/devices.html shows it at phone and tablet sizes)
make destroy ENV=local  # Tear down your local resources
```

`ENV` defaults to `local`. Terraform runs with the credentials the AWS CLI resolves for `AWS_PROFILE` (`aws configure export-credentials`), since the pinned AWS provider can't assume the deploy role on top of an `aws login` sign-in.

Every customer carries a label beside the `customer` group, which sets the source its turns and cases are recorded under: `invited` for the customers `make judges` makes, `evaluation` for the harness's test users and the smoke user, and `visitor` for guests. A customer with no label counts as a visitor, whose cases never reach the human agent's queue. Staff sign in only once they're on the staff allowlist, which `make judges` and `make staff` write ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), access controls).

#### The build

`make plan` runs `make build` first, which writes a zip each for the Runtime and the Lambdas into `build/`: the Linux arm64 wheels that its `agent` or `tools` dependency group locks in `uv.lock`, plus its share of this package, the packages its functions import, as `ARTIFACTS` in `src/faro/build.py` lists them; the rest, such as the evaluation, never runs in the stack. A test imports each share on its own, so when a function starts importing another package, add that package to its zip's list. Rebuilding the same tree gives the same zips on any machine and from any checkout, so a plan shows a change only when the code or a locked version changed; across uv versions the bytes can differ. The Runtime's zip also holds every module's bytecode, which the build compiles, so a new runtime session loads what it imports instead of compiling it. The bytecode comes from the Python in `mise.toml`, so a new Python patch can change the Runtime's zip, and deploy it, with no change to the code; the build stops if your `.venv` runs another Python, as one made before a new pin does. The Runtime's entry script names the commit that last changed its share, which every turn's execution record carries; a change to its locked dependencies alone deploys a new zip under the same stamp, and the zip's key in S3 tells the two apart. So build from a committed tree: with uncommitted changes to the Runtime's code, the build warns that the stamp names the last commit instead. The build also rewrites `infra/modules/gateway/tools.json`, the Gateway's copy of the tools' contract, which is committed so that CI can lint the stack without building; commit it with any change to the contract. `make plan BUILT=1` skips the build and plans the zips already in `build/`, as CI does with its build job's.

#### Alarms

The nine alarms ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), monitoring) notify an SNS topic that `make outputs` writes under `alarms.topic_arn`. Terraform subscribes no address to it, so none reaches the repository: subscribe once per environment, then confirm from the email AWS sends.

```bash
aws sns subscribe --protocol email --notification-endpoint you@example.com \
  --topic-arn "$(jq -r .alarms.value.topic_arn build/local.outputs.json)"
```

A subscription outlives applies, and `make destroy` removes it with the topic.

#### Traces

Each turn leaves a trace in CloudWatch: the Runtime's spans for the turn, each node, each model and tool call, and each checkpoint write, under AgentCore's span for the request ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), Tracing). They live in the account's `aws/spans`, both environments' together, for 30 days. In CloudWatch Logs Insights, the saved queries under `banking-agent-<env>/` read a turn's latency, its time by node, and its tokens and cost. CloudWatch's GenAI observability page reads the same spans, but the latency it shows is AgentCore's span's, which ends when the stream starts.

A span holds no text: its attributes come from the list in [`src/faro/agent/tracing.py`](src/faro/agent/tracing.py), and the exporter drops any other, so a new attribute goes on that list. A stored span also holds five attributes X-Ray adds after the exporter (`aws.local.service`, `aws.local.environment`, `PlatformType`, `aws.genai.span_kind`, and `aws.genai.token_count_total`), names and a count of tokens. `make probe` fails if a span of its turns, these attributes included, holds a message or a reply. Never turn on a Runtime's application logs in the console: they record each request before the entrypoint masks it.

#### Spend limits

The prototype runs up two bills: AWS's, for the stack, and Anthropic's, for the model's calls, which AWS never sees. Each has its own limit ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), capacity).

The IAM root creates a monthly cost budget for the account, `banking-agent-monthly`, since both environments share the account and its bill. It notifies an SNS topic when its forecast passes 80% of the amount and when the month's charges pass all of it; credits don't count against it. The amount is `monthly_budget_usd` in `infra/iam/iam.tfvars`, 40 USD unless you set it, and `null` creates no budget, for an account whose budget is kept elsewhere. Subscribe to the topic once, as to the alarms' topics, then confirm from the email AWS sends:

```bash
AWS_PROFILE=default aws sns subscribe --protocol email --notification-endpoint you@example.com \
  --topic-arn "$(AWS_PROFILE=default terraform -chdir=infra/iam output -raw budget_topic_arn)"
```

Budgets reads the account's charges a few times a day, so a notice can arrive hours after the spending that set it off. The budget warns and stops nothing: what bounds the stack's spending is the limits on turns per sign-in and per user, and the cap on the day's turns ([below](#the-days-cap-and-the-pause)).

The model's limit is set in Anthropic's console, since no API sets it for an individual account. Anthropic limits a workspace or the whole organization, never a key, and the Default workspace takes no limit, so every key the project uses comes from a workspace of its own: both environments' secrets, and the `.env` the router comparison and the language check read.

1. Under [Workspaces](https://platform.claude.com/settings/workspaces) in the Claude Console, open the project's workspace, and under its **Spend limits** set a monthly limit (ours is 50 USD) and alerts as spending nears it.
2. On the [Billing](https://platform.claude.com/settings/billing) page, set the organization's limit at or above the workspace's, so it also caps whatever else the organization runs.

Once a limit is reached, the API refuses the model's calls until the next month or until the limit is raised, and the chat answers every message with a fixed text that says it can't take requests for now (`out_of_service`). The execution record names each such call `spend_limit` and the `model-failing` alarm fires, as it does for a rejected key (`key_rejected`), a model ID the API doesn't know (`model_not_found`), and a request it refuses (`invalid_request`). Visitors and the evaluation draw from the same limit: before a paid run, raise it by the run's estimate, and lower it after.

OpenAI's key is the evaluation's alone: `make outside-write` reads it from `.env`, and no stack holds it. Give it a project of its own in OpenAI's platform with a monthly budget, since only that one command spends from it.

#### The day's cap and the pause

Anyone can enter as a guest, so a limit per user doesn't bound what the chat spends. Every turn of an invited user or a visitor also counts against a cap on the UTC day's turns, for everyone together ([ADR-0004](docs/adr/0004-agent-architecture-on-agentcore.md#operations), capacity). The evaluation's turns don't count, and neither do the smoke check's. Past the cap, the chat says Faro reached today's limit and gives the time the day ends in the visitor's own time, and the `cap-reached` alarm fires.

The cap is one item of the usage counters table. Terraform writes it once, from `turns_cap` (750 unless you set it: about 5 USD a day at the freeze's 95th percentile cost of a turn) and `guests_cap` (100). After that, `make cap` reads and sets it, and a deploy never changes it. A cap of 0 turns pauses the chat and the guest entry: invited users and visitors read that Faro is paused, the guest entry makes no user, and the smoke check still runs. A stack whose cap was written before the guests' cap has none, and its guest entry makes no user until `make cap GUESTS=100` writes it.

```bash
AWS_PROFILE=default make cap ENV=prototype             # The cap and today's count
AWS_PROFILE=default make cap TURNS=0 ENV=prototype     # Pause
AWS_PROFILE=default make cap TURNS=750 ENV=prototype   # Resume, or raise the cap for a day
AWS_PROFILE=default make cap GUESTS=100 ENV=prototype  # Set the guests a day
```

#### The guest entry

The customers' sign-in leads with a button that enters as a guest: each click makes a user of its own, as one of 24 development customers chosen by a committed rule, and signs it in ([ADR-0007](docs/adr/0007-role-gated-web-app.md#the-guest-entry)). It needs two things the stack doesn't hold until an administrator writes them, so a fork's button makes no user before they're written:

```bash
AWS_PROFILE=default make guest-list DRY=1 ENV=prototype   # The counts the rule chooses from, from the snapshot under data/
AWS_PROFILE=default make guest-list ENV=prototype         # Write the list to the stack's Parameter Store entry
AWS_PROFILE=default make cap GUESTS=100 ENV=prototype     # Only for a cap written before the guests' cap
```

The list holds names, so it lives in the stack and never in the repository; run `make guest-list` again after a new snapshot. A cleanup deletes the visitors' users every hour, a day after each was made.

#### The site

The site's `config.json`, which names the user pool, both app clients, and the Runtime, is written by Terraform at every apply, so `make site` uploads only the build and leaves it alone. `make site` is `make web`, then `make upload`, which uploads `web/dist` as it stands; CI builds once, without credentials, and runs only the upload with them. The console API is served under `/api` on the site's own origin, so the page reaches it without a cross-origin call, and `make web-dev` passes `/api` on to the deployed site. `make outputs` writes the site's URL under `site.url` in `build/<env>.outputs.json`, and the console API's under `console.url`.

A custom domain is optional ([ADR-0007](docs/adr/0007-role-gated-web-app.md#hosting-and-the-domain)); without one, the site runs on its CloudFront domain. Setting `domain_name` in `infra/envs/<env>.tfvars` requests a certificate in us-east-1, and after that apply `make outputs` lists under `site.domain_records` the two CNAMEs the name needs in its DNS: the certificate's validation, which stays so the certificate renews, and the name itself, pointing at the distribution. Once both are in DNS, `attach_domain = true` waits for ACM to issue the certificate (up to 30 minutes), puts the name on the distribution, and makes `site.url` name it. The validation record belongs to the name and the account rather than to one certificate, so with it already in DNS, one change can set both.

`make browser` runs the tests marked `browser`, which `make integration` leaves out: Playwright drives Chromium through the site as a customer and a human agent would, in two tabs, with throwaway users, and asserts on the pages and on the sign-in's execution record. It prints no reply, token, or ID, and saves no trace, screenshot, or video. Run `make site` first, so it tests the build you have.

#### The tools' data

The tools' data table is created from the export that `tools_data_export` names in `infra/envs/<env>.tfvars`, and only its import writes it. A change to the code that shapes the export (`pipeline/`, `src/faro/pipeline/`, the export's writer, or the tools' data contract, as the [pipeline's README](pipeline/README.md) lists them) gives it a new version: run `make pipeline` and `make export`, which uploads it and prints the value, set it in both files, and commit the manifest it writes under `docs/pipeline/`. The next apply imports a new table, points the read tools at it, and then deletes the old one; each import takes a few minutes.

#### New modules

Add infrastructure as per-concern modules under `infra/modules/`, wired into `infra/main.tf`. The deploy roles have `PowerUserAccess`, which covers almost any AWS service. IAM is the exception: a deploy role can only manage roles named `banking-agent-<env>-*` that carry the environment's permissions boundary, so name Lambda and task execution roles accordingly and set `permissions_boundary = local.permissions_boundary_arn` on each (pass it into modules as a variable). The boundary allows everything except IAM and other environments' resources.

After adding a module or bumping a provider version, regenerate the lock files so CI (linux/amd64) has the right platform hashes, and commit them with your change:

```bash
make lock
```

Terraform is initialized in the roots only (`infra/`, `infra/iam/`, and `infra/dataset/`), and each root's lock file names the provider it runs on; `infra/`'s covers every module. The validate hook runs in the roots, with each lock read-only, and checks the modules through `infra/`, so don't run `terraform init` inside a module's folder: no lock applies there, and Terraform takes the registry's newest provider, however young ([ADR-0008](docs/adr/0008-pin-toolchain-by-layer.md)). Two things follow. A module that `infra/` doesn't call yet is read by tflint and trivy, and not validated. And a push that changes only a module isn't validated by the pre-push hook, which sees no changed file in a root: `make check` and CI validate it.

### Evaluate

The evaluation ([ADR-0005](docs/adr/0005-offline-scenario-evaluation.md)) plays scripted conversations and grades them by code against an oracle; [docs/evaluation/](docs/evaluation/) holds the report, the results, the limitations, the sets' manifests, the reported runs, and the disagreement log. The targets read the last `make pipeline` build and write under `data/evaluation/`, printing counts and never an ID, a reply, or a token:

```bash
make eval-sets                  # Draw the regression and selection sets
make eval-sets HELD_OUT=600     # Draw the held-out set too, or rebuild ours
make eval-play SET=regression   # Play a set in process with scripted models
make eval-play MODELS=baseline  # The same with the deterministic baseline
make eval-run SET=selection     # Play a set end to end on ENV's stack
make eval-cleanup               # Delete a stopped run's leftover test users
make eval-index                 # Regenerate docs/evaluation/runs.md
make disagreements              # Regenerate docs/evaluation/disagreements.md
make eval-report                # Write docs/evaluation/results.md
make eval-compare               # Compare two systems' runs of one set, case by case
make language-check             # Read the paraphrases with the real prompts
make router-compare             # Compare the keyword router with model routers
make outside-write              # Have OpenAI's model write the held-out wording
make outside-keep               # Copy it into the data bucket, under its hash
make relabel-sample             # Draw 50 messages of a source to relabel blind
make relabel-agreement          # Score the filled sheet against the labels
```

`make eval-run` needs `AWS_PROFILE`, the stack's outputs (`STACK_OUTPUTS`, default `build/<env>.outputs.json`), and the model key stored. It creates one test user per case in the pool's evaluation group and deletes it when the case ends, and keeps each case's evidence under `data/evaluation/runs/` and in the stack's evaluation bucket; `SITUATIONS=`, `LANGUAGES=`, and `LIMIT=` narrow a run, and `PARALLEL=` sets how many cases play at once. A model call that fails for a reason no retry fixes (a spend limit, the key, the model's ID, a request the API refuses, or an error with no other name) stops the run: the cases already playing finish, the rest are skipped, and the run is kept as void, with the cause and what to do before playing the set again; `make eval-report` and `make eval-compare` refuse it. `make eval-play` stops the same way. To report a run, commit its manifest and summary under `docs/evaluation/runs/` and run `make eval-index`. Where the system and the oracle disagree, add an entry to `docs/evaluation/disagreements.json` and run `make disagreements`: CI's regression job fails on any finding without an open entry.

`make language-check` and `make router-compare` call the model and cost money: they read `ANTHROPIC_API_KEY` from `.env` (`ENV_FILE=` names another file), and `ESTIMATE=1` prices a router run without making it. They stop at the same failures as a run, and keep nothing. `make outside-write` has OpenAI's model write the held-out wording from our guide ([the outside source](docs/evaluation/outside.md)), reading `OPENAI_API_KEY` from `.env`; it costs a few USD, `ESTIMATE=1` prices it, and a second run writes only what the first didn't keep. The source stays out of git until its first set is played, so `make outside-keep` copies it into the data bucket under its hash (`AWS_PROFILE` as for `make snapshot`); to restore it on another machine, copy that prefix back into `data/evaluation/sources/outside/`. No model grades the replies (ADR-0011). The relabel and report targets take their inputs as variables, which `make help` names and [Configuration](#configuration) describes; `make eval-report` takes every input at once or the page loses a section. To rerun what the reports rest on, start at [Reproduce the results](#reproduce-the-results).

### Promote to prototype

A promotion is a release ([ADR-0009](docs/adr/0009-release-checked-deploys.md)): cut on `develop` first, deployed and checked from `main`, and named last.

1. **Cut the release.** When `develop` is in a state you'd be happy for visitors to use, add a line under `Unreleased` for anything merged without one, such as Dependabot's PRs, and run `make cut` on a branch from `develop`. It takes the next minor version, or with `BUMP=patch` the next patch, for a promotion that only fixes the last release; it sets `version` in `pyproject.toml` and `uv.lock` with uv and moves `Unreleased`'s entries under `## [x.y.z] - date (Promotion N)`, leaving `Unreleased` empty. Merge it into `develop` through a PR. `make cut` warns when the last version has no release: its check failed, or `make release` never ran.
2. **Open the promotion** from `develop` into `main`, titled with the version and naming the base, since new PRs target `develop`: `gh pr create --base main --title v1.6.0`. It's final when it opens. **Restrict merges to main** refuses it unless the release is cut: `Unreleased` empty, the changelog's top version the same as `pyproject.toml`'s, and that version not yet tagged. CI builds the zips and the site without credentials, plans `prototype` from them, and posts a sticky **Terraform Plan · `prototype`** comment. The comment opens with the plan's totals and every action, then the plan itself. When the plan is longer than a comment, the comment says where it's cut, and the run's `plan` artifact keeps the whole file for 7 days.
3. **Merge** with **Create a merge commit**: a squash or rebase puts commits on `main` that `develop` never gets, and the next promotion then carries the whole history again. The deploy run builds again, applies, uploads the site, checks that each Lambda and the Runtime run the build's zips (`make verify`), and then signs the smoke user in, asks about its cards, and enters as a guest (`make smoke`). The deployment links the site's URL (SUB-02). A red run gets no release, and nothing rolls back: the fix ships as a patch release, through `develop` like any change.
4. **Run the suites, for a promotion that changes the app.** Once the deploy run has passed, run both suites against `prototype`: `AWS_PROFILE=default make suites ENV=prototype`, about 16 minutes and a quarter of a dollar in model calls. They're the full check the deploy's smoke test stands in for ([ADR-0009](docs/adr/0009-release-checked-deploys.md)), and they run as the stack's role for them. Their invited customers spend about 50 of the day's capped turns and are refused while the chat is paused, so check `make cap ENV=prototype` first, and raise the cap for the run if the day is near it. A failure stops the release like a red run: the fix ships as a patch.
5. **Name the release.** Once the deploy run for `main`'s head has passed, its check included, run `make release` (`DRY=1` previews it). It tags that commit `vx.y.z` and makes the GitHub release, whose notes are the version's section and the build's SHA-256, so anyone can check out the tag, build, and compare. It refuses unless the run passed and the heading, `pyproject.toml`, and the tag agree. No workflow holds a token that can write to the repository, so this step is ours.
6. **Fast-forward `develop` to `main`.** The merge commit is the only commit `main` has that `develop` lacks, so after this step any commit on `main` and not on `develop` reached `main` some other way:

   ```bash
   git fetch && git switch develop && git merge --ff-only origin/main && git push
   ```

   `develop`'s ruleset takes the push once the quality gates and `Known advisories` have passed on the merge commit, from its push to `main`, so wait for those runs first. If a PR merged into `develop` while the promotion was open, the fast-forward refuses; run `git merge origin/main` on a branch instead, and merge it into `develop` through a PR, since the ruleset refuses a new commit pushed directly.

To redeploy `main` without an infrastructure change, run the workflow by hand: **Actions → Deploy · Prototype → Run workflow** with `main` picked under **Use workflow from**, or `gh workflow run deploy-prototype.yml --ref main`. Both default to `develop`, where every job skips.

> [!NOTE]
> The apply runs `terraform apply` against current state at merge time, on zips built again from the merge commit; the PR plan is informational, not the artifact applied, and there is no manual approval gate. A plan-bound, approval-gated production pipeline is remaining deployment work, not something this prototype operates.

Changes under `infra/iam/` and `infra/dataset/` never deploy from CI. Apply them by hand with admin credentials (`make iam-plan`, then `make iam-apply`; or `make dataset-plan`, then `make dataset-apply`).

### Record decisions

Decisions that are expensive to reverse, or likely to be questioned (a region, a model, a data contract), get an Architecture Decision Record in [docs/adr/](docs/adr/), written from the template in its README. ADRs are never deleted: a reversed decision is marked `Superseded by ADR-NNNN` and links forward.

---

## Troubleshooting

Run `make doctor` first; most setup problems show up there.

| Symptom | Cause and fix |
|---|---|
| The AWS CLI or Terraform can't find the `banking-agent-local` profile | `.envrc` is active before the profile exists. Finish [step 3.4](#34-configure-your-local-deploy-profile), or run `direnv deny` until then. |
| `AWS_PROFILE is unset, so this would run as your default profile` | direnv isn't active in this shell. Run `direnv status` and `direnv allow` in the repository, or `export AWS_PROFILE=banking-agent-local`. |
| `Backend mismatch: configured key is ...` | `infra/.terraform/<env>` was initialized against another backend. Run `make init ENV=<env>`. |
| `Terraform not initialized for <env>` | Run `make init ENV=<env>`. A checkout initialized before each environment had a working directory of its own needs it once, for `local` too. |
| Expired credentials | Your sign-in session ended. Run `aws login` again. |
| `make bootstrap` can't read the OIDC subject prefix | The GitHub CLI isn't signed in, or `origin` isn't a repository you can read. Run `gh auth login`; `make doctor` shows which repository `origin` points at. |
| The deploy workflow's plan and apply jobs show as skipped | The repository variables from [step 3.5](#35-connect-github) aren't set yet. |
| CI fails with `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The roles trust another repository's OIDC subject, or the repository was renamed since the last `make iam-apply`. `make doctor` compares `iam.tfvars` with your repository; fix the value, then `make iam-apply`. |
| CI's `terraform init` fails on provider checksums | The lock files lack hashes for linux/amd64. Run `make lock` and commit them. |
| The validate hook fails with `Provider dependency changes detected` | Its init reads the lock files and never writes them, and a root or a module now asks for a provider its root's lock doesn't name. Run `make lock` and commit it. |
| A hook passes on commit but fails in CI | Commit hooks only see changed files. Run `make check`, which runs both stages on every file, as CI does. |
| `make data` says files are missing or don't match the lock | A file under `data/snapshots/` was deleted or edited. Run `make data FROM=<folder>` with your copy; it copies only those files. |
| `make data FROM=<folder>` says the folder doesn't hold the snapshot | `FROM` points at the wrong folder (often the one above it), or at another publication of the dataset. Point it at the folder that holds `customers.csv`. |
| `make data FROM=<folder>` says files weren't copied | Those files in your copy differ from the snapshot, by corruption or from another publication; the rest was copied. Replace them in your copy and run it again. |
| `make plan` stops at `aws configure export-credentials` | Your sign-in session ended, or `AWS_PROFILE` names a profile that doesn't exist. Run `aws login`, or finish [step 3.4](#34-configure-your-local-deploy-profile). |
| `make apply` says there is no saved plan | Run `make plan` first; `make apply` applies only what it saved. |
| The chat says Faro is paused, or that it reached today's limit | The day's cap is 0, or the day's turns reached it. `make cap ENV=<env>` prints both; `make cap TURNS=<n> ENV=<env>` sets the cap. |
| Every message of an invited user or a visitor fails, and `runtime-errors` fires | The day's cap is missing from the usage counters table, so the Runtime fails closed. Run `make plan` and `make apply` for the environment, which write it again. |
| A staff user's sign-in fails with `Sign-in refused.` | The user isn't on the staff allowlist, or is in `visitor` too. Run `make staff WHO=<user> ENV=<env>`. Users made before the allowlist existed go on it once with `make label-users ENV=<env>`. |
| `make plan` fails reading `gold/<snapshot>/<version>/manifest.json` | The export that `tools_data_export` names isn't in the data bucket. Run `make pipeline` and `make export` ([step 3.6](#36-copy-the-dataset-snapshot-and-the-tools-data)) and check that it printed the same version. |
| `make export` says gold was built from other code | The code that shapes the export changed since the last `make pipeline`. Run `make pipeline` again. |
| `make iam-apply` fails creating `aws/spans` with `ResourceAlreadyExistsException` | Transaction Search was turned on before the IAM root held it, in the console or by the AgentCore CLI. Import the group once with `AWS_PROFILE=default terraform -chdir=infra/iam import -var-file=iam.tfvars aws_cloudwatch_log_group.spans aws/spans`, then `make iam-apply` again. |
| `make plan` can't find the secret `banking-agent-<env>-anthropic-api-key` | The IAM root predates it. Run `make iam-apply`, then `make model-key` ([step 3.7](#37-verify-and-deploy-local)). |
| `make apply` fails creating the API key credential provider: `can't find the specified secret value for staging label: AWSCURRENT` | The model key isn't stored. Run `make model-key`, then `make plan` and `make apply` again. |
| The Runtime answers every run with `RUN_ERROR` | The model key was removed from its secret, or is wrong. Run `make model-key` again ([step 3.7](#37-verify-and-deploy-local)); `make doctor` checks that each secret holds a key. |
| A test says `infra/modules/gateway/tools.json` is stale | The tools' contract changed. Run `make build` and commit the file. |
| A web test says `web/src/contracts/chat.ts` is stale | The chat's contract changed. Run `pnpm --dir web contracts` and commit the file. |
| mise says the repository's config files aren't trusted | Run `mise trust` in the repository. |
| `pnpm install` says `Unsupported engine`, or a tool isn't the version `mise.toml` pins | mise isn't active in this shell, so another install comes first on the `PATH`. Activate it as in [step 1](#1-install-the-toolchain), and run `mise doctor`. |

---

## Teardown

Teardown is setup in reverse, and the order matters: every `terraform destroy` reads state from the state bucket, so the bucket goes last.

```bash
make destroy ENV=local
AWS_PROFILE=default make init ENV=prototype
AWS_PROFILE=default make destroy ENV=prototype I_KNOW=1
make iam-destroy I_KNOW=1
make dataset-destroy I_KNOW=1
make teardown
```

Everything after the local destroy runs with admin credentials: the local deploy role can't reach `prototype` state, and the prototype deploy role is only assumable from CI. The `iam-*` and `dataset-*` targets and `make teardown` switch to `AWS_ADMIN_PROFILE` on their own; the `prototype` commands need the override spelled out. `make teardown` prints what it will delete and makes you type the bucket name to confirm. It leaves the account's GitHub OIDC provider in place, since other projects may depend on it. `make iam-destroy` also deletes both environments' model key secrets, at once, and the budget with its topic. `make dataset-destroy` deletes the data bucket only while it's empty. Once the bucket holds a snapshot or an export, it stops: the organizers' dataset can no longer be downloaded, so a snapshot can't be rebuilt ([ADR-0002](docs/adr/0002-mirror-dataset-into-pinned-snapshots.md)). Ours stays on purpose; `make teardown` then deletes its Terraform state, and the bucket outlives it. To delete a bucket that holds data, empty it yourself first, every object version included. The local copy under `data/` stays until you delete it.

---

## Reference

Run `make help` for every target.

### Configuration

| Variable | Default | Used by |
|---|---|---|
| `ENV` | `local` | The Terraform targets (`local` or `prototype`) |
| `I_KNOW` | Unset | Set to `1` to allow `prototype` apply, destroy, or site upload, `iam-destroy`, and `dataset-destroy` |
| `FROM` | Unset | The folder `make data` restores the snapshot from ([step 2](#2-restore-the-dataset)) |
| `AWS_PROFILE` | `banking-agent-local` (from `.envrc`) | Terraform for `local`, `make model-key`, `make integration`, `make snapshot`, and ad hoc AWS CLI calls; the `local` targets refuse to run without it |
| `AWS_ADMIN_PROFILE` | `default` | `make bootstrap`, the `iam-*` and `dataset-*` targets, `make teardown`, `make doctor` |
| `ANTHROPIC_API_KEY` | Unset; set it in `.env`, not the shell | `make model-key` |
| `OPENAI_API_KEY` | Unset; set it in `.env`, not the shell | `make outside-write` |
| `GITHUB_OIDC_SUBJECT_PREFIX` | Read from GitHub for `origin` | `make bootstrap` |
| `DATA_DIR` | `data` | The pipeline and evaluation targets, for a worktree whose `data/` is empty |
| `SLOW` | Unset | Set to `1` to add the tests that wait out a token to `make integration` |
| `WHAT`, `JUDGE` | `create`, every invited user | `make judges`: `create`, `reset`, `sign-out`, `disable`, `enable`, or `delete` |
| `WHO`, `WHAT` | None, `add` | `make staff`: the staff user, and `add` or `remove` |
| `TURNS` | Unset | `make cap`: the cap on the day's turns to set; 0 pauses the chat |
| `GUESTS` | Unset | `make cap`: the cap on the guests the guest entry makes in a day, to set |
| `BUILT` | Unset | Set to `1` to make `make plan` plan the zips already in `build/` instead of building them |
| `BUMP` | `minor` | `make cut`: `minor` for a promotion, `patch` for one that only fixes the last release |
| `DRY` | Unset | Set to `1` to make `make release` print what it would tag and the notes, and create nothing; `make label-users` prints what it would change, and `make guest-list` the counts it would write |
| `SMOKE_*` | Read from `build/<env>.outputs.json` and `data/smoke/<env>.json` | `make smoke`; CI sets them from the deploy's outputs and the environment's secret and variable |

The evaluation targets ([Evaluate](#evaluate)) take their own:

| Variable | Default | Used by |
|---|---|---|
| `STACK_OUTPUTS` | `build/<env>.outputs.json` | `make eval-run`, `make eval-cleanup` |
| `SET`, `SITUATIONS`, `LANGUAGES`, `LIMIT`, `PARALLEL` | `regression`, all, all, none, `2` | `make eval-play` (`SET` only) and `make eval-run`; `make language-check` and `make router-compare` read `PARALLEL` too |
| `MODELS` | `scripted` | `make eval-play`: `baseline` plays the deterministic baseline, the only models the held-out set plays in process |
| `HELD_OUT` | Unset: no held-out draw | `make eval-sets`: the held-out set's size, `600`, `400`, or `240` by the scope rule (ADR-0005); its manifest is committed before its first run, and after one, a draw is kept only when it rebuilds the committed set |
| `RUN` | Unset: every stopped run | `make eval-cleanup` |
| `RUNS`, `BASELINE`, `LABELS` | Unset | `make eval-report`: the runs, the baseline run, and the relabel sample it reads |
| `FIRST`, `SECOND`, `LEFT_OUT`, `UNIT` | Unset, unset, none, `family` | `make eval-compare`: each system's runs, the situations its study leaves out, and what the interval resamples within each language (`family` or `case`) |
| `ENV_FILE`, `ESTIMATE` | `.env`, unset | `make language-check`, `make router-compare`: the file holding the model key; `1` prices a `make router-compare` or `make outside-write` run without making it |
| `FAMILIES` | All | `make language-check`: a few families, for cents |
| `SOURCE`, `SAMPLE`, `ROWS`, `SEED` | `outside`, none, `50`, fixed | `make relabel-sample` (the source it draws from), `make relabel-agreement` (the filled sample) |
| `ROUTERS`, `SIDE`, `FOLDS` | `keyword haiku sonnet`, `development`, unset: no folds | `make router-compare` |

### What's pinned

Each layer of the toolchain is pinned in one file, which whatever installs that layer reads ([ADR-0008](docs/adr/0008-pin-toolchain-by-layer.md)). The ranges in `pyproject.toml`, `web/package.json`, and the Terraform roots pin nothing: they're guards that make a wrong install fail fast, and every pin falls inside them.

| What | Where |
|---|---|
| Python, uv, Node, pnpm, Terraform, tflint, trivy, osv-scanner | Exact versions in `mise.toml`, each download's checksum in `mise.lock` (Linux x64 and macOS arm64), and only releases a week old (`minimum_release_age` in `mise.toml`) |
| Python 3.13 | Guarded by `requires-python` in `pyproject.toml`; AWS's runtimes fix the minor version |
| uv 0.13 | Guarded by `required-version` and the `uv-build` requirement in `pyproject.toml`, so every uv that touches the lock (yours, CI's, Dependabot's) writes it in the same format |
| Node 24 | Guarded by `engines` in `web/package.json` (pnpm won't install on another version) |
| pnpm | `packageManager` in `web/package.json`; mise installs that version, and a test keeps the two equal. pnpm doesn't check it itself (`pmOnFail: ignore`), which keeps the lockfile one document, the only kind GitHub reads ([ADR-0010](docs/adr/0010-gate-merges-on-advisories.md)) |
| Terraform 1.16 | Guarded by `required_version` in each root |
| mise | `version` in `.github/actions/toolchain/action.yml` for CI, and `min_version` in `mise.toml` for yours |
| Python dependencies | `uv.lock`, and only releases a week old (`exclude-newer` in `pyproject.toml`) |
| Web dependencies | Exact versions in `web/package.json`, locked in `web/pnpm-lock.yaml`, and only releases a week old (`web/pnpm-workspace.yaml`) |
| AWS provider | An exact version in `infra/terraform.tf`, which Dependabot bumps (the `iam` and `dataset` roots take `~> 6.0`), and `.terraform.lock.hcl` in each root (linux/amd64, darwin/amd64, darwin/arm64); a module's `>=` is a guard, since Terraform is initialized in the roots only |
| tflint's AWS ruleset | `.tflint.hcl` |
| What the Runtime and the Lambdas run | The `agent` and `tools` dependency groups in `uv.lock`, built for Linux arm64 by `make build` |
| Dataset snapshot | `dataset.lock` |
| Hook versions | Commit SHAs in `.pre-commit-config.yaml`, with the release in a `# frozen:` comment |
| GitHub Actions | Commit SHAs in `.github/workflows/` and `.github/actions/`, with the release in a trailing comment |

Dependabot ([.github/dependabot.yml](.github/dependabot.yml)) opens its PRs into `develop`. Version updates come quarterly and skip releases younger than a week, or two for a major of a Python or web package; security updates don't wait for the schedule. Any change to `.github/dependabot.yml` on `develop` makes Dependabot check every ecosystem straight away, whatever the schedule, so config changes are best made together. They're grouped by what a merge touches, so each PR is taken one way, and one failing update never holds up another group:

| PR | What it moves | How to take it |
|---|---|---|
| Python runtime | The `agent` and `tools` groups: LangGraph, LangChain, the Anthropic SDK, FastAPI, AgentCore, OpenTelemetry, boto3 | It ships: merge on green checks, and the next promotion deploys it |
| Python, unversioned | `boto3[crt]`, `boto3-stubs`, `moto` and the build backend, `uv-build`: Dependabot reads no locked version for a name with extras or for the build backend, so it can't tell their minors from their majors | Merge on green checks; read a major's notes first |
| Python tooling | Every other Python package | Merge on green checks |
| Web app | The web app's `dependencies` | It ships: merge on green checks, then try the site after the promotion |
| Web tooling | Its `devDependencies` | Merge on green checks |
| CI | GitHub Actions and the hooks, in one PR | Merge on green checks |
| Terraform | The AWS provider | Read the plan when it's promoted |
| Python and web majors | Every major version but the unversioned group's, one PR per ecosystem | Upgrade on purpose from a feature branch, or comment `@dependabot ignore <dependency> major version` |

DuckDB and dbt get no version updates: they define the pipeline's version, which the published exports record, so they move only on purpose. The analysis libraries (polars, pyarrow, matplotlib, plotnine, scikit-learn) get no majors: only `src/faro/analysis/` uses them, for the published reports, and a major can change their results. `@types/node` stays on the Node major in `mise.toml`. TypeScript stays on 6: 7 replaces the compiler, and we don't plan to move. `anthropic` gets no majors: its 2.x sends an API version that refuses the temperature every call sends.

Security updates come as soon as an advisory covers a version we lock, one PR each for Python and the web app. Dependabot doesn't hold those back, but uv and pnpm still refuse a release under a week old (`exclude-newer` in `pyproject.toml`, `minimumReleaseAge` in `web/pnpm-workspace.yaml`), so a fix that new waits until it ages. One that can't wait gets an exception for that package alone (`exclude-newer-package`, `minimumReleaseAgeExclude`), removed once the release is a week old. If a fix that new holds up the rest of its group, upgrade the others by hand from a feature branch.

Dependabot doesn't read `mise.toml`, `.tflint.hcl`, or the mise release in `.github/actions/toolchain/action.yml`, so we bump those by hand in the same quarterly round. `mise outdated --bump` lists the newer releases a week old, and `mise upgrade --bump <tool>` installs one and writes it to `mise.toml` and `mise.lock`. Keep each inside its guard (Python stays on 3.13 until AWS's runtimes move; a new patch can change the Runtime's zip, whose bytecode it compiles), and when pnpm moves, move `packageManager` with it.

> [!IMPORTANT]
> A security fix is done when it's promoted, not when its alert closes. Alerts follow `develop`, the default branch, so one closes as soon as its fix merges there, while `prototype` keeps the vulnerable version until the promotion deploys the fix.

### Files

The backend files (`infra/envs/*.backend.tfbackend`, `infra/iam/backend.tfbackend`, `infra/dataset/backend.tfbackend`) are generated by `make backend` from the project name and the account ID, and committed. CI regenerates them on every deploy job, after its OIDC login. `dataset.lock` is committed too, and nothing rewrites it now that the organizers' dataset can't be downloaded: `make data` checks your copy against it, and `make data FROM=<folder>` restores one. The reports in `docs/analysis/` are written by `make analysis`, the manifests in `docs/pipeline/` by `make export`, bronze's YAML in `pipeline/models/bronze/` by `make contracts`, `infra/modules/gateway/tools.json` by `make build`, and, under `docs/evaluation/`, `runs.md` by `make eval-index`, `disagreements.md` by `make disagreements`, `results.md` by `make eval-report`, and `language.md` by `make language-check`; regenerate them instead of editing them. The scripts behind the setup targets live in [scripts/](scripts/) and share their naming and guards through `scripts/common.sh`; run them through `make` rather than directly. [infra/](infra/README.md), [src/faro/](src/faro/README.md), [pipeline/](pipeline/README.md), and [web/](web/README.md) each open with a README that maps the directory.

Gitignored files worth knowing about:

- `.terraform/`: Terraform's working directories, one per environment for the stack (`infra/.terraform/<env>`), with the providers, the modules, and the backend's address
- `build/`: the zips `make build` writes, the plan `make plan` saves, and the outputs `make outputs` writes for every target that reaches a stack
- `web/node_modules/`, `web/dist/`, `web/coverage/`: the web app's dependencies, its build, and its coverage report
- `web/public/config.json`: the configuration `make web-dev` copies from the stack's outputs
- `infra/iam/iam.tfvars`: your principal ARN, the state bucket, and the OIDC subject prefix the CI roles trust
- `.envrc`: your local `AWS_PROFILE`
- `mise.local.toml`: your own changes to `mise.toml`, which mise reads on top of it
- `.env`, `.env.*`: local secrets, such as the Anthropic API key `make model-key` stores; the tracked `.env.example` lists their variables
- `data/`: the dataset snapshots, the personas, the pipeline's DuckDB file, the exports, the evaluation's sets and run evidence, and the invited users' credentials and private note; nothing under it may ever be committed
- `docs/hackathon/`: the organizers' materials, including the dataset keys
