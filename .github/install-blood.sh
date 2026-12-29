#!/usr/bin/env bash
# All verification jobs use the workspace's exact compiler release.
set -euo pipefail

version=$(sed -nE 's/^[[:space:]]*toolchain:[[:space:]]*"([0-9]+\.[0-9]+\.[0-9]+)"[[:space:]]*,?[[:space:]]*$/\1/p' workspace.blood)
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Expected a single Blood release in workspace.blood" >&2
    exit 1
fi
installer="$RUNNER_TEMP/install-blood.sh"
curl -fsSL --retry 5 --retry-connrefused --connect-timeout 20 --max-time 90 \
    "https://raw.githubusercontent.com/anomalyco/blood/v$version/tools/install/install.sh" -o "$installer"
sh "$installer" --version "$version"
echo "$HOME/.blood/bin" >> "$GITHUB_PATH"
