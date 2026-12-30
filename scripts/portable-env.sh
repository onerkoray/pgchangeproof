# Source from the checkout root before compiling test or distribution binaries.
# Separate rustc arguments with ASCII unit separators so paths may include spaces.
export CARGO_ENCODED_RUSTFLAGS="$(printf '%s\037%s\037%s\037%s' \
  "--remap-path-prefix=$PWD=/src" \
  "--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo" \
  "--remap-path-prefix=$HOME=/builder" \
  '-Cstrip=symbols')"
