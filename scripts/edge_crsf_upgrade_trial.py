"""Exercise real 0.8.0 to 0.8.1 offline installs and preserve both journals."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from edge_install import digest_file, verify


def trial(previous, candidate, root):
    work = root / "operator"
    work.mkdir()
    cfg = work / "edge.toml"
    cfg.write_text(Path("configs/edge/robot.toml").read_text())
    prefix = work / "installed"
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}

    def run(*args):
        return subprocess.check_output(args, cwd=work, env=env, text=True, timeout=120)

    def install(bundle):
        run(
            sys.executable,
            "-B",
            candidate / "scripts/edge_install.py",
            "--prefix",
            prefix,
            "--config",
            cfg,
            "install",
            "--bundle",
            bundle,
        )

    def recorder(protocol):
        return prefix / "current/bin" / ("ofn-" + protocol)

    def create_history(protocol, package_version):
        assert run(recorder(protocol), "--version").strip() == package_version
        program = (
            "from ofn_edge.crsf_test import pty_trial as trial"
            if protocol == "crsf"
            else "from ofn_edge.gnss_test import trial"
        )
        run(
            prefix / "current/bin/python",
            "-I",
            "-c",
            program
            + "; import sys; result=trial(1,preserve=sys.argv[1]); assert result['byte_identical'],result",
            work / protocol,
        )
        shutil.copyfile(candidate / f"configs/edge/{protocol}.toml", work / f"{protocol}.toml")

    def identity():
        return {
            str(path.relative_to(work)): digest_file(path)
            for protocol in ("gnss", "crsf")
            for path in (work / protocol).rglob("*")
            if path.is_file()
        } | {
            f"{protocol}.toml": digest_file(work / f"{protocol}.toml")
            for protocol in ("gnss", "crsf")
        }

    install(previous)
    create_history("gnss", "0.8.0")
    install(candidate)
    create_history("crsf", "0.8.1")
    assert run(recorder("gnss"), "--version").strip() == "0.8.1"
    before = identity()
    run(
        sys.executable,
        "-B",
        candidate / "scripts/edge_install.py",
        "--prefix",
        prefix,
        "--config",
        cfg,
        "rollback",
    )
    assert run(recorder("gnss"), "--version").strip() == "0.8.0"
    assert not recorder("crsf").is_file()
    assert identity() == before
    install(candidate)
    assert run(recorder("crsf"), "--version").strip() == "0.8.1" and identity() == before
    # The candidate is reused for distribution. Do not leave bytecode or other test files in it.
    verify(previous)
    verify(candidate)
    print(
        json.dumps(
            {
                "status": "PASS",
                "previous": "0.8.0",
                "candidate": "0.8.1",
                "preserved_files": len(before),
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        trial(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(directory))
