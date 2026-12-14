"""Release checks use mock wheel metadata. CI also runs real offline switches."""

import hashlib
import importlib
import json
import platform
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from ofn_center import acceptance


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    tool = importlib.import_module("edge_install")
    root = tmp_path / "bundle"
    root.mkdir()
    version = Path("VERSION").read_text().strip()
    (root / "VERSION").write_text(version)
    (root / "uv.lock").write_text("fixture")
    for name in ("edge", "protocol", "transport", "mavlink"):
        with ZipFile(root / f"ofn_{name}-{version}-py3-none-any.whl", "w") as wheel:
            wheel.writestr(
                f"ofn_{name}-{version}.dist-info/METADATA",
                f"Name: ofn-{name}\nVersion: {version}\n",
            )
    tool.manifest(root, "a" * 40, "gha-123.2")
    return root, tool


def test_release_identity(candidate, tmp_path, monkeypatch):
    root, tool = candidate
    doc = tool.verify(root)
    assert doc["ci_run_id"] == "123" and doc["ci_run_attempt"] == 2
    assert doc["stage"] == doc["release_version"][2:]
    assert tool.compare(tmp_path, root)["state"] == "NOT_INSTALLED"
    with pytest.raises(ValueError, match="Stage"):
        tool.manifest(root, "a" * 40, stage="2.3")
    current = tool.package_identity(root, doc)
    monkeypatch.setattr(tool, "describe", lambda *_: {"package": current, "state": "VERIFIED"})
    assert tool.compare(tmp_path, root)["state"] == "SAME_BUILD"
    for commit, build in [("b" * 40, "gha-123.2"), ("a" * 40, "gha-123.3")]:
        tool.manifest(root, commit, build)
        result = tool.compare(tmp_path, root)
        assert result["state"] == "DIFFERENT_BUILD" and result["direction"] == "UNKNOWN"
    monkeypatch.setattr(platform, "machine", lambda: "other")
    assert tool.compare(tmp_path, root)["state"] == "INCOMPATIBLE"
    (root / "uv.lock").write_text("changed")
    assert tool.compare(tmp_path, root)["state"] == "INTEGRITY_FAILURE"
    (root / "VERSION").write_text("0.9.1")
    with pytest.raises(ValueError, match="version mismatch"):
        tool.manifest(root, "a" * 40)


def test_legacy_receipt_without_bundle(tmp_path, candidate, monkeypatch):
    _, tool = candidate
    path = tmp_path / "releases" / "legacy"
    path.mkdir(parents=True)
    (tmp_path / "current").symlink_to(path)
    (path / tool.MARKER).write_text(hashlib.sha256(("a" * 64 + "core").encode()).hexdigest())
    assert tool.describe(tmp_path, "current")["state"] == "UNKNOWN"
    data = {
        "package": {"manifest_sha256": "a" * 64, "version": "0.1.0"},
        "features": "core",
        "installed": {"ofn-edge": "0.1.0"},
    }
    (path / tool.RECEIPT).write_text(json.dumps(data))
    monkeypatch.setattr(tool, "installed_versions", lambda _: data["installed"])
    assert tool.describe(tmp_path, "current")["state"] == "VERIFIED"
    monkeypatch.setattr(tool, "installed_versions", lambda _: {})
    assert tool.describe(tmp_path, "current")["state"] == "INTEGRITY_FAILURE"


def test_inventory_does_not_trust_claimed_match(tmp_path, candidate):
    root, tool = candidate
    pkg = tool.package_identity(root, tool.verify(root))
    exp = uuid4()
    role = "pi4-mobile"
    snapshot = {
        "kind": "inventory",
        "device": role,
        "hardware": "Mock",
        "architecture": pkg["architecture"],
        "configuration_sha256": "b" * 64,
        "verification": "MATCH",
        "running_package": pkg,
        "installed_package": pkg | {"build_id": "other", "manifest_sha256": "c" * 64},
    }
    item = acceptance.store(tmp_path, exp, role, json.dumps(snapshot).encode())["item"]
    assert item["verification"] == "RESTART_REQUIRED" and item["status"] == "FAIL"
    assert acceptance.manifest(tmp_path, exp)["status"] == "FAIL"
