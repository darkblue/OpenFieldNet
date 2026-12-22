"""Exercise the exact single-architecture Bash kit in an isolated HOME on native CI."""

import json
import os
import platform
import sqlite3
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import edge_install as tool
from edge_channel import ARCH
from edge_publish import create, deployment


def trial(root, work):
    out = work / "candidate"
    create(root, out, [(ARCH, platform.machine())])
    kit = work / "Download" / "ofn kit"
    deployment(root, out, kit, ARCH)
    assert len(list(kit.glob("*.zip"))) == 1
    pin = tool.digest_file(kit / "release-index.json")
    target = json.loads((kit / "release-index.json").read_text())["assets"][ARCH]["manifest_sha256"]
    home = work / "home"
    home.mkdir()
    opts = ["--unsigned-index", pin, "--approve", target, "--node", "pi4-fixed"]

    def launch(*args, ok=True):
        result = subprocess.run(
            ["bash", kit / "install.sh", "--json", *args],
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("XDG_")},
                "HOME": str(home),
            },
            text=True,
            capture_output=True,
            timeout=210,
            check=False,
        )
        assert result.returncode == (0 if ok else 2), (result.stdout[-1500:], result.stderr[-500:])
        return json.loads(result.stdout.splitlines()[-1])

    state = home / ".local/state/openfieldnet-edge"
    state.mkdir(parents=True)
    state.chmod(0o775)
    assert "0775" in launch(*opts, ok=False)["reason"]
    assert stat.S_IMODE(state.stat().st_mode) == 0o775
    state.chmod(0o700)
    first = launch(*opts, "--smoke")
    assert (
        first["storage"]["database"]
        and first["runtime"] == "RUNTIME_SMOKE_PASSED"
        and first["service"] == "SERVICE_PENDING"
    )
    observed = launch("status", "--node", "pi4-fixed")
    assert (
        observed["last_smoke"]["runtime"] == "RUNTIME_SMOKE_PASSED" and not observed["interrupted"]
    )
    assert observed["last"]["storage"]["probe"] == "TEMP_WAL_PASS"
    old = home / ".local/share/openfieldnet-edge"
    cfg = home / ".config/openfieldnet/edge.toml"
    before = tool.digest_file(state / "edge.db")
    assert launch(*opts, ok=False)["state"] == "BLOCKED"
    # Create a real receipt-less virtual environment via the supported wheel-only path.
    revision = "6b5d97a"
    for name in subprocess.check_output(
        [
            "git",
            "ls-tree",
            "-r",
            "--name-only",
            revision,
            "packages/edge",
            "scripts/edge_install.py",
        ],
        text=True,
    ).splitlines():
        dest = work / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(subprocess.check_output(["git", "show", revision + ":" + name]))
    subprocess.run(
        [
            "uv",
            "build",
            "--no-sources",
            "--wheel",
            work / "packages/edge",
            "--out-dir",
            work / "legacy-wheels",
        ],
        check=True,
    )
    wheel = next((work / "legacy-wheels").glob("ofn_edge-0.1.0-*.whl"))
    legacy = home / "legacy"
    subprocess.run(
        [
            sys.executable,
            work / "scripts/edge_install.py",
            "--prefix",
            legacy,
            "install",
            "--wheel",
            wheel,
            "--sha256",
            tool.digest_file(wheel),
        ],
        check=True,
        capture_output=True,
    )
    cfg = home / "legacy.toml"
    cfg.write_text(
        Path("configs/edge/robot.toml")
        .read_text()
        .replace("edge-robot-lab", "pi4-fixed")
        .replace("robot-edge", "fixed-station")
    )
    subprocess.run(
        [legacy / "current/bin/ofn-edge", "--config", cfg, "run", "--samples", "2"],
        check=True,
        capture_output=True,
    )
    source = home / "state/robot/edge.db"
    original = tool.digest_file(source)
    assert (
        launch("inspect-legacy", "--prefix", legacy, "--config", cfg)["current"]["state"]
        == "LEGACY_IDENTIFIED"
    )
    new = home / "new"
    copied = home / "copy"
    migrated = launch(
        "migrate-legacy",
        "--instance",
        "copy",
        *opts,
        "--legacy-prefix",
        legacy,
        "--legacy-config",
        cfg,
        "--prefix",
        new,
        "--config",
        home / "copy.toml",
        "--state-dir",
        copied,
        "--copy-db",
    )
    assert migrated["installation"] == "INSTALLATION_COMPLETED"
    with sqlite3.connect((copied / "edge.db").as_uri() + "?mode=ro", uri=True) as db:
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] > 0
    assert (
        tool.digest_file(state / "edge.db") == before
        and tool.digest_file(source) == original
        and (old / "current").is_symlink()
        and not (legacy / "current" / tool.RECEIPT).exists()
    )
    installed = launch("gnss", "install", "--approve", "ofn-gnss.service")
    assert installed["running"] == "UNKNOWN"
    binding = json.loads((old / "maintenance/layout.json").read_bytes())
    assert binding["state"] == str(state)
    assert binding["gnss"]["state"] == str(home / ".local/state/openfieldnet-gnss")
    assert Path(binding["gnss"]["cli"]).resolve() == (old / "current/bin/ofn-gnss").resolve()
    assert (
        launch("gnss", "install", "--approve", "ofn-gnss.service")["installed"]
        == installed["installed"]
    )
    test_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("XDG_")},
        "HOME": str(home),
    }
    test_env.pop("PYTHONPATH", None)
    manifest = tool.verify(root / ("pi-" + ARCH))
    subprocess.run(
        [
            old / "current/bin/python",
            "-I",
            "-c",
            "from importlib.metadata import distribution; d=distribution('ofn-edge'); assert callable(next(e for e in d.entry_points if e.name=='ofn-gnss').load())",
        ],
        check=True,
        env=test_env,
        cwd=home,
    )
    crsf_installed = launch("crsf", "install", "--approve", "ofn-crsf.service")
    assert crsf_installed["running"] == "UNKNOWN"
    assert (home / ".local/bin/ofn-crsf").resolve() == (old / "current/bin/ofn-crsf").resolve()
    managed = launch("mavlink", "install", "--approve", "ofn-mavlink.service")
    assert managed["running"] == "UNKNOWN"
    remoteid = {}
    if manifest.get("feature_manifest", {}).get("remoteid_ble_monitor") == "INCLUDED":
        launch("remoteid", "install", "--approve", "ofn-remoteid.service")
        program = home / ".local/bin/ofn-remoteid"
        assert program.resolve() == (old / "current/bin/ofn-remoteid").resolve()
        binding = json.loads((old / "maintenance/layout.json").read_bytes())
        assert binding["remoteid"]["state"] != binding["gnss"]["state"]
    else:
        program = None
    kit.rename(work / "removed-download")
    if program:

        def rid(*options):
            return json.loads(
                subprocess.check_output(
                    [program, *options], cwd=home, env=test_env, text=True, timeout=60
                )
            )

        assert rid("--build-info")["feature_manifest"]["remoteid_history"] == "INCLUDED"
        assert rid("status")["state"] == "DISABLED"
        report = rid("self-test")
        assert report["result"] == "PASS" and report["hardware"] == "NOT_RUN", report
        remoteid = {
            "arch": ARCH,
            "manifest_sha256": target,
            "distribution": "PASS",
            "rebuild": "PASS",
            "hardware": "NOT_RUN",
        }

    def mavlink(*options):
        return json.loads(
            subprocess.check_output(
                [home / ".local/bin/ofn-mavlink", *options],
                cwd=home,
                env=test_env,
                text=True,
                timeout=60,
            )
        )

    assert mavlink("--build-info")["feature_manifest"]["mavlink_passive"] == "INCLUDED"
    assert mavlink("status")["state"] == "DISABLED"
    for level in (1, 2, 4):
        result = mavlink("self-test", "--level", str(level), "--seconds", "2")
        assert result["result"] == "PASS", result
        if level == 2:
            assert result["byte_identical"]
    together = mavlink("self-test", "--level", "2", "--seconds", "2", "--parallel-gnss")
    assert together["result"] == "PASS" and all(
        r["byte_identical"] for r in together["collectors"].values()
    ), together

    def crsf(*options):
        return json.loads(
            subprocess.check_output(
                [home / ".local/bin/ofn-crsf", *options],
                cwd=home,
                env=test_env,
                text=True,
                timeout=50,
            )
        )

    identity = crsf("--build-info")
    assert (
        identity["verification"] == "MATCH"
        and identity["feature_manifest"]["crsf_raw"] == "INCLUDED"
    )
    assert crsf("status")["state"] == "DISABLED"
    for level in (1, 2, 4):
        result = crsf("self-test", "--level", str(level), "--seconds", "2")
        assert result["result"] == "PASS", result
        if level == 2:
            assert result["byte_identical"] and result["dropped"] == 0
        elif level == 4:
            assert result["signal"] == "SIGKILL"

    for parameters in (
        ["validate"],
        ["status"],
        ["self-test", "--level", "1"],
        ["--build-info"],
        ["self-test", "--level", "2", "--seconds", "3"],
        ["self-test", "--level", "4", "--seconds", "2"],
    ):
        output = subprocess.check_output(
            [home / ".local/bin/ofn-gnss", *parameters],
            cwd=home,
            env=test_env,
            text=True,
            timeout=50,
        )
        report = json.loads(output)
        if parameters[0] == "self-test":
            assert report["result"] == "PASS", report
            if report["level"] == 2:
                assert report["byte_identical"] and report["stored"] > 0
            if report["level"] == 4:
                assert report["signal"] == "SIGKILL"
        elif parameters[0] == "status":
            assert report["state"] == "DISABLED" and not report["fresh"]
        elif parameters[0] == "--build-info":
            assert (
                report["verification"] == "MATCH"
                and report["feature_manifest"] == manifest["feature_manifest"]
                and report["running_package"]["build_id"] == manifest["build_id"]
            )

    cli = home / ".local/bin/ofn-edge"

    def local_command(args):
        result = subprocess.run(
            [cli, *args],
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("XDG_")},
                "HOME": str(home),
            },
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        assert result.returncode == 0, (args, result.stdout[-800:], result.stderr[-500:])
        return result.stdout

    for args in (
        ["--version"],
        ["--build-info"],
        ["update", "status"],
        ["update", "history"],
        ["service", "status"],
        ["bench", "--help"],
        *(["bench", "--level", str(i)] for i in range(4)),
        ["bench", "--level", "4", "--confirm-long"],
        ["bench", "status"],
        ["bench", "report"],
    ):
        local_command(args)
    evidence = list((home / "ofn-results/pi4-fixed").glob("*/dashboard.json"))
    assert len(evidence) == 5 and all(
        json.loads(file.read_text())["status"] == "NOT_RUN" for file in evidence
    )
    integrated_bench = {}
    if manifest["feature_manifest"].get("integrated_bench_evidence") == "INCLUDED":
        plan = json.loads(local_command(["bench", "plan"]))
        assert set(plan["recorders"]) == {"gnss", "crsf", "mavlink", "remoteid"}
        bundle = json.loads(local_command(["bench", "export"]))["archive"]
        verified = json.loads(local_command(["bench", "verify", "--source", bundle]))
        assert verified["status"] == "PASS" and verified["members"] == 7
        assert all(json.loads(file.read_text())["phase85"]["schema"] == 1 for file in evidence)
        integrated_bench = {"arch": ARCH, "manifest_sha256": target, "status": "PASS"}
    if os.environ.get("GITHUB_ACTIONS"):
        subprocess.run(
            [
                ".venv/bin/python",
                "-B",
                "-c",
                """import json,sys,uuid
from pathlib import Path
from ofn_center.acceptance import project
for file in sys.argv[1:]:
    data=json.loads(Path(file).read_text())
    result=project(data,"pi4-fixed",uuid.uuid4())
    assert result["status"]=="NOT_RUN" and result["kind"]=="endurance"
""",
                *evidence,
            ],
            check=True,
        )
    print(
        json.dumps(
            {
                "arch": ARCH,
                "scope": "CLOUD_LINUX",
                "remoteid": remoteid,
                "integrated_bench": integrated_bench,
                "mavlink": {
                    "arch": ARCH,
                    "manifest_sha256": target,
                    "distribution": "PASS",
                    "pty_raw": "PASS",
                    "sigkill": "PASS",
                    "parallel": "PASS",
                    "hardware": "NOT_RUN",
                },
                "crsf": {
                    "arch": ARCH,
                    "manifest_sha256": target,
                    "distribution": "PASS",
                    "pty_raw": "PASS",
                    "sigkill": "PASS",
                    "hardware": "NOT_RUN",
                },
                "gnss": {
                    "arch": ARCH,
                    "manifest_sha256": target,
                    "distribution": "PASS",
                    "no_data": "PASS",
                    "nmea_ubx": "PASS",
                    "pty_raw": "PASS",
                    "sigkill": "PASS",
                    "physical_serial": "NOT_RUN",
                    "power_loss": "NOT_RUN",
                },
                "permission_rejected": "0775",
                "bench_without_download": len(evidence),
                "hardware": "NOT_RUN",
                "user_manager": subprocess.run(
                    ["systemctl", "--user", "is-system-running"],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout.strip()
                or "UNKNOWN",
                "real_config": first,
                "receiptless_migration": migrated,
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        trial(Path(sys.argv[1]), Path(d))
