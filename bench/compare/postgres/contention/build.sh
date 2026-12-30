#!/usr/bin/env bash
# From the checkout root. Preserve both original binaries for comparison.
set -euo pipefail
mkdir -p build
dir=bench/compare/postgres/contention
tmp=$(mktemp -d "$PWD/build/admission.XXXXXXXX")
cp package.lock workspace.blood "$tmp/"
git ls-files --cached --others --exclude-standard -z -- '*.blood' |
    tar --null -T - -cf - | tar -C "$tmp" -xf -
cd "$tmp"
case "${1:-pg}" in
  pg) patch --batch --fuzz=0 -p1 < "$OLDPWD/bench/compare/postgres/eagle/postgres.patch" ;;
  pg-profile) patch --batch --fuzz=0 -p1 < "$OLDPWD/bench/compare/postgres/eagle/postgres.patch"
              patch --batch --fuzz=0 -p1 < "$OLDPWD/$dir/eagle/profile.patch" ;;
  sqlite) ;;
  *) echo 'expected pg, pg-profile or sqlite' >&2; exit 1 ;;
esac
app=bench/compare/eagle
cp "$dir/admission.blood" "$app/"
sed -i '/Dep { name: "channelhttp"/p; /Dep { name: "channelhttp"/s/"channelhttp"/"keyed"/' "$app/package.blood"
sed -i 's/channelhttp.serve_using_on(/serve_catalog(/' "$app/main.blood"
grep -q 'serve_catalog(' "$app/main.blood"
blood build compareapp.main --release --frozen -o candidate
mv candidate "$OLDPWD/build/${1:-pg}-keyed"
