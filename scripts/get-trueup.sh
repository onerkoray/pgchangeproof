#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -sm)" == "Linux x86_64" ]] || { echo "This helper targets x86-64 Linux." >&2; exit 2; }
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
# The digest below fixes the content. The location is a deployment setting.
url=${TRUEUP_ARCHIVE_URL:?Set TRUEUP_ARCHIVE_URL to an HTTPS copy of the trueup 0.8.2 Linux archive}
[[ $url == https://* ]] || { echo "TRUEUP_ARCHIVE_URL must use HTTPS." >&2; exit 2; }
curl --proto '=https' --proto-redir '=https' --retry 3 --max-time 120 --fail --silent --show-error --location "$url" -o "$dir/trueup.tar.gz"
echo "ed4c0d857c86cedcb16153c4481a4dc5d4d4954161d55e9645c15e605a4e0207  $dir/trueup.tar.gz" | sha256sum --check
tar -xzf "$dir/trueup.tar.gz" -C "$dir" trueup-x86_64-unknown-linux-gnu/trueup
mkdir -p .tools
install -m755 "$dir/trueup-x86_64-unknown-linux-gnu/trueup" .tools/trueup
.tools/trueup --version
