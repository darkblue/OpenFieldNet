"""Select specialist suites from a Git comparison. Unknown inputs expand coverage."""

import os
import subprocess
from fnmatch import fnmatchcase

SUITES = (
    "browser",
    "arm64",
    "postgres",
    "native",
    "px4",
    "ardu",
    "transport",
    "media",
    "qgc",
    "scale",
    "sustained",
)
ALL = frozenset(SUITES)
BROAD = (
    ".github/*",
    "Makefile",
    "VERSION",
    "DEVELOPMENT_PHASE",
    "uv.lock",
    "pyproject.toml",
    "**/pyproject.toml",
    "**/package-lock.json",
    "**/package.json",
    "packages/protocol/*",
    "packages/transport/*",
    "packages/mavlink/*",
    "deployments/python.Dockerfile",
    "compose.yaml",
    "scripts/ci_scope.py",
    "scripts/bootstrap.py",
    "tests/conftest.py",
)
RULES = {
    "browser": (
        "apps/dashboard/*",
        "apps/center_api/*",
        "apps/simulator/*",
        "compose.review.yaml",
        "deployments/nginx.conf",
        "deployments/web.Dockerfile",
        "configs/scenes/*",
        "fixtures/*",
    ),
    "arm64": (
        "apps/center_api/*",
        "apps/simulator/*",
        "deployments/migrations/*",
        "configs/scenes/*",
    ),
    "postgres": (
        "apps/center_api/*/store.py",
        "apps/center_api/*/history*.py",
        "apps/center_api/*/edge_history.py",
        "apps/center_api/*/op_tables.py",
        "apps/center_api/*/ingest.py",
        "deployments/migrations/*",
        "scripts/check_postgres_batches.py",
        "configs/postgres/*",
    ),
    "native": (
        "packages/edge/*",
        "deployments/edge.Dockerfile",
        "deployments/systemd/*",
        "compose.edge*.yaml",
        "configs/edge/*",
        "configs/bench/*",
        "docs/deployment/*",
        "scripts/edge_*",
        "scripts/install.sh",
        "scripts/gnss_*",
        "scripts/preview_release.py",
        "scripts/phase74_lan.py",
        "scripts/phase75_bench.py",
        "scripts/check_phase75_bench.py",
        "scripts/ground_recorder.py",
        "scripts/ground_import.py",
        "tests/integration/test_edge_*",
        "tests/integration/test_collector_contract.py",
        "tests/integration/test_preview_release.py",
        "LICENSE",
        "NOTICE",
        "KNOWN_ISSUES.md",
    ),
    "px4": (
        "compose.sitl.yaml",
        "configs/mosquitto-sitl.*",
        "deployments/sitl.Dockerfile",
        "scripts/*sitl*",
        "scripts/benchmark_mavlink.py",
        "scripts/check_flight_logs.py",
        "apps/center_api/*/api.py",
        "apps/center_api/*/mavlink.py",
        "apps/center_api/*/sitl_stations.py",
        "apps/simulator/*/station.py",
        "apps/dashboard/src/MavlinkInspector.tsx",
        "apps/dashboard/playwright.sitl.config.ts",
        "apps/dashboard/tests/sitl.live.ts",
    ),
    "ardu": (
        "compose.ardupilot.yaml",
        "deployments/ardupilot.Dockerfile",
        "configs/mosquitto-ardu.*",
        "configs/ardupilot*",
        "apps/center_api/*/api.py",
        "apps/center_api/*/review.py",
        "apps/center_api/*/sitl_stations.py",
        "apps/center_api/*/station_membership.py",
        "apps/simulator/*/station.py",
        "apps/dashboard/src/FlightReview.tsx",
        "apps/dashboard/tests/review.live.ts",
        "apps/dashboard/playwright.review.config.ts",
        "scripts/check_sitl_stations.py",
        "scripts/check_dynamic_stations.py",
        "scripts/station_lab.py",
        "scripts/check_flight_logs.py",
        "scripts/check_scene_registration.py",
        "configs/scenes/*",
        "deployments/migrations/*",
    ),
    "transport": (
        "compose.zenoh.yaml",
        "configs/zenoh-router.json",
        "configs/transport/*",
        "scripts/*zenoh*.py",
        "scripts/check_router_recovery.py",
        "scripts/benchmark_mavlink.py",
        "scripts/phase74_lan.py",
        "scripts/check_phase74_lan.py",
        "scripts/benchmark_formats.py",
    ),
    "media": (
        "compose*media*.yaml",
        "apps/center_api/*/api.py",
        "apps/center_api/*/media.py",
        "apps/center_api/*/recorded_media.py",
        "apps/center_api/*/video*.py",
        "apps/dashboard/src/LiveVideo.tsx",
        "apps/dashboard/tests/media.live.ts",
        "scripts/*media*.py",
        "apps/dashboard/playwright.media.config.ts",
    ),
    "qgc": ("scripts/check_qgc_rtsp.py", "compose.media.yaml", "scripts/check_media_rtsp.py"),
    "scale": (
        "scripts/benchmark_matrix.py",
        "scripts/check_load_acceptance.py",
        "configs/mosquitto*",
        "apps/center_api/*/ingest.py",
        "apps/center_api/*/store.py",
        "deployments/migrations/*",
    ),
    "sustained": (
        "scripts/check_postgres_batches.py",
        "apps/center_api/*/store.py",
        "deployments/migrations/*",
    ),
}
BASIC_ONLY = (
    "README*",
    "CHANGELOG.md",
    "docs/*",
    "tests/*",
    "fixtures/*",
    "scripts/benchmark_ci.py",
)


def matches(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def select(paths: list[str]) -> frozenset[str]:
    result: set[str] = set()
    for path in paths:
        if matches(path, BROAD):
            return ALL
        matching = {suite for suite, rules in RULES.items() if matches(path, rules)}
        if not matching and not matches(path, BASIC_ONLY):
            return ALL
        result.update(matching)
    return frozenset(result)


def changed(base: str, head: str) -> list[str]:
    data = subprocess.check_output(
        ["git", "diff", "--no-renames", "--name-only", "-z", f"{base}...{head}", "--"],
        timeout=30,
    ).decode("utf-8")
    return data.rstrip("\0").split("\0") if data else []


def main() -> None:
    try:
        base, head = os.environ.get("BASE_SHA"), os.environ.get("HEAD_SHA")
        if not base or not head:
            raise ValueError("no comparison range")
        suites = select(changed(base, head))
    except (ValueError, subprocess.SubprocessError) as error:
        print(f"Complete specialist coverage selected ({type(error).__name__})")
        suites = ALL
    print("Selected specialist suites:", ", ".join(sorted(suites)) or "none")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        for suite in SUITES:
            print(f"{suite}={str(suite in suites).lower()}", file=output)


if __name__ == "__main__":
    main()
