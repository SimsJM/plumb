# Task 24: First release, v0.1.0

## Goal
There are no tags or GitHub releases yet. So the `ghcr.io/simsjm/plumb` image the README describes doesn't exist, and the update notice has nothing to compare against. Ship v0.1.0.

## Depends on
Tasks 23 and 23b. Tasks 17 and 22 are strongly recommended first.

## Files
- `pyproject.toml` (version), `CHANGELOG.md`
- `.github/workflows/release.yml`: read it, and change it only if it's broken

## Steps
1. Confirm that `pyproject.toml` says `0.1.0`, `CHANGELOG.md` has the entry, and CI on `main` is green.
2. Read `release.yml` and check what a `v*` tag builds: a multi-arch image (`linux/amd64`, `linux/arm64`) pushed to GHCR, plus a GitHub release.
3. **Stop and ask the maintainer** before pushing the tag. A release is public and can't be fully taken back.
4. After approval: `git tag -a v0.1.0 -m "Plumb 0.1.0" && git push origin v0.1.0`, then watch the workflow with `gh run watch`.
5. Verify the release:
   - `docker pull ghcr.io/simsjm/plumb:0.1.0` works on amd64
   - the GitHub release exists with the CHANGELOG notes
   - `https://api.github.com/repos/SimsJM/plumb/releases/latest` returns `v0.1.0`, which is what `src/plumb/updates.py` reads
6. Tell the maintainer to make the GHCR package public if it's private. It's usually private by default.

## Done when
The image pulls anonymously and the release page is live.
