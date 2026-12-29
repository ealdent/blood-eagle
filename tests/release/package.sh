#!/usr/bin/env bash
# Keep tags and fake binaries in a repository with no remote.
set -euo pipefail
package="$PWD/.github/package-release.sh"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
git init -q -b main
git config user.name 'Release test'
git config user.email 'release@example.invalid'
git config commit.gpgSign false
git config tag.gpgSign false
echo '  toolchain: "1.2.3"' > workspace.blood
echo 'test license' > LICENSE
mkdir -p pkg/endpoint
echo 'Package { name: "endpoint" }' > pkg/endpoint/package.blood
git add LICENSE workspace.blood pkg/endpoint/package.blood
git commit -qm 'Test the lightweight tag fallback'
commit=$(git rev-parse HEAD)
mkdir build
cat >build/eagle <<EOF
#!/bin/sh
test "\$1" = version && echo "eagle $commit"
EOF
chmod +x build/eagle
git tag -a v1.2.3-rc.1 -m 'First candidate' -m 'Try the new generator.'
git tag v1.2.3+linux-build
git tag v1.2.3
for tag in v1.2.3-rc.1 v1.2.3 v1.2.3+linux-build; do
  bash "$package" "$tag"
  (
    cd build/release
    sha256sum --strict -c SHA256SUMS
    grep -Fq "gh release download $tag " RELEASE_NOTES.md
    grep -Fq 'Blood 1.2.3' RELEASE_NOTES.md
    if [[ $tag == v1.2.3-rc.1 ]]; then
      grep -Fq 'Try the new generator.' RELEASE_NOTES.md
    else
      grep -Fq 'Test the lightweight tag fallback' RELEASE_NOTES.md
    fi
    cli="blood-eagle-${commit:0:8}-linux-x86_64"
    tar -xzf "$cli.tar.gz"
    test "$("./$cli/eagle" version)" = "eagle $commit"
    cmp "$cli/LICENSE" ../../LICENSE
    cmp "$cli/README.md" RELEASE_NOTES.md
    tar -xzf source.tar.gz
    src="blood-eagle-${commit:0:8}"
    cmp "$src/workspace.blood" ../../workspace.blood
    test ! -e "$src/build"
  )
  mv build/release "build/$tag"
done

reject() {
  if bash "$package" "$1" >/dev/null 2>&1; then
    echo "Unexpectedly packaged $1" >&2
    exit 1
  fi
  test ! -e build/release
}

for tag in nightly v1 v1.2 v01.2.3 v1.2.3- v1.2.3-rc.01 v1.2.3+; do
  git tag "$tag"
  reject "$tag"
done
# An existing but unrelated commit must never be a release dependency.
unrelated=$(git commit-tree HEAD^{tree} -m 'Outside the tagged history')
sed -i "s/$commit/$unrelated/" build/eagle
reject v1.2.3
sed -i "s/$unrelated/$commit/" build/eagle
git commit --allow-empty -qm 'Move past the tag'
reject v1.2.3
