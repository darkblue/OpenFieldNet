"""Measure offline upgrades with two historical source trees, never a live prefix."""

import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import edge_install as tool
from edge_channel import ARCH, extract
from edge_publish import create


def trial(root, work):
    packed = work / "packed"
    create(root, packed, [(ARCH, platform.machine())])
    index = packed / "release-index.json"
    doc = json.loads(index.read_text())
    asset = doc["assets"][ARCH]
    unpack = work / "inspect"
    unpack.mkdir()
    t = time.monotonic()
    extract(packed / asset["file"], unpack, doc, asset)
    summary = {
        "arch": ARCH,
        "scope": "NATIVE_LINUX_OFFLINE",
        "build": doc["build_id"],
        "commit": doc["commit"],
        "bytes": asset["bytes"],
        "extract_s": time.monotonic() - t,
        "network_download_s": None,
        "service_downtime_s": None,
        "runs": [],
    }
    for rev in ("6b5d97a", "4662330", "64527b8", "69b32de"):
        with tempfile.TemporaryDirectory(dir=work) as case:
            source = Path(case) / rev
            source.mkdir()
            sha = subprocess.check_output(["git", "rev-parse", rev], text=True).strip()
            custom = source / "old"
            custom.mkdir()
            for file in subprocess.check_output(
                [
                    "git",
                    "ls-tree",
                    "-r",
                    "--name-only",
                    sha,
                    "packages/edge",
                    "packages/mavlink",
                    "packages/transport",
                    "packages/protocol",
                    "VERSION",
                    "uv.lock",
                    "scripts/edge_install.py",
                    "scripts/edge_environment.py",
                ],
                text=True,
            ).splitlines():
                target = source / file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(subprocess.check_output(["git", "show", sha + ":" + file]))
            subprocess.run(
                [
                    "uv",
                    "build",
                    "--no-sources",
                    "--wheel",
                    source / "packages/edge",
                    "--out-dir",
                    custom,
                ],
                check=True,
            )
            if rev != "6b5d97a":
                for package in ("mavlink", "transport", "protocol"):
                    subprocess.run(
                        [
                            "uv",
                            "build",
                            "--no-sources",
                            "--wheel",
                            source / "packages" / package,
                            "--out-dir",
                            custom,
                        ],
                        check=True,
                    )
                for filename in ("VERSION", "uv.lock"):
                    (custom / filename).write_bytes((source / filename).read_bytes())
            legacy = [sys.executable, "-B", source / "scripts/edge_install.py"]
            home = work / "pi4" if rev == "64527b8" else source / "home"
            if rev == "6b5d97a":
                # Keep the first-generation, wheel-only installation in the default slot.
                occupied = work / "pi4/.local/share/openfieldnet-edge"
                wheel = next(custom.glob("ofn_edge-*.whl"))
                subprocess.run(
                    [
                        *legacy,
                        "--prefix",
                        occupied,
                        "install",
                        "--wheel",
                        wheel,
                        "--sha256",
                        tool.digest_file(wheel),
                    ],
                    check=True,
                    capture_output=True,
                )
                original = work / "pi4/.config/openfieldnet/edge.toml"
                original.parent.mkdir(parents=True)
                original.write_bytes(Path("configs/edge/robot.toml").read_bytes())
                subprocess.run(
                    [
                        occupied / "current/bin/ofn-edge",
                        "--config",
                        original,
                        "run",
                        "--samples",
                        "2",
                    ],
                    check=True,
                    capture_output=True,
                )
            prefix = source / "installation"
            config = source / "node.toml"
            config.write_bytes(Path("configs/edge/robot.toml").read_bytes())
            if rev == "64527b8":
                prefix = home / ".local/share/ofn78-pi4-fixed"
                config = home / ".config/openfieldnet/ofn78-pi4-fixed.toml"
                config.write_text(
                    Path("configs/edge/robot.toml")
                    .read_text()
                    .replace("state/robot", str(home / ".local/state/ofn78-pi4-fixed"))
                    .replace("edge-robot-lab", "pi4-fixed")
                    .replace("robot-edge", "fixed-station")
                )
            subprocess.run(
                [
                    *legacy,
                    "manifest",
                    "--bundle",
                    custom,
                    "--commit",
                    sha,
                    "--stage",
                    "7.9" if rev == "69b32de" else "7.8" if rev == "64527b8" else "7.7",
                ],
                check=True,
            )
            subprocess.run(
                [*legacy, "--prefix", prefix, "--config", config, "install", "--bundle", custom],
                check=True,
                capture_output=True,
            )
            (prefix / "update.toml").write_text("[update]\nrequire_signature=false\n")
            previous = tool.describe(prefix, "current")["package"]
            program = prefix / "current/bin/ofn-edge"
            subprocess.run(
                [program, "--config", config, "run", "--samples", "2"],
                check=True,
                capture_output=True,
            )
            if rev in ("64527b8", "69b32de", "4662330"):
                home.mkdir(exist_ok=True)
                env = {
                    **{k: v for k, v in os.environ.items() if not k.startswith("XDG_")},
                    "HOME": str(home),
                }
                normalize = [
                    sys.executable,
                    "-I",
                    "-B",
                    "scripts/edge_setup.py",
                    "normalize",
                    "--source",
                    prefix,
                    "--source-config",
                    config,
                    "--candidate-index",
                    index,
                    "--unsigned-index",
                    tool.digest_file(index),
                ]

                def invoke(args, cmd=normalize, environment=env):
                    result = subprocess.run(
                        [*cmd, *args], env=environment, text=True, capture_output=True, check=False
                    )
                    assert result.returncode == 0, (result.stdout[-1100:], result.stderr[-500:])
                    return json.loads(result.stdout.splitlines()[-1])

                preview = invoke(["--dry-run"])
                if rev == "64527b8":
                    assert preview["plan"]["occupied"]["current"]["state"] == "LEGACY_IDENTIFIED"
                approval = preview["approve"]
                migrated = invoke(["--approve", approval])
                assert migrated["counts"]["events"] > 0
                if rev == "64527b8":
                    assert (
                        home
                        / ".local/share"
                        / (".openfieldnet-edge." + migrated["transaction"] + ".original")
                        / "releases"
                    ).is_dir()
                    assert "pi4-fixed" in (home / ".config/openfieldnet/edge.toml").read_text()
                    assert (home / ".config/openfieldnet/state/robot/edge.db").exists()
                assert (home / ".local/share/openfieldnet-edge/update.toml").read_bytes() == (
                    prefix / "update.toml"
                ).read_bytes()
                assert tool.describe(prefix, "current")["package"] == previous
            start = time.monotonic()
            out = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "scripts/edge_update.py",
                    "install",
                    "--prefix",
                    prefix,
                    "--index",
                    index,
                    "--unsigned-index",
                    tool.digest_file(index),
                    "--config",
                    config,
                    "--approve",
                    asset["manifest_sha256"],
                ],
                text=True,
            )
            duration = time.monotonic() - start
            records = list(map(json.loads, out.splitlines()))
            assert records[-1]["state"] == "COMPLETED"
            assert (
                json.loads(subprocess.check_output([program, "update", "status"]))["current"][
                    "package"
                ]["version"]
                == doc["version"]
            )
            assert list(prefix.glob("maintenance/*/edge.db"))
            started = time.monotonic()
            out = subprocess.check_output(
                [
                    program,
                    "update",
                    "rollback",
                    "--config",
                    config,
                    "--approve",
                    previous["manifest_sha256"],
                ],
                text=True,
            )
            assert json.loads(out.splitlines()[-1])["state"] == "ROLLED_BACK"
            assert tool.describe(prefix, "current")["package"] == previous
            summary["runs"].append(
                {
                    "from": previous["version"],
                    "total_update_s": duration,
                    "rollback_s": time.monotonic() - started,
                    "states": records,
                    "disk_bytes": sum(
                        x.stat().st_size
                        for x in prefix.rglob("*")
                        if x.is_file() and not x.is_symlink()
                    ),
                }
            )
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    summary.update(
        children_cpu_s=usage.ru_utime + usage.ru_stime, child_peak_rss_kib=usage.ru_maxrss
    )
    return summary


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        print(json.dumps(trial(Path(sys.argv[1]).resolve(), Path(work)), indent=2))
