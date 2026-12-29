# Publish Blood Eagle

Push a new version tag to publish the tagged commit. Use a pre-release suffix
for experimental builds. A plain version such as `v1.0.0` publishes a stable
release and can become GitHub’s latest release.

Before tagging, check the commit and the framework revision selected by
`eagle version`. The CLI reports the dependency pin used by newly generated
applications. Tagging leaves that pin unchanged. Package from a full clone.
The build checks that the pin belongs to the tagged history and contains the
framework workspace and endpoint package.

When updating the runtime, commit the package changes first. In a second
commit, set `REVISION` in `pkg/generator/model.blood` and both example
dependencies in `docs/using-blood-eagle.md` to that full commit ID.
Rebuild Eagle and test a new application before tagging.

## Tag a commit

Start on the commit you want to ship, with the
[release workflow](../.github/workflows/release.yml) present. Write the
release notes as the tag annotation. Include changes, migration steps and
known limits. Use `--cleanup=verbatim` so Git preserves Markdown headings
that start with `#`. Choose an unused version and save the notes in
`notes.md` before running these commands.

```sh
git status --short --branch
git log -1 --oneline
tag=v0.1.0-prealpha.3
git tag -a --cleanup=verbatim "$tag" -F notes.md
git push origin "refs/tags/$tag"
```

The [Release run](https://github.com/ealdent/blood-eagle/actions/workflows/release.yml)
builds the Linux x86-64 CLI with the Blood version pinned in
`workspace.blood` and runs [all seven checks](guide.md#what-github-actions-checks)
once, even if the tagged commit only changes documentation. Only the
publish job has write access. It checks the bundle and
confirms the remote tag still resolves to the build commit.

The release page uses the annotation, or the commit subject for a lightweight
tag, followed by installation instructions. Downloads include
`RELEASE_NOTES.md`, the CLI archive with its license and README,
`source.tar.gz` from the tagged Git tree, and `SHA256SUMS` covering all three.
GitHub’s two automatic source downloads are separate. Benchmark reports are
specific to a measured checkpoint and are not regenerated on a tag push.

## Verify or retry

After publication, use an empty directory and an authenticated GitHub CLI.

```sh
gh release download "$tag" --repo ealdent/blood-eagle
sha256sum -c SHA256SUMS
```

If a runner fails, rerun the failed jobs from Actions. Once the build
artifact expires after seven days, rerun all jobs. If GitHub retained a
draft after an interrupted upload, inspect it before retrying. The workflow
does not replace published assets. For a code correction, push a new version.

To test packaging locally on Linux, check out the tag in a clean checkout
with no existing `build/release` directory, then run

```sh
blood pkg fetch
mkdir -p build
blood build eagle.main --release --frozen -o build/eagle
bash .github/package-release.sh "$tag"
```

The local command writes `build/release/` and makes no GitHub changes.
