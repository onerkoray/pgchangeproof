#!/usr/bin/env bash
# All live migrations use a disposable Docker worker built from reviewed tools.
set -euo pipefail
cd "$(dirname "$0")/.."
export PCP_BIN=${PCP_BIN:-"$PWD/target/release/pgchangeproof"}
[[ -x $PCP_BIN ]]
out=${1:?Choose a new output directory}
mkdir -p "$(dirname "$out")"
mkdir "$out"
for pg in 16 17 18; do
    image=$(bash scripts/build-worker.sh "$pg")
    echo "$image" >"$out/worker-$pg.id"
    python3 scripts/test_migrations.py --binary "$PCP_BIN" --pg "$pg" --image "$image" --record "$out/pg$pg"
done
