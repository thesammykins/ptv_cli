#!/usr/bin/env bash
# Installs the Blood compiler that workspace.blood pins into ~/.blood. The orb setup and CI both run this.
# When the pin changes, copy the new hashes from the release's SHA256SUMS.txt.
set -euo pipefail

version=0.0.19
case "$(uname -sm)" in
  "Linux x86_64") host=linux-x86_64 hash=1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8 ;;
  "Linux aarch64") host=linux-arm64 hash=248d179c4d42c238a05ab8508b5de2c9ee32782290532274e8056393e46d1e90 ;;
  "Darwin arm64") host=macos-arm64 hash=7cbb55dae59d7224e2d1fb1c6a204a4d360105c258f7a8a0e463637ced922128 ;;
  *) echo "Blood $version has no compiler for $(uname -sm)" >&2; exit 1 ;;
esac

root="$HOME/.blood"
installed="$root/toolchains/v$version"
if [ ! -x "$installed/blood" ]; then
  mkdir -p "$root/toolchains"
  staging=$(mktemp -d "$root/staging.XXXXXX")
  trap 'chmod -R u+w "$staging" && rm -rf "$staging"' EXIT
  curl -fsSL "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-$host.tar.gz" \
    -o "$staging/blood.tar.gz"
  if command -v sha256sum >/dev/null; then check=(sha256sum -c -); else check=(shasum -a 256 -c -); fi
  echo "$hash  $staging/blood.tar.gz" | "${check[@]}" >/dev/null
  mkdir "$staging/toolchain"
  tar -xzf "$staging/blood.tar.gz" -C "$staging/toolchain"
  mv "$staging/toolchain" "$installed"
fi
mkdir -p "$root/bin"
ln -sfn "$installed/blood" "$root/bin/blood"
"$root/bin/blood" --version
