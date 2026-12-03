# Continue development on TextForensics

Start with the current checkpoint in the CPU handoff. It records the exact
commits tested, installed-package results, open qualification work, and
implementation steps for the next pass.
[Current CPU checkpoint](docs/CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps)

## Develop and verify

1. Work directly on `main` in one development thread. Check the local
   and remote revisions before starting. Keep changes focused and preserve
   existing history.
2. Choose the applicable operation from the repository's development
   contract and the current handoff. Read the contract, implementation,
   and focused tests together. Reproduce a behavioral problem before
   changing it. Keep score semantics, uncertainty, and replay compatibility.
3. Update the function contracts and user guide alongside a changed
   behavior. Run focused tests, validate existing proof entries, and
   verify the intended commit in a clean checkout. Record the interpreter,
   commands, test counts, and skipped checks.
4. Push the verified commit to `main` and confirm GitHub reports the same
   SHA. Check hosted workflow outcomes separately from local evidence.

[Development contract](AGENTS.md) · [Contributor guide](CONTRIBUTING.md) · [Verification steps](docs/CPU_RELEASE_HANDOFF.md#verification-steps-for-subsequent-changes)

## Release qualification

The repository owner handles GPU qualification and decides when to
release. The handoff records the required hosted, packaging, and
scientific evidence. Use the release guide after the owner authorizes
publication.
[Evidence report card](docs/evidence/report-card.md) · [Release procedure](docs/RELEASE.md)

For the original November baseline, earlier issue sequence, and migration
decisions, consult the dated snapshot.
[November 6 continuation plan](https://github.com/strmt7/TextForensics/blob/42d70e4d3c44d19402660bfb6ddc005ae06225c4/CONTINUATION_PLAN.md)
