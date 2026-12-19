import fcntl
import importlib
import io
import json
import sqlite3
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    return importlib.import_module("edge_update"), importlib.import_module("edge_channel")


def test_publisher_signature_and_origin(api, tmp_path):
    _, c = api
    doc = {
        "version": "0.7.8",
        "schema": 1,
        "tag": "v0.7.8",
        "repository": c.REPO,
        "workflow": c.WORKFLOW,
        "channel": "stable",
        "commit": "a" * 40,
        "assets": {
            c.ARCH: {"bytes": 10, "file": f"ofn-edge-0.7.8-{c.ARCH}.zip", "sha256": "b" * 64}
        },
    }
    source = tmp_path / "release-index.json"
    source.write_text(json.dumps(doc))
    key = tmp_path / "publisher.pem"

    def ssl(*args):
        subprocess.run(["openssl", *args], check=True)

    ssl("genpkey", "-algorithm", "ED25519", "-out", tmp_path / "private")
    ssl("pkey", "-in", tmp_path / "private", "-pubout", "-out", key)

    def sign():
        ssl(
            "pkeyutl",
            "-sign",
            "-inkey",
            tmp_path / "private",
            "-rawin",
            "-in",
            source,
            "-out",
            source.with_suffix(".sig"),
        )

    with pytest.raises(ValueError):
        c.catalogue(source, "stable", key, c.digest_file(source))
    sign()
    assert c.catalogue(source, "stable", key, None)[2] == "VERIFIED"
    source.write_text(json.dumps(doc | {"repository": "other"}))
    with pytest.raises(ValueError, match="signature"):
        c.catalogue(source, "stable", key, None)
    sign()
    with pytest.raises(ValueError, match="identity"):
        c.catalogue(source, "stable", key, None)
    assert c.version("0.10.1") > c.version("0.9.9")


@pytest.mark.parametrize("name", ["../outside", "/abs", "bad\\path", "symlink"])
def test_reject_unsafe_member(api, tmp_path, name):
    _, c = api
    archive = tmp_path / "package"
    with zipfile.ZipFile(archive, "w") as z:
        info = zipfile.ZipInfo(name)
        if name == "symlink":
            info.external_attr = stat.S_IFLNK << 16
        z.writestr(info, "data")
    with pytest.raises(ValueError, match="unsafe"):
        c.extract(
            archive,
            tmp_path,
            {},
            {"bytes": archive.stat().st_size, "sha256": c.digest_file(archive)},
        )


def test_stream_faults_disk_budget_and_retries(api, tmp_path, monkeypatch):
    _, c = api
    monkeypatch.setattr(c.time, "sleep", lambda _: None)
    dest = tmp_path / "cache"
    dest.write_bytes(b"old")
    opener = Mock()

    class Broken(io.BytesIO):
        def read(self, n):
            if self.tell():
                raise ConnectionResetError
            return super().read(n)

    opener.open.side_effect = lambda *a, **k: Broken(b"x")
    with pytest.raises(ValueError, match="network"):
        c.download(c.BASE + "mock", dest, 10, opener=opener)
    assert opener.open.call_count == 3 and dest.read_bytes() == b"old"
    opener.open.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        c.download(c.BASE + "mock", dest, 10, opener=opener)
    assert list(tmp_path.iterdir()) == [dest]
    with pytest.raises(ValueError):
        c.download(c.BASE + "mock", dest, c.MAX + 1, opener=opener)
    monkeypatch.setattr(c.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="insufficient"):
        c.download(c.BASE + "mock", dest, 5, opener=opener)


def test_wal_snapshot_and_schema_guard(api, tmp_path):
    u, _ = api
    source = tmp_path / "edge.db"
    db = sqlite3.connect(source)
    db.executescript(
        "pragma journal_mode=WAL;create table events(id text primary key,payload text,confirmed int);insert into events values('x','kept',0);"
    )
    u.backup(source, tmp_path / "copy")
    assert sqlite3.connect(tmp_path / "copy").execute("select payload from events").fetchone() == (
        "kept",
    )
    db.execute("pragma user_version=99")
    with pytest.raises(ValueError, match="unsupported"):
        u.backup(source, tmp_path / "next")
    db.close()


def test_exclusion_and_interrupted_activation(api, tmp_path, monkeypatch, capsys):
    u, _ = api

    def invoke(op):
        monkeypatch.setattr(sys, "argv", ["edge_update", op, "--prefix", str(tmp_path)])
        result = u.main()
        return result, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    with (tmp_path / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert invoke("install")[1]["reason"] == "BlockingIOError"
    assert invoke("status")[1]["current"]["state"] == "NOT_INSTALLED"
    with sqlite3.connect(tmp_path / "maintenance/transactions.sqlite") as db:
        db.execute(
            "insert into history values (?)",
            (json.dumps({"state": "INSTALLING", "transaction": "x"}),),
        )
    assert invoke("status")[1]["interrupted"]
    assert invoke("install")[0] == 2
    assert invoke("history")[1][0]["state"] == "INSTALLING"
    (tmp_path / "PROTECTED").touch()
    assert u.protected(tmp_path) and not u.protected(tmp_path / "separate")


@pytest.mark.parametrize("fault", ["launch", "health", "rollback"])
def test_failed_activation_is_bounded(api, tmp_path, monkeypatch, fault):
    u, _ = api
    root = tmp_path
    (root / "maintenance").mkdir()
    old = root / "releases/old"
    old.mkdir(parents=True)
    new = old.parent / "new"
    new.mkdir()
    for r in old, new:
        (r / u.installer.MARKER).touch()
    u.installer.select(root, "current", old)
    cfg = root / "profile.toml"
    cfg.write_text("version=1")
    monkeypatch.setattr(
        u,
        "precheck",
        lambda p, c, d, unit: (
            d.mkdir(),
            (d / c.name.replace("profile", "config")).write_bytes(c.read_bytes()),
            "test",
        )[-1],
    )
    monkeypatch.setattr(u, "protected", lambda p: False)
    monkeypatch.setattr(u.installer, "describe", lambda *_: {"state": "VERIFIED"})

    def swap(*args):
        u.installer.select(root, "current", new)
        if fault == "launch":
            raise ValueError("simulated startup error")

    monkeypatch.setattr(u.installer, "install", swap)

    def health(r, c):
        if r == new or fault == "rollback":
            raise ValueError("simulated fault")

    monkeypatch.setattr(u, "health", health)
    stages = []

    def execute():
        return u.transaction(
            root,
            cfg,
            None,
            {"core_wheel": "wheel", "files": {"wheel": "hash"}},
            root,
            "core",
            lambda name, **kw: stages.append(name),
            "tx",
        )

    if fault == "rollback":
        with pytest.raises(ValueError, match="rollback validation failed"):
            execute()
    else:
        assert execute() == 2 and stages[-1] == "ROLLED_BACK"
    assert stages.count("ROLLING_BACK") == 1 and (root / "current").resolve() == old


@pytest.mark.parametrize("problem", ["approval", "downgrade", "python", "cache", "disk"])
def test_update_policy(api, tmp_path, monkeypatch, capsys, problem):
    u, _c = api
    monkeypatch.setattr(
        u.shutil,
        "disk_usage",
        lambda _: type("Disk", (), {"free": 0 if problem == "disk" else 2**30})(),
    )
    entry = {"version": "0.7.8", "build_id": "test", "commit": "a" * 40, "tag": "v0.7.8"}
    asset = {"file": "example.zip", "manifest_sha256": "b" * 64, "bytes": 3, "sha256": "c" * 64}
    monkeypatch.setattr(u, "catalogue", lambda *_: (entry, asset, "VERIFIED"))
    monkeypatch.setattr(u, "download", lambda *_: None)
    monkeypatch.setattr(u, "extract", lambda *_: {})
    monkeypatch.setattr(
        u.installer,
        "describe",
        lambda *_: {
            "state": "VERIFIED",
            "package": {"version": "0.7.9" if problem == "downgrade" else "0.7.7"},
        },
    )
    (tmp_path / "update.toml").write_text('[update]\nchannel="stable"\n')
    if problem == "python":
        monkeypatch.setattr(sys, "version_info", (3, 11, 0))
    if problem == "cache":
        monkeypatch.setattr(u, "MAX", 2)
    else:
        (tmp_path / "maintenance/cache").mkdir(parents=True)
        (tmp_path / "maintenance/cache" / asset["sha256"]).write_bytes(b"abc")
    monkeypatch.setattr(
        sys,
        "argv",
        ["edge_update", "download" if problem == "cache" else "install", "--prefix", str(tmp_path)],
    )
    assert u.main() == 2
    final = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    reason = {
        "approval": "approve exact",
        "downgrade": "downgrade denied",
        "python": "incompatible",
        "cache": "cache full",
        "disk": "insufficient extraction space",
    }
    assert reason[problem] in final["reason"]
