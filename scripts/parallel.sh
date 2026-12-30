#!/bin/sh
# Run on a disposable local Docker daemon with two CPUs and sufficient memory.
set -eu
image16=${1:?provide PG16 image ID}
image17=${2:?provide PG17 image ID}
pcp=${PCP_BIN:-pgchangeproof}
plan=${PLAN_DIR:-examples/ledger}
root=$(mktemp -d)
export HOME="$root"
dock(){ docker --host unix:///var/run/docker.sock "$@"; }
trap 'rm -rf "$root"' EXIT
trial(){
 "$pcp" docker --pg "$1" --image "$2" --plan "$plan/safe.json" --out "$root/out$1" >"$root/r$1" 2>"$root/log$1"
}
trial 16 "$image16" & a=$!
trial 17 "$image17" & b=$!
for _ in $(seq 1 120); do
 id16=$(awk '/^run /{print $2}' "$root/log16" 2>/dev/null || true)
 id17=$(awk '/^run /{print $2}' "$root/log17" 2>/dev/null || true)
 if [ -n "$id16" ] && [ -n "$id17" ] && [ -s "$root/.pgchangeproof-m1/$id16" ] && [ -s "$root/.pgchangeproof-m1/$id17" ];then
   test "$id16" != "$id17"
   if [ "$(dock inspect --format '{{.State.Running}}' "pcp-$id16" "pcp-$id17" | grep -c true)" = 2 ];then
     echo "Overlapping runs $id16 $id17"
     "$pcp" cleanup
     seen=yes
     break
   fi
 fi
 sleep 0.2
done
status=0
wait "$a" || status=1
wait "$b" || status=1
cat "$root/log16" "$root/log17" "$root/r16" "$root/r17"
test "$status" = 0 && test "${seen:-no}" = yes || exit 1
for v in 16 17; do
 "$pcp" verify --bundle "$root/out$v"
 grep -q "postgres.*$v\." "$root/out$v/observations.json"
done
test -z "$(ls -A "$root/.pgchangeproof-m1")"
for id in "$id16" "$id17"; do
 test -z "$(dock ps -aq --filter "label=org.pgchangeproof.run=$id")"
done
echo 'PASS independent PG16 and PG17 runs'
