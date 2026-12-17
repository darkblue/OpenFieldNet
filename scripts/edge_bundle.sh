#!/bin/sh
# Build an offline wheelhouse on the target Linux architecture.
set -eu
if [ "$#" -ne 1 ]; then
  echo "usage: sh scripts/edge_bundle.sh OUTPUT_DIRECTORY" >&2
  exit 2
fi
if [ -n "$(git status --porcelain --untracked-files=normal -- docs/deployment/edge-update-*.zh-CN.md docs/deployment/edge-release-management.zh-CN.md VERSION KNOWN_ISSUES.md docs/deployment/edge-upgrade-rollback.zh-CN.md uv.lock pyproject.toml LICENSE NOTICE   packages/edge packages/mavlink packages/protocol packages/transport scripts/edge_bundle.sh scripts/gnss_*.py configs/edge/gnss.toml docs/deployment/gnss-*.md scripts/install.sh docs/deployment/edge-install-quickstart.zh-CN.md docs/deployment/edge-legacy-migration.zh-CN.md scripts/edge_install.py scripts/edge_environment.py scripts/edge_setup.py scripts/edge_layout.py scripts/edge_normalize.py scripts/edge_field.py scripts/edge_channel.py scripts/edge_update.py scripts/edge_pi_config.py scripts/edge_pi_bench.py scripts/edge_bench_evidence.py scripts/phase75_bench.py scripts/phase74_lan.py scripts/ground_recorder.py scripts/ground_import.py configs/bench docs/deployment/phase-07-5-integrated-bench.zh-CN.md docs/deployment/phase-07-7-*.md docs/deployment/time-reference-bench.zh-CN.md docs/deployment/phase-07-6-*.md docs/deployment/xbox-1708-acceptance.zh-CN.md   configs/edge/raspberry-pi deployments/systemd docs/deployment/raspberry-pi.md   docs/deployment/phase-07-hardware-bench.md docs/deployment/raspberry-pi-quickstart.zh-CN.md)" ]; then
  echo "Commit candidate source inputs before attributing the wheelhouse to a Git commit" >&2
  exit 2
fi
output=$1
mkdir -p "$output"
if [ -n "$(ls -A "$output")" ]; then
  echo "Bundle output directory must be empty" >&2
  exit 2
fi
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
uv lock --check
for package in ofn-edge ofn-mavlink ofn-protocol ofn-transport; do
  uv build --package "$package" --wheel --out-dir "$scratch/wheels"
done
# uv adds a hidden .gitignore to its output. Only distribute wheel files.
cp "$scratch"/wheels/*.whl "$output/"
uv export --locked --package ofn-edge --extra network --extra integrity --no-dev --no-emit-workspace --output-file "$scratch/edge.txt"
uv export --locked --package ofn-mavlink --no-dev --no-emit-workspace --output-file "$scratch/station.txt"
uv export --locked --package ofn-transport --extra zenoh --no-dev --no-emit-workspace --output-file "$scratch/zenoh.txt"
for requirement in edge station zenoh; do
  python -m pip download --require-hashes --only-binary=:all: --dest "$output" -r "$scratch/$requirement.txt"
done
{
  uname -srm
  python --version
  uv --version
} > "$output/environment.txt"
mkdir -p "$output/scripts" "$output/configs/edge" "$output/configs/bench" "$output/deployments" "$output/docs"
cp docs/deployment/edge-update-*.zh-CN.md docs/deployment/edge-release-management.zh-CN.md docs/deployment/edge-upgrade-rollback.zh-CN.md KNOWN_ISSUES.md "$output/docs/"
cp scripts/install.sh "$output/"
cp scripts/gnss_*.py "$output/scripts/"
cp configs/edge/gnss.toml "$output/configs/edge/"
cp docs/deployment/gnss-*.md "$output/docs/"
cp packages/edge/src/ofn_edge/storage_guard.py "$output/scripts/"
cp docs/deployment/edge-install-quickstart.zh-CN.md docs/deployment/edge-legacy-migration.zh-CN.md "$output/docs/"
cp VERSION uv.lock LICENSE NOTICE "$output/"
cp scripts/edge_install.py scripts/edge_environment.py scripts/edge_setup.py scripts/edge_layout.py scripts/edge_normalize.py scripts/edge_field.py scripts/edge_channel.py scripts/edge_update.py scripts/edge_pi_config.py scripts/edge_pi_bench.py scripts/edge_bench_evidence.py scripts/phase75_bench.py scripts/phase74_lan.py scripts/ground_recorder.py scripts/ground_import.py "$output/scripts/"
cp configs/bench/phase-07-5.toml configs/bench/ground-lan.toml configs/bench/ground-setup.json "$output/configs/bench/"
cp -r configs/edge/raspberry-pi "$output/configs/edge/"
cp -r deployments/systemd "$output/deployments/"
cp docs/deployment/raspberry-pi.md docs/deployment/phase-07-hardware-bench.md \
  docs/deployment/raspberry-pi-quickstart.zh-CN.md \
  docs/deployment/phase-07-5-integrated-bench.zh-CN.md docs/deployment/phase-07-7-*.md docs/deployment/time-reference-bench.zh-CN.md docs/deployment/phase-07-6-*.md docs/deployment/xbox-1708-acceptance.zh-CN.md "$output/docs/"
if [ -n "${GITHUB_RUN_ID:-}" ]; then
  set -- --build-id "gha-$GITHUB_RUN_ID.${GITHUB_RUN_ATTEMPT:-1}"
else
  set --
fi
python -B scripts/edge_install.py manifest --bundle "$output" --commit "$(git rev-parse HEAD)" "$@"
