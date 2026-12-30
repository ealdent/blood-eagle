#!/usr/bin/env bash
# Same four active slots, now shared by reads and updates for one book.
set -euo pipefail
dir=bench/compare/postgres/contention
mkdir -p build/bookwide
tmp=$(mktemp -d "$PWD/build/bookwide.XXXXXXXX")
cp package.lock workspace.blood "$tmp/"
git ls-files --cached --others --exclude-standard -z -- '*.blood' |
    tar --null -T - -cf - | tar -C "$tmp" -xf -
cd "$tmp"
patch --batch --fuzz=0 -p1 < "$OLDPWD/bench/compare/postgres/eagle/postgres.patch"
app=bench/compare/eagle
sed -e 's/if route_id != 8 {/if route_id != 8 \&\& route_id != 7 {/' \
    -e '/^\/\//d' -e 's/ByWrittenBook/ByBook/g' "$dir/admission.blood" > "$app/admission.blood"
grep -q 'route_id != 7' "$app/admission.blood"
sed -i '/Dep { name: "channelhttp"/p; /Dep { name: "channelhttp"/s/"channelhttp"/"keyed"/' "$app/package.blood"
sed -i 's/channelhttp.serve_using_on(/serve_catalog(/' "$app/main.blood"
grep -q 'serve_catalog(' "$app/main.blood"
blood build compareapp.main --release --frozen -o pg-keyed
mv pg-keyed "$OLDPWD/build/bookwide/pg-keyed"
