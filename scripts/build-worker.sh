#!/usr/bin/env bash
# Assemble an offline worker from reviewed Debian binaries. No host configuration or databases.
set -euo pipefail
cd "$(dirname "$0")/.."
pg=${1:?Expected PostgreSQL major 16, 17 or 18}
[[ $pg == 16 || $pg == 17 || $pg == 18 ]] || exit 2
[[ $(uname -sm) == "Linux x86_64" ]] || exit 2
prefix=${PG_SYSROOT:-}
pcp=${PCP_BIN:-target/release/pgchangeproof}
trueup=${TRUEUP_BIN:-$(command -v trueup)}
[[ $("$trueup" --version) == "trueup 0.8.2" ]]
pgroot=/usr/lib/postgresql/$pg
[[ $("$prefix$pgroot/bin/postgres" --version) == "postgres (PostgreSQL) $pg."* ]]
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
mkdir -p "$root"/{bin,etc,tmp,proc,sys,dev,lib64,usr/share/zoneinfo/Etc,usr/share/postgresql} "$root$pgroot"/{bin,lib}
printf 'postgres:x:999:999:postgres:/tmp:/bin/sh\n' > "$root/etc/passwd"
printf 'postgres:x:999:\n' > "$root/etc/group"
install -m755 "$pcp" "$root/bin/pgchangeproof"
install -m755 "$trueup" "$root/bin/trueup"
install -m755 /bin/dash "$root/bin/sh"
cp -L /usr/share/zoneinfo/Etc/UTC "$root/usr/share/zoneinfo/Etc/"
cp -L /usr/share/zoneinfo/UTC "$root/usr/share/zoneinfo/"
cp -a "$prefix/usr/share/postgresql/$pg" "$root/usr/share/postgresql/"
cp -L "$prefix$pgroot"/bin/{postgres,initdb,pg_ctl,pg_dump,pg_restore} "$root$pgroot/bin/"
cp -L "$prefix$pgroot"/lib/{plpgsql,dict_snowball}.so "$root$pgroot/lib/"
deps=$(ldd "$root"/bin/* "$root$pgroot"/{bin,lib}/*)
if grep -q 'not found' <<<"$deps"; then echo 'Unresolved library' >&2;exit 1;fi
while read -r lib; do
  [[ -n "$lib" ]] || continue
  # The worker has no loader cache. Libraries from other directories need a default path.
  case "$lib" in
    /lib/*|/usr/lib/*) target=$lib ;;
    *) target=/usr/lib/x86_64-linux-gnu/${lib##*/} ;;
  esac
  mkdir -p "$root$(dirname "$target")"
  cp -L "$lib" "$root$target"
done < <(awk '/=> \// {print $3}' <<<"$deps" | sort -u)
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64/"
chmod 755 "$root"
tar --numeric-owner --owner=0 --group=0 -C "$root" -cf - . |
  docker --host unix:///var/run/docker.sock import - 
