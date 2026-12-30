#!/bin/sh
set -eu
cd "$(dirname "$0")"
export MIX_ENV=prod
mix deps.get --only prod --check-locked
mix release --overwrite
