# immich-memories

Releases are cut from commit subjects on `main`. A push to `main` runs `.github/workflows/cut-release.yml`. It uses `tools/release.py --ci` to write `CHANGELOG.md`, tag, and push with the release deploy key. The tag workflow then publishes `ghcr.io/ibarsi/immich-memories` and the GitHub Release notes. The human walkthrough is in the Releases section of `README.md`.

## Pull requests

- Squash-merge only. The pull request title becomes the commit on `main`, and that subject is what the changelog and the version bump read.
- Titles must match the grammar `tools/release.py` enforces: `type: description` or `type(scope)!: description`. CI rejects anything else.
- Types: `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci`, `chore`, `revert`.
- `feat` bumps the minor. `fix` bumps the patch. `feat!:` or a `BREAKING CHANGE:` / `BREAKING-CHANGE:` footer is breaking. At `0.x` a breaking change bumps the minor and must not move the project to `1.0.0`. The other types do not cut a release on their own, but they appear in the next changelog.
- A subject the parser rejects is left out of the changelog. Do not use `wip`, `update`, an emoji prefix, or a free-form title.

## Version and image

- The latest `v*` git tag is the version. No file holds it. Do not edit `CHANGELOG.md` by hand. `cut-release.yml` owns it.
- Reaching `1.0.0` is a deliberate `v1.0.0` tag, never a side effect of a breaking commit.
- `compose.yaml` pulls `ghcr.io/ibarsi/immich-memories:${IMMICH_MEMORIES_VERSION:-latest}`. Do not add a `build:` key. Test a Dockerfile change with `mise build`.
- The Dockerfile `COPY` list is hand-maintained. A new file the worker needs has to be added there. The `image` job in `ci.yml` imports `memories` in the built image and fails if a file is missing. `tools/` stays out of the image. It runs only on the maintainer's machine and in GitHub Actions.
- Do not bump an image tag by hand. The old date-tag rule no longer applies.
- After a release, deploy with `mise run up`. It pulls `latest`. `mise run up <version>` runs one version.
- If `release.yml` fails after the tag exists, re-run the job. Never move or delete a `v*` tag: the `release tags` ruleset blocks it.

## What must stay true

- No Python dependencies. The release parser is hand-rolled on purpose. Use the standard library only in `tools/`.
- `.github/workflows/ci.yml` triggers on `pull_request`, never `pull_request_target`. The pull request title is passed through `env`, never interpolated into `run`.
- `.github/workflows/cut-release.yml` is the only workflow that writes to `main`. It pushes with the `RELEASE_DEPLOY_KEY` deploy key. Do not switch that push to `GITHUB_TOKEN`: a token push does not start the tag workflow.
- `.github/workflows/release.yml` only reacts to `v*` tags.
- Every `uses:` is pinned to a full commit SHA with a `# vX.Y.Z` comment. Dependabot bumps both. `cut-release.yml` holds the deploy key, so a moved tag there could push to `main`.
- Do not run `tools/release.py --ci` locally. A push to `main` already cuts the release. Use `--dry-run` to preview.

## Code owners

`.github/CODEOWNERS` assigns the whole tree to `@ibarsi`. Leave the file in place.
