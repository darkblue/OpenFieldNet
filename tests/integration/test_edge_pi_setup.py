"""Desktop Linux regression matrix for the owner-reported Pi installation failures."""

import importlib
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def kit(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("HOME", str(tmp_path))
    for kind in ("CONFIG", "DATA", "STATE"):
        monkeypatch.delenv(f"XDG_{kind}_HOME", raising=False)
    return importlib.import_module("edge_setup")


def config(root):
    path = root / "node.toml"
    path.write_text(
        'version=1\n[node]\nid="pi4-fixed"\nprofile="fixed-station"\n[storage]\ndirectory="state"\nmax_records=2000\nmin_free_bytes=16777216\n'
    )
    return path


@pytest.mark.parametrize("mask", [0o002, 0o022, 0])
def test_first_directory(tmp_path, mask):
    cmd = [
        sys.executable,
        ROOT / "scripts/edge_pi_config.py",
        "--preset",
        "standard",
        "--role",
        "fixed-station",
        "--id",
        "pi4-fixed",
        "--state",
        tmp_path / "state",
        "--output",
        tmp_path / "c.toml",
    ]
    subprocess.run(cmd, check=True, umask=mask)
    assert stat.S_IMODE((tmp_path / "state").stat().st_mode) == 0o700
    assert subprocess.run(cmd, check=False).returncode == 2


@pytest.mark.parametrize("mode", [0o775, 0o755, 0o500])
def test_permissions_block_real_target(kit, tmp_path, mode):
    c = config(tmp_path)
    path = tmp_path / "state"
    path.mkdir()
    path.chmod(mode)
    with pytest.raises(ValueError, match="0700"):
        kit.update.precheck(tmp_path, c, tmp_path / "snapshot", None)
    assert stat.S_IMODE(path.stat().st_mode) == mode and not (path / "edge.db").exists()
    assert (
        kit.installer.preflight(c, None, tmp_path, None)["checks"]["runtime_storage"]["status"]
        == "FAIL"
    )


def test_approved_repair(kit, tmp_path):
    state = tmp_path / ".local/state/ofn78-pi4-fixed"
    state.mkdir(parents=True)
    state.chmod(0o775)
    parent = state.parent.stat().st_mode
    cfg = tmp_path / "c"
    cfg.write_text(f'[storage]\ndirectory="{state}"')
    a = kit.parser().parse_args(["repair", "--config", str(cfg)])
    with pytest.raises(ValueError):
        kit.perform(a, False)
    a.approve = str(cfg)
    kit.perform(a, False)
    assert stat.S_IMODE(state.stat().st_mode) == 0o700 and state.parent.stat().st_mode == parent


def test_reject_owner(kit, tmp_path, monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: tmp_path.stat().st_uid + 1)
    with pytest.raises(ValueError, match="owner"):
        kit.private_directory(tmp_path, repair=True)


def test_no_symlink_or_release(kit, tmp_path):
    (tmp_path / "link").symlink_to(tmp_path)
    for path in (tmp_path / "link/new", tmp_path / "releases/data"):
        with pytest.raises(ValueError):
            kit.private_directory(path, create=True)
    assert not (tmp_path / "new").exists()


def test_uninitialized_and_invalid_store(tmp_path):
    cfg = config(tmp_path)
    path = tmp_path / "state"

    def check(msg):
        proc = subprocess.run(
            [sys.executable, "-m", "ofn_edge.cli", "--config", cfg, "check-store"],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode and msg in proc.stderr, proc.stderr

    check("missing")
    path.mkdir(mode=0o700)
    check("not initialized")
    db = path / "edge.db"
    db.write_bytes(b"not sqlite" * 32)
    check("integrity")
    db.chmod(0o400)
    check("permission")


def test_busy_and_shared_state(kit, tmp_path):
    cfg = config(tmp_path)
    kit.inspect_state(cfg, create=True)
    db = tmp_path / "state/edge.db"
    with db.open("wb"), pytest.raises(ValueError, match="busy"):
        kit.inspect_state(cfg)
    (db.parent / ".ofn-instance").write_text("other")
    with pytest.raises(ValueError, match="another"):
        kit.inspect_state(cfg, tmp_path / "prefix")


def test_legacy_metadata(kit, tmp_path):
    root = tmp_path / "releases/old"
    site = root / "lib/python3.12/site-packages/ofn_edge-0.1.0.dist-info"
    site.mkdir(parents=True)
    (site / "METADATA").write_text("Name: ofn-edge\nVersion: 0.1.0\n")
    (root / "bin").mkdir()
    for name in ("pyvenv.cfg", "bin/python", "bin/ofn-edge", kit.installer.MARKER):
        (root / name).touch()
    (tmp_path / "current").symlink_to(root)
    rec = kit.legacy(tmp_path, config(tmp_path))["current"]
    assert rec["state"] == "LEGACY_IDENTIFIED" and rec["version"] == "0.1.0"
    assert not (root / kit.installer.RECEIPT).exists()


def test_bad_schema(kit, tmp_path):
    with sqlite3.connect(tmp_path / "bad") as db:
        db.execute("CREATE TABLE events(fake)")
    with pytest.raises(ValueError, match="schema"):
        kit.update.backup(tmp_path / "bad", tmp_path / "new")
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("folder", ["Download", "Downloads", "任意 folder"])
def test_launcher_path(tmp_path, folder):
    path = tmp_path / folder
    path.mkdir()
    (path / "install.sh").write_bytes((ROOT / "scripts/install.sh").read_bytes())
    (path / "scripts").symlink_to(ROOT / "scripts")
    cmd = ["bash", path / "install.sh", "--help"]
    assert "OpenFieldNet" in subprocess.check_output(cmd, text=True, cwd="/")
    assert subprocess.run([*cmd, "--python", "/bin/false"], check=False).returncode == 2


def test_uv_only(tmp_path):
    for name in ("dirname", "bash"):
        (tmp_path / name).symlink_to("/bin/" + name)
    uv = tmp_path / "uv"
    uv.write_text(f"#!/bin/sh\necho '{sys.executable}'\n")
    uv.chmod(0o700)
    subprocess.run(
        ["/bin/bash", ROOT / "scripts/install.sh", "--help"],
        check=True,
        env={"PATH": str(tmp_path), "HOME": str(tmp_path)},
    )


def test_unit_and_protected(kit, tmp_path, monkeypatch):
    monkeypatch.setattr(
        kit.update.shutil, "disk_usage", lambda _: type("Disk", (), {"free": 2**30})()
    )
    unit = tmp_path / ".config/systemd/user/ofn.service"
    unit.parent.mkdir(parents=True)
    c = config(tmp_path)
    p = tmp_path / "test"
    p.mkdir()
    unit.write_text("ExecStart=/wrong")
    with pytest.raises(ValueError, match="binding"):
        kit.update.validate_unit(unit, p, c)
    exe = f"{p}/current/bin/ofn-edge --config {c}"
    unit.write_text(f"ExecStartPre={exe} validate\nExecStart={exe} run\n")
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: "active")
    with pytest.raises(ValueError, match="inactive"):
        kit.update.precheck(p, c, tmp_path / "save", unit)
    (p / "PROTECTED").touch()
    a = kit.parser().parse_args(
        ["service", "restart", "--prefix", str(p), "--config", str(c), "--approve", unit.name]
    )
    with pytest.raises(ValueError, match="protected"):
        kit.perform(a, False)


def test_real_wal_probe_is_disposable(kit, tmp_path):
    cfg = config(tmp_path)
    info = kit.inspect_state(cfg, create=True, probe=True)
    assert info["probe"] == "TEMP_WAL_PASS"
    assert not list((tmp_path / "state").iterdir())


def test_smoke_refuses_existing_evidence(kit, tmp_path):
    cfg = config(tmp_path)
    kit.inspect_state(cfg, create=True)
    evidence = tmp_path / "state/edge.db"
    evidence.write_bytes(b"evidence")
    with pytest.raises(ValueError, match="empty state"):
        kit.smoke(tmp_path, cfg)
    assert evidence.read_bytes() == b"evidence"


def test_failed_service_smoke_is_not_healthy(kit, tmp_path, monkeypatch):
    cfg = config(tmp_path)
    kit.inspect_state(cfg, create=True)
    monkeypatch.setattr(kit.update, "protected", lambda p: False)
    with pytest.raises(OSError):
        kit.smoke(tmp_path, cfg)
    result = kit.legacy(tmp_path, cfg)
    assert result["current"]["state"] == "NOT_INSTALLED" and result["schema"] == "NOT_INITIALIZED"


def test_diagnostics_port_conflict(kit, tmp_path):
    import socket

    cfg = config(tmp_path)
    key = tmp_path / "token"
    key.write_text("x" * 32)
    key.chmod(0o600)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        cfg.write_text(
            cfg.read_text() + f'[diagnostics]\nport={other.getsockname()[1]}\ntoken_file="token"\n'
        )
        with pytest.raises(OSError):
            kit.inspect_state(cfg, create=True)


def test_guard_old_workload_during_repair(kit, tmp_path):
    cfg = config(tmp_path)
    (tmp_path / "PROTECTED").touch()
    args = kit.parser().parse_args(
        ["repair", "--prefix", str(tmp_path), "--config", str(cfg), "--approve", str(cfg)]
    )
    with pytest.raises(ValueError):
        kit.perform(args, False)


def test_reject_broken_db_symlink(kit, tmp_path):
    c = config(tmp_path)
    kit.inspect_state(c, create=True)
    (tmp_path / "state/edge.db").symlink_to(tmp_path / "unrelated")
    with pytest.raises(ValueError, match="permission/type"):
        kit.inspect_state(c)
    assert not (tmp_path / "unrelated").exists()
