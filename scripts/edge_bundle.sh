#!/bin/sh
# Build an offline wheelhouse on the target Linux architecture.
set -eu
if [ "$#" -ne 1 ]; then
  echo "usage: sh scripts/edge_bundle.sh OUTPUT_DIRECTORY" >&2
  exit 2
fi
output=$1
mkdir -p "$output"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
for package in ofn-edge ofn-mavlink ofn-protocol ofn-transport; do
  uv build --package "$package" --wheel --out-dir "$output"
done
uv export --locked --package ofn-edge --extra network --extra integrity --no-dev --no-emit-workspace --output-file "$scratch/edge.txt"
uv export --locked --package ofn-mavlink --no-dev --no-emit-workspace --output-file "$scratch/station.txt"
uv export --locked --package ofn-transport --extra zenoh --no-dev --no-emit-workspace --output-file "$scratch/zenoh.txt"
for requirement in edge station zenoh; do
  python -m pip download --require-hashes --only-binary=:all: --dest "$output" -r "$scratch/$requirement.txt"
done
(
  cd "$output"
  sha256sum ./*.whl > SHA256SUMS
)
{
  uname -srm
  python --version
  uv --version
} > "$output/environment.txt"
python scripts/edge_install.py manifest --bundle "$output" --commit "$(git rev-parse HEAD)"
