#!/usr/bin/env bash
# Builds the ptv that people download, with its version, commit and date filled in.
# usage: tools/build-release.sh TARGET OUT, such as tools/build-release.sh macos-arm64 build/ptv
set -euo pipefail
cd "$(dirname "$0")/.."

version=$(tr -d '\r\n' < VERSION)
commit=$(git rev-parse HEAD)
built=$(date -u +%Y-%m-%dT%H:%M:%SZ)
source=cli/version.blood
saved=$(mktemp)
cp "$source" "$saved"
trap 'cp "$saved" "$source"; rm "$saved"' EXIT
sed -e "s/^const VERSION: .*/const VERSION: str = \"$version\"/" \
  -e "s/^const COMMIT: .*/const COMMIT: str = \"$commit\"/" \
  -e "s/^const BUILT: .*/const BUILT: str = \"$built\"/" "$saved" > "$source"
mkdir -p "$(dirname "$2")"
blood build ptvcli.main --release --target "$1" -o "$2"
"$2" version --json | python3 -c "import json, sys; got = json.load(sys.stdin); sys.exit(0 if (got['version'], got['commit']) == ('$version', '$commit') else f'built the wrong version: {got}')"
