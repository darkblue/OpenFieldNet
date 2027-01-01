"""Exercise offline installs and preserve each protocol journal across rollback."""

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
        program = {
            "crsf": "from ofn_edge.crsf_test import pty_trial as trial",
            "gnss": "from ofn_edge.gnss_test import trial",
            "mavlink": "from ofn_mavlink.journal_test import pty_trial as trial",
        }[protocol]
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
            for protocol in protocols
            for path in (work / protocol).rglob("*")
            if path.is_file()
        } | {f"{protocol}.toml": digest_file(work / f"{protocol}.toml") for protocol in protocols}

    def create_remoteid_history(source):
        config = work / "remoteid.toml"
        config.write_text(
            (source / "configs/edge/remoteid.toml")
            .read_text()
            .replace("~/.local/state/openfieldnet-remoteid", str(work / "remoteid"))
            .replace("min_free_mib = 1024", "min_free_mib = 1")
        )
        capture = work / "location.jsonl"
        capture.write_text(
            run(
                prefix / "current/bin/python",
                "-I",
                "-c",
                "from ofn_edge.remoteid_cli import sample_location; import json; print(json.dumps(dict(payload=sample_location(1).hex(),received_utc=None)))",
            )
        )
        report = json.loads(
            run(
                recorder("remoteid"),
                "import",
                "--config",
                config,
                "--input",
                capture,
                "--approve",
                "authorized-history",
            )
        )
        assert report["state"] == "SEALED" and report["indexed"] == 1

    install(previous)
    old_version = (previous / "VERSION").read_text().strip()
    new_version = (candidate / "VERSION").read_text().strip()
    protocols = (
        ("gnss", "crsf", "mavlink")
        if new_version in ("0.8.2", "0.8.3", "0.8.4", "0.8.5", "0.8.6")
        else ("gnss", "crsf")
    )
    old_protocols = tuple(protocol for protocol in protocols if recorder(protocol).is_file())
    for protocol in old_protocols:
        create_history(protocol, old_version)
    if recorder("remoteid").is_file():
        create_remoteid_history(previous)
        old_protocols += ("remoteid",)
    previous_identity = identity()
    if "remoteid" in old_protocols:
        previous_identity.update(
            {
                str(path.relative_to(work)): digest_file(path)
                for path in (work / "remoteid").rglob("*")
                if path.is_file()
            }
        )
        previous_identity["remoteid.toml"] = digest_file(work / "remoteid.toml")
    install(candidate)
    assert all(digest_file(work / name) == digest for name, digest in previous_identity.items())
    for protocol in protocols:
        if protocol not in old_protocols:
            create_history(protocol, new_version)
    if new_version in ("0.8.3", "0.8.4", "0.8.5", "0.8.6"):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=work) as empty:
            assert not list(Path(empty).iterdir())
            for protocol in protocols:
                config = work / f"{protocol}.toml"
                config.write_text(
                    config.read_text().replace(
                        f"~/.local/state/openfieldnet-{protocol}",
                        str(work / protocol),
                    )
                )
                history = json.loads(run(recorder(protocol), "catalogue", "--config", config))
                assert history["entries"] and history["entries"][0]["state"] == "SEALED"
                recovery = json.loads(run(recorder(protocol), "cleanup", "--config", config))
                assert recovery["policy"]["auto_delete"] is False
                bundle = Path(empty) / (protocol + ".zip")
                run(
                    recorder(protocol),
                    "archive",
                    "--config",
                    config,
                    "--session",
                    history["entries"][0]["session_id"],
                    "--output",
                    bundle,
                )
                assert bundle.is_file()
    if new_version in ("0.8.4", "0.8.5", "0.8.6"):
        if "remoteid" not in old_protocols:
            create_remoteid_history(candidate)
        protocols += ("remoteid",)
    assert run(recorder("gnss"), "--version").strip() == new_version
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
    assert run(recorder("gnss"), "--version").strip() == old_version
    for protocol in protocols:
        assert recorder(protocol).is_file() == (protocol in old_protocols)
    assert identity() == before
    install(candidate)
    assert run(recorder(protocols[-1]), "--version").strip() == new_version and identity() == before
    # The candidate is reused for distribution. Do not leave bytecode or other test files in it.
    verify(previous)
    verify(candidate)
    print(
        json.dumps(
            {
                "status": "PASS",
                "previous": old_version,
                "candidate": new_version,
                "preserved_files": len(before),
            }
        )
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        trial(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(directory))
