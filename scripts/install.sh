#!/bin/sh
# Run the reviewed installer with a separately trusted verifier.
set -eu
exec python3 -I "$(dirname "$0")/install.py" "$@"
