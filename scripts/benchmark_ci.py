"""Measure cold, warm, and incremental Python CI with isolated caches and JUnit."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ci_scope import changed, select


def timed(command: list[str], env: dict[str, str], log: Path) -> float:
    start = time.monotonic()
    with log.open("w") as output:
        subprocess.run(
            command, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=260, check=True
        )
    return round(time.monotonic() - start, 3)


def summarize(report: Path) -> dict:
    tests = list(ET.parse(report).iter("testcase"))
    return {
        "functions": len({(r.get("classname"), r.get("name", "").split("[", 1)[0]) for r in tests}),
        "cases": len(tests),
        "seconds": round(sum(float(r.get("time", "0")) for r in tests), 3),
    }


def incremental_scope(root: Path) -> list[str]:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    root.mkdir()
    git("init", "-q")
    git("config", "user.name", "CI benchmark")
    git("config", "user.email", "ci@example.invalid")
    git("commit", "-qm", "base", "--allow-empty")
    base = git("rev-parse", "HEAD")
    target = root / "apps/dashboard/src/FieldMap.tsx"
    target.parent.mkdir(parents=True)
    target.write_text("// synthetic incremental viewport edit\n")
    git("add", ".")
    git("commit", "-qm", "frontend-only edit")
    previous = Path.cwd()
    try:
        os.chdir(root)
        return sorted(select(changed(base, "HEAD")))
    finally:
        os.chdir(previous)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="empty output directory for timings and JUnit")
    args = parser.parse_args()
    output = args.directory.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("use an empty output directory")
    measurements = []
    with tempfile.TemporaryDirectory(dir=output) as folder:
        work = Path(folder)
        for profile in ("cold", "warm", "incremental"):
            env = dict(os.environ)
            env.pop("UV_NO_SYNC", None)
            env["UV_CACHE_DIR"] = str(work / "uv-cache")
            env["UV_PROJECT_ENVIRONMENT"] = str(
                work / ("cold-venv" if profile == "cold" else "warm-venv")
            )
            row = {"profile": profile}
            row["sync_s"] = timed(
                ["uv", "sync", "--locked", "--all-packages"], env, output / (profile + "-sync.log")
            )
            for suite in ("test-fast", "test"):
                prefix = output / f"{profile}-{suite}"
                report = prefix.with_suffix(".xml")
                row[suite] = {
                    "wall_s": timed(
                        ["make", suite, f"PYTEST_ARGS=-q --junitxml={report} --durations=20"],
                        env,
                        prefix.with_suffix(".log"),
                    ),
                    **summarize(report),
                }
            if profile == "incremental":
                row["incremental_specialists"] = incremental_scope(work / "incremental")
            measurements.append(row)
            (output / "measurements.json").write_text(
                json.dumps(
                    {
                        "platform": platform.platform(),
                        "head": subprocess.check_output(
                            ["git", "rev-parse", "HEAD"], text=True
                        ).strip(),
                        "worktree_clean": not subprocess.check_output(
                            ["git", "status", "--porcelain"]
                        ),
                        "measurements": measurements,
                    },
                    indent=2,
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
