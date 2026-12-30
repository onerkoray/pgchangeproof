#!/bin/sh
# Build a diskless guest from a trusted, staged Linux root and matching kernel modules.
set -eu
test "$#" = 6 || { echo "Usage: build-image.sh MAJOR ROOTFS BUSYBOX MODULES CLIENT_BIN OUTPUT" >&2; exit 2; }
case "$1" in 16|17|18) ;; *) exit 2;; esac
pg=$1
stage=$2
busy=$3
modules=$4
clients=$5
out=$6
if test -e "$out" || test -L "$out"; then echo "Output already exists" >&2; exit 2; fi
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -a "$stage/." "$tmp/"
rm -f "$tmp/init" "$tmp/failover.ko" "$tmp/net_failover.ko" "$tmp/virtio_net.ko"
mkdir -p "$tmp/bin" "$tmp/dev" "$tmp/proc" "$tmp/sys" "$tmp/tmp"
rm -f "$tmp/bin/pgchangeproof" "$tmp/bin/sh" "$tmp/bin/busybox"
cp "$busy" "$tmp/bin/busybox"
chmod 755 "$tmp" "$tmp/bin" "$tmp/bin/busybox"
ln -s busybox "$tmp/bin/sh"
bin="$tmp/usr/lib/postgresql/$pg/bin"
test -f "$bin/../lib/libpqwalreceiver.so" || { echo "Missing PostgreSQL WAL receiver" >&2; exit 3; }
for exe in psql pg_basebackup pg_rewind; do
  test "$(od -An -tx1 -N4 "$clients/$exe" | tr -d '[:space:]')" = 7f454c46 || {
    echo "Supply the actual Linux client executable for $exe" >&2
    exit 3
  }
  test "$clients/$exe" -ef "$bin/$exe" || cp -L "$clients/$exe" "$bin/"
done
chmod 755 "$bin/psql" "$bin/pg_basebackup" "$bin/pg_rewind"
for exe in postgres initdb pg_ctl psql pg_basebackup pg_rewind pg_controldata pg_checksums; do test -x "$bin/$exe"; done
builtin=$(find "$modules" -name modules.builtin -print -quit)
for module in failover net_failover virtio_net; do
  file=$(find "$modules" -name "$module.ko*" -print -quit)
  case "$file" in
    *.ko) cp "$file" "$tmp/$module.ko" ;;
    *.ko.xz) xz -dc "$file" >"$tmp/$module.ko" ;;
    *.ko.zst) zstd -qdc "$file" >"$tmp/$module.ko" ;;
    *) if test -z "$builtin" || ! grep -q "/$module\.ko\$" "$builtin"; then
         echo "Missing kernel driver $module" >&2
         exit 3
       fi ;;
  esac
done
sed "s/MAJOR/$pg/" "$(dirname "$0")/init" >"$tmp/init"
chmod 755 "$tmp/init"
(cd "$tmp" && find . -print0 | cpio --null -o --quiet -H newc --owner=0:0) >"$out"
