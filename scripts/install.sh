#!/usr/bin/env bash
set -eu
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ ! -f "$root/scripts/edge_setup.py" && -f "$root/edge_setup.py" ]]; then root="$(dirname -- "$root")"; fi
args=()
py=""
while (($#)); do
  case "$1" in
    --python) py=${2:?provide a Python 3.12 path}; shift 2;;
    --python=*) py=${1#*=}; shift;;
    *) args+=("$1"); shift;;
  esac
done
run_python() {
  command -v "$1" >/dev/null || return 1
  "$1" -I -B -c 'import platform,sys,os;sys.exit(not(sys.version_info[:2]==(3,12) and sys.maxsize>2**32 and platform.machine()==os.uname().machine))' 2>/dev/null || return 1
  exec "$1" -I -B "$root/scripts/edge_setup.py" "${args[@]}"
}
if [[ -n "$py" ]]; then
  run_python "$py" || { echo "Invalid --python. Require native 64-bit Python 3.12" >&2; exit 2; }
fi
for exe in python python3 python3.12; do run_python "$exe" || :; done
for uv in uv "$HOME/.local/bin/uv"; do
  if found=$("$uv" python find --offline --no-python-downloads 3.12 2>/dev/null); then run_python "$found" || :; fi
done
echo "Native Python 3.12 missing. With network approval use user-level uv python install 3.12 and retry --python PATH." >&2
exit 2
