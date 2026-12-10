#!/bin/sh
# Report the current workspace and optional SITL runtime. Read-only.
set -eu
df -h .
if [ -r /sys/fs/cgroup/cpu.max ]; then
    printf 'Effective CPU and memory limits\n'
    cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max
fi
if command -v docker >/dev/null 2>&1; then
    docker system df
    docker compose -f compose.yaml -f compose.sitl.yaml --profile sitl ps
    docker ps -q --filter label=com.docker.compose.project=openfieldnet | xargs -r docker stats --no-stream
fi
