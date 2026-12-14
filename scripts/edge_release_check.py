"""Exercise real offline venv switches without touching a user's deployment."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def trial(source: Path, work: Path):
    prefix = work / "prefix"
    bundle = work / "bundle"
    shutil.copytree(source, bundle)
    command = [
        sys.executable,
        "-B",
        str(source / "scripts/edge_install.py"),
        "--prefix",
        str(prefix),
    ]

    def call(*args):
        return subprocess.check_output([*command, *args], text=True, timeout=120)

    def state():
        return json.loads(call("compare", "--bundle", bundle))["state"]

    def install():
        call("install", "--bundle", bundle)

    def status():
        return json.loads(call("status", "--json"))

    assert state() == "NOT_INSTALLED"
    install()
    first = status()
    assert first["current"]["state"] == "VERIFIED"
    install()
    assert state() == "SAME_BUILD" and status() == first
    program = prefix / "current/bin/ofn-edge"
    assert json.loads(subprocess.check_output([program, "--build-info"]))["verification"] == "MATCH"
    # Keep the original Python process alive across the atomic switch.
    code = """from ofn_edge.provenance import PROCESS
import json
print('ready',flush=True)
input()
print(json.dumps(PROCESS.observe('test',None)))"""
    with subprocess.Popen(
        [prefix / "current/bin/python", "-I", "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            assert proc.stdout and proc.stdout.readline().strip() == "ready"
            call(
                "manifest",
                "--commit",
                first["current"]["package"]["git_commit"],
                "--build-id",
                "alternate",
                "--bundle",
                bundle,
            )
            assert state() == "DIFFERENT_BUILD"
            install()
            out, _ = proc.communicate("\n", timeout=20)
            assert json.loads(out)["verification"] == "RESTART_REQUIRED"
        finally:
            if proc.poll() is None:
                proc.kill()
    call("rollback")
    bundle.rename(work / "detached")
    last = status()
    assert (
        last["current"] == first["current"]
        and last["previous"]["package"]["build_id"] == "alternate"
    )
    print(
        json.dumps(
            {
                "repeat": "SAME_BUILD",
                "switch": "DIFFERENT_BUILD",
                "old_process": "RESTART_REQUIRED",
                "rollback": "PASS",
                "detached": "PASS",
            }
        )
    )


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        trial(Path(sys.argv[1]).resolve(), Path(root))
