#!/usr/bin/env bash
# Run from a clean checkout after the frozen release build.
set -euo pipefail
export LC_ALL=C
tag=${1:?expected a version tag}

# Actions globs narrow the trigger. Reject malformed SemVer before packaging.
number='(0|[1-9][0-9]*)'
part="($number|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
build='[0-9a-zA-Z-]+'
version="^v${number}[.]${number}[.]$number(-$part([.]$part)*)?([+]$build([.]$build)*)?$"
if [[ ! $tag =~ $version ]]; then
  echo "Invalid version tag: $tag" >&2
  exit 1
fi
commit=$(git rev-parse --verify "refs/tags/$tag^{commit}")
test "$commit" = "$(git rev-parse HEAD)"
git diff --exit-code HEAD
repo=${GITHUB_REPOSITORY:-ealdent/blood-eagle}
cli="blood-eagle-${commit:0:8}-linux-x86_64"
out=build/release
stage=$(mktemp -d "$PWD"/build/package.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT

install -Dm755 build/eagle "$stage/$cli/eagle"
install -m644 LICENSE "$stage/$cli/"
pin=$(build/eagle version)
[[ $pin =~ ^eagle\ [0-9a-f]{40}$ ]]
pin=${pin#eagle }
# A tag can be valid while the CLI still points at another repository's history.
if ! git merge-base --is-ancestor "$pin" "$commit" ||
   ! git cat-file -e "$pin:workspace.blood" ||
   ! git cat-file -e "$pin:pkg/endpoint/package.blood"; then
  echo "Eagle's dependency pin must select a framework workspace in the tagged history." >&2
  exit 1
fi
compiler=$(sed -nE 's/^[[:space:]]*toolchain: "([0-9.]+)".*/\1/p' workspace.blood)
[[ $compiler =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]

mkdir "$out"
# Annotated tags supply the summary. Lightweight tags use the commit subject.
{
  if [[ $(git cat-file -t "refs/tags/$tag") == tag ]]; then
    git for-each-ref --format='%(contents:subject)%0a%0a%(contents:body)' "refs/tags/$tag"
  else
    git log -1 --format=%s "$commit"
  fi
  cat <<EOF

## Install Eagle on Linux x86-64

[Blood Eagle $tag](https://github.com/$repo/tree/$commit) includes the Eagle CLI and framework source.
Install [Blood $compiler](https://github.com/anomalyco/blood/releases/tag/v$compiler),
Clang 16 or newer and Git. Generated applications need read access to the repository.
See the [getting started guide](https://github.com/$repo/blob/$commit/README.md#getting-started)
for examples and current limitations.

Run these commands with GitHub CLI in an empty directory.

\`\`\`sh
gh release download $tag --repo $repo
sha256sum -c SHA256SUMS
tar -xzf $cli.tar.gz
./$cli/eagle version
\`\`\`

Eagle prints [the dependency revision for new projects](https://github.com/$repo/commit/$pin)
(\`${pin:0:8}\`). The release itself was built from \`$commit\`.
Use the attached \`source.tar.gz\` for checksum verification. GitHub also offers separate automatic source downloads.
EOF
} > "$out/RELEASE_NOTES.md"

install -m644 "$out/RELEASE_NOTES.md" "$stage/$cli/README.md"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$(git show -s --format=%ct "$commit")" \
    -C "$stage" -cf - "$cli" | gzip -n > "$out/$cli.tar.gz"
git archive --prefix="blood-eagle-${commit:0:8}/" "$commit" | gzip -n > "$out/source.tar.gz"
cd "$out"
sha256sum RELEASE_NOTES.md "$cli.tar.gz" source.tar.gz > SHA256SUMS
sha256sum --strict -c SHA256SUMS
