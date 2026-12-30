#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PCP_BIN=${PCP_BIN:-"$PWD/target/release/pgchangeproof"}
[[ -x $PCP_BIN ]]
out=${1:?Use a new unique matrix output path}
mkdir -p "$(dirname "$out")"
mkdir "$out"
for pg in 16 17 18; do
    image=$(bash scripts/build-worker.sh "$pg")
    echo "$image" >"$out/worker-$pg.id"
    python3 scripts/test_lab.py --binary "$PCP_BIN" --pg "$pg" --docker-image "$image" --record "$out/pg$pg"
    sh scripts/lifecycle.sh "$pg" "$image"
done
