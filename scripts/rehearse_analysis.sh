#!/bin/sh
# Use a new output path for each major. Run on an isolated test machine.
set -eu
pg=${1:?PostgreSQL major}
worker=${2:?native-lab or immutable Docker image ID}
out=${3:?new directory}
case "$pg" in 16|17|18) ;; *) exit 2;; esac
mkdir "$out"
for scenario in neutral additive index_loss drift residual inverse_error data_loss untested rollback partial; do
  case "$scenario" in
    rollback|partial) dir=ledger;;
    *) dir=analysis;;
  esac
  echo "Case $scenario"
  sh ci/rehearse.sh "$pg" "$worker" "examples/$dir/$scenario.json" "$out/$scenario"
done
