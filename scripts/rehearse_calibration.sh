#!/bin/sh
# Run from the repository root with disposable synthetic databases only.
set -eu
pg=${1:?major}
worker=${2:?native-lab or local Docker image ID}
out=${3:?new output directory}
repeat=${4:-5}
case "$pg" in 16|17|18) ;; *) exit 2;; esac
case "$repeat" in 3|4|5|6|7|8|9) ;; *) exit 2;; esac
mkdir "$out"
round=1
while [ "$round" -le "$repeat" ];do
  if [ $((round%2)) -eq 1 ];then
    set -- serial control index_loss delay
  else
    set -- delay index_loss control serial
  fi
  for trial do
    echo "Repetition $round, $trial"
    sh ci/rehearse.sh "$pg" "$worker" "examples/calibration/$trial.json" "$out/$trial-$round"
  done
  round=$((round+1))
done
