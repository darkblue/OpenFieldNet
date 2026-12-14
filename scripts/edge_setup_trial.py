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
            ["bash", kit / "install.sh", *args],
            env={**os.environ, "HOME": str(home)},
            text=True,
            capture_output=True,
            timeout=210,
            check=False,
        )
        assert result.returncode == (0 if ok else 2), (result.stdout[-1500:], result.stderr[-500:])
        return json.loads(result.stdout.splitlines()[-1])

    state = home / ".local/state/ofn79-pi4-fixed"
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
    old = home / ".local/share/ofn79-pi4-fixed"
    cfg = home / ".config/openfieldnet/ofn79-pi4-fixed.toml"
    before = tool.digest_file(state / "edge.db")
    assert launch(*opts, ok=False)["state"] == "BLOCKED"
    # Create a real receipt-less virtual environment via the supported wheel-only path.
    wheel = next((root / ("pi-" + ARCH)).glob("ofn_edge-*.whl"))
    legacy = home / "legacy"
    subprocess.run(
        [
            sys.executable,
            "scripts/edge_install.py",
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
    assert (
        launch("inspect-legacy", "--prefix", legacy, "--config", cfg)["current"]["state"]
        == "LEGACY_IDENTIFIED"
    )
    new = home / "new"
    copied = home / "copy"
    migrated = launch(
        "migrate-legacy",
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
        and (old / "current").is_symlink()
        and not (legacy / "current" / tool.RECEIPT).exists()
    )
    print(
        json.dumps(
            {
                "arch": ARCH,
                "scope": "CLOUD_LINUX",
                "permission_rejected": "0775",
                "real_config": first,
                "receiptless_migration": migrated,
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        trial(Path(sys.argv[1]), Path(d))
