#!/bin/sh
# Rejection is data. Only the fan-in gate is allowed to endorse a merge.
set -eu
umask 077
pg=${1:?major}
image=${2:?image or native-lab}
plan=${3:?plan}
out=${4:?new destination}
pcp=${PCP_BIN:-pgchangeproof}
case "$pg" in 16|17|18) ;; *) exit 2;; esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$pcp" check --plan "$plan" >/dev/null
if [ "$image" = native-lab ]; then
  "$pcp" doctor --pg "$pg" >/dev/null
  set -- run
else
  "$pcp" doctor --docker >/dev/null
  set -- docker --pg "$pg" --image "$image"
fi
rc=0
"$pcp" "$@" --plan "$plan" --out "$work/bundle" >"$work/run" || rc=$?
case "$rc" in 0|1|3) ;; *) exit "$rc";; esac
pin=$(sed -n 's/.*"manifest_sha256":"\([a-f0-9]*\)".*/\1/p' "$work/run")
[ "${#pin}" = 64 ] || exit 4
"$pcp" pack --bundle "$work/bundle" --sha256 "$pin" --out "$work/evidence.pcpe" >/dev/null
set -- audit --pg "$pg" --plan "$plan" --bundle "$work/evidence.pcpe" --sha256 "$pin"
if [ "$image" != native-lab ]; then set -- "$@" --require-docker; fi
audit=0
"$pcp" "$@" >"$work/audit" || audit=$?
[ "$rc" = "$audit" ] && [ -s "$work/audit" ] || exit 4
mkdir "$out"
cp "$work/evidence.pcpe" "$out/"
printf '%s\n' "$pin" >"$out/manifest.sha256"
printf 'PostgreSQL %s audit exit=%s manifest=%s\n' "$pg" "$audit" "$pin"
