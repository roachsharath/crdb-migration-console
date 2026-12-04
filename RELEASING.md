# Releasing

This public repository is the released, versioned distribution of the CockroachDB Migration Console. Day-to-day
development happens in the internal Cockroach Labs repository; changes reach this repository only as releases.

## Versions

- Releases use semantic versions: `vMAJOR.MINOR.PATCH`. v1.0.0 (2026-12-04) is the first public release.
- Pushing a `v*` tag runs `.github/workflows/image.yml`, which publishes
  `ghcr.io/roachsharath/crdb-migration-console:<tag>` (and moves `:latest`).
- The docs, `compose.yaml`, `.env.example` and `tools/deploy.sh` pin the current release tag. Users upgrade by
  changing the tag.

## Making a release

1. In the internal repository, finish the change and tag it there.
2. Copy the change into a branch here, removing internal identifiers (account numbers, host names, personal
   resource names, internal findings). Changes made here first are copied back to the internal repository.
3. Update the pinned tag (`git grep -n 'crdb-migration-console:v'`) and the version in `CITATION.cff`.
4. Open a pull request; a code owner reviews it.
5. After merging, tag `main` (`git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z`) and publish a GitHub
   Release with notes: what changed, validated versions and known limits.
6. Check that the image tag appears in the package and that `docker run` of it passes `/api/health`.

## Licence

No open-source licence has been chosen yet. Copyright belongs to Cockroach Labs (see NOTICE); choosing a licence is
a decision for the maintainers with Cockroach Labs Legal.
