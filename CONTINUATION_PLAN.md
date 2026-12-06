# Continue development on TextForensics

Start in one development thread on `main`. The [implementation plan](docs/IMPLEMENTATION_PLAN.md#execution-order)
gives the next task for a clean CPU checkout, the inputs needed for each later
stage, and the evidence to record before moving on. Greg handles GPU
qualification and publication. Cybersecurity work is deferred.

## First session on a new machine

In an existing checkout, inspect the branch, working tree and remote before
changing anything. For a new checkout use
`git clone --branch main https://github.com/strmt7/TextForensics.git`.
Run the following inside the repository:

```bash
git status --short --branch
git remote get-url origin
git fetch origin main
git rev-list --left-right --count HEAD...origin/main
```

The two counts are local-only and remote-only commits respectively.
With a clean `main` behind GitHub, `git merge --ff-only origin/main`
advances it without rewriting history. Inspect local commits or edits on
their own merits before integration. Read the [development contract](AGENTS.md)
and the [phase status table](docs/IMPLEMENTATION_PLAN.md#current-implementation-status).

For a fresh POSIX environment, the Core workflow's pinned setup and the
following checks exercise installed CLI replay and verify the checked-in
scientific aggregates. Run these from the repository root with Python 3.12:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements-hashed.txt
python -m pip install --no-deps -e ".[dev]"
python -m pip check
python scripts/check_installed_thresholds.py "$(git rev-parse HEAD)"
python -m pytest -q tests/test_detection_power_evidence.py
```

On Windows use the virtual environment activation and command examples in
the [installation guide](docs/INSTALLATION.md). These two checks use synthetic
inputs and committed aggregates, so a new worker can start with the Git
checkout alone. Install the optional pinned numerical stack for experiments
in its own environment. [Research setup and reproduction](docs/DETECTION_POWER_RESEARCH.md#reproduce-the-study)

## Choose the next operation

| Available now | Start here | Deliverable |
|---|---|---|
| CPU checkout | [Engineering and hosted checks](docs/IMPLEMENTATION_PLAN.md#execution-order) | Verified revision, scope of passing checks and first failed job, or a reproduced product defect with its regression |
| Licensed frozen observatory inputs | [Corpus preflight and full cohort](docs/OBSERVATORY.md#prepare-a-frozen-probe-corpus) | Verified corpus fingerprint, preview and full-run record |
| Approved independent development data | [Detection study design](docs/DETECTION_POWER_RESEARCH.md#next-scientific-stages) | Source-group allocation, pinned model identities and preregistered decision criteria |
| Owner hardware and selected models | [Hardware and final evaluation](docs/IMPLEMENTATION_PLAN.md#execution-order) | Matched-device measurements, locked candidate and independent slice evidence |
| Candidate selected for local packaging | [Release checklist](docs/RELEASE.md) | Reproducible archives, installed replay and a decision packet for Greg |

Record the revision, commands, environment, counts, skips and remaining
inputs where the next worker will look. Commit the intended files by path,
push normally to `origin main`, then compare `git rev-parse HEAD` with
`git ls-remote origin refs/heads/main`. Keep corpus texts, weights, vector
caches, local environments and generated builds outside the commit.

[Latest local measurements](docs/CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps) · [Contributor commands](CONTRIBUTING.md) · [Original November plan](https://github.com/strmt7/TextForensics/blob/42d70e4d3c44d19402660bfb6ddc005ae06225c4/CONTINUATION_PLAN.md)
