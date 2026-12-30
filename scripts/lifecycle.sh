#!/bin/sh
# Run on a disposable Linux Docker daemon. Expects a dedicated HOME and a built image.
set -eu
pg=${1:?major}
image=${2:?image}
pcp=${PCP_BIN:-pgchangeproof}
root=$(mktemp -d)
export HOME="$root"
label=org.pgchangeproof.run
dock(){ docker --host unix:///var/run/docker.sock "$@"; }
sentinel=$(dock create --network none --entrypoint /bin/sh "$image" -c true)
trap 'dock rm -f "$sentinel" >/dev/null; rm -rf "$root"' EXIT
trial(){
 "$pcp" docker --image "$image" --pg "$pg" --out "$root/out" --plan examples/ledger/safe.json "$@"
}
empty(){
 test ! -e "$root/out"
 test -z "$(ls -A "$root/.pgchangeproof-m1")"
 dock inspect "$sentinel" >/dev/null
}
# Exercise the host timeout and verify disappearance independently of the registry.
status=0
trial --deadline-s 1 2>"$root/timeout" || status=$?
test "$status" = 4
cat "$root/timeout"
grep -q 'docker deadline or cancellation' "$root/timeout"
id=$(awk '/^run /{print $2}' "$root/timeout")
test -n "$id"
test -z "$(dock ps -aq --filter "label=$label=$id")"
empty
echo "PASS deadline PG$pg"
for signal in TERM KILL; do
 "$pcp" docker --image "$image" --pg "$pg" --out "$root/out" --plan examples/ledger/safe.json >"$root/result" 2>"$root/status" &
 parent=$!
 count=0
 while :; do
   count=$((count+1)); test "$count" -lt 100
   id=$(awk '/^run /{print $2}' "$root/status")
   if [ -n "$id" ] && [ -s "$root/.pgchangeproof-m1/$id" ]; then
     cid=$(cat "$root/.pgchangeproof-m1/$id")
     if [ "$(dock inspect --format '{{.State.Running}}' "$cid")" = true ];then break; fi
   fi
   kill -0 "$parent"; sleep 0.2
 done
 "$pcp" cleanup
 test -e "$root/.pgchangeproof-m1/$id"
 kill -"$signal" "$parent"
 result=0;wait "$parent" || result=$?
 if [ "$signal" = TERM ];then
   test "$result" = 130
 else
   test "$result" = 137
   test -e "$root/.pgchangeproof-m1/$id"
   "$pcp" cleanup
 fi
 test -z "$(dock ps -aq --filter "id=$cid")"
 empty
 echo "PASS $signal PG$pg"
done
"$pcp" cleanup
empty
echo "PASS idempotent cleanup and unrelated container PG$pg"
