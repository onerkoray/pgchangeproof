#!/usr/bin/env bash
# Run from the trusted checkout on a disposable Ubuntu 24.04 hosted runner.
set -euo pipefail
pg=${1:?major}
[[ $pg == 16 || $pg == 17 || $pg == 18 ]] || exit 2
export PCP_BIN="$PWD/target/release/pgchangeproof"
export TRUEUP_BIN="$PWD/.tools/trueup"
source scripts/portable-env.sh
cargo build --locked --release
work=$(mktemp -d)
image=''
finish() {
  "$PCP_BIN" cleanup || echo 'Worker cleanup failed' >&2
  if [[ $image == sha256:* ]]; then docker image rm "$image" >/dev/null || echo 'Image cleanup failed' >&2; fi
  rm -rf "$work"
}
trap finish EXIT
bash scripts/get-trueup.sh
# Use the official distribution repository. Avoid starting a system cluster.
if ! [[ -f /etc/apt/sources.list.d/pgdg.list || -f /etc/apt/sources.list.d/pgdg.sources ]]; then
  curl -fsSL --retry 3 https://www.postgresql.org/media/keys/ACCC4CF8.asc -o "$work/pgdg.asc"
  [[ $(gpg --show-keys --with-colons "$work/pgdg.asc" | awk -F: '$1=="fpr" && !seen++ {print $10}') == B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8 ]]
  sudo install -m644 "$work/pgdg.asc" /usr/share/keyrings/pcp-pgdg.asc
  echo 'deb [signed-by=/usr/share/keyrings/pcp-pgdg.asc] https://apt.postgresql.org/pub/repos/apt noble-pgdg main' | sudo tee /etc/apt/sources.list.d/pgdg.list
fi
sudo apt-get -q update
sudo install -d /etc/postgresql-common/createcluster.d
echo 'create_main_cluster = false' | sudo tee /etc/postgresql-common/createcluster.d/pcp.conf >/dev/null
sudo env DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends install "postgresql-$pg" "postgresql-client-$pg"
image=$(bash scripts/build-worker.sh "$pg")
sh ci/rehearse.sh "$pg" "$image" ../staged/plan.json ../delivery
