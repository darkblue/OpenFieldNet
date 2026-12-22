"""0.8.0 isolated maintenance contracts. No host services or devices."""

import importlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def kit(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("STATE", "CONFIG", "DATA"):
        monkeypatch.delenv("XDG_" + key + "_HOME", raising=False)
    return importlib.import_module("edge_setup")


@pytest.mark.parametrize("node", ["pi4-mobile", "pi4-fixed", "pi3-observer", "custom"])
def test_paths(kit, tmp_path, node):
    paths = kit.layout.paths(kit.parser().parse_args(["--node", node]))
    assert paths == tuple(
        tmp_path / x
        for x in (
            ".local/share/openfieldnet-edge",
            ".config/openfieldnet/edge.toml",
            ".local/state/openfieldnet-edge",
            ".config/systemd/user/ofn-edge.service",
            ".local/bin/ofn-edge",
        )
    )
    other = kit.layout.defaults("lab-a")
    assert not set(other) & set(paths)
    with pytest.raises(ValueError):
        kit.layout.defaults("../escape")


def test_xdg_and_link(kit, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    p, c, _, u, link = kit.layout.defaults()
    assert p.parent == tmp_path / "data"
    (p / "maintenance").mkdir(parents=True)
    link.parent.mkdir(parents=True)
    link.write_text("foreign")
    with pytest.raises(ValueError):
        kit.layout.bind(p, c, u, link)
    assert link.read_text() == "foreign"
    link.unlink()
    c.parent.mkdir(parents=True)
    c.write_text('[storage]\ndirectory="local"')
    kit.layout.bind(p, c, u, link)
    for build in ["one", "two", "one"]:
        folder = p / "releases" / build / "bin"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ofn-edge").write_text(build)
        (p / "current").unlink(missing_ok=True)
        (p / "current").symlink_to(folder.parent)
        assert link.read_text() == build
        assert kit.layout.paths(kit.parser().parse_args(["status"]))[:2] == (p, c)


def test_mask(kit, monkeypatch):
    p, c, _, u, _ = kit.layout.defaults()
    (p / "maintenance").mkdir(parents=True)
    u.parent.mkdir(parents=True)
    u.symlink_to("/dev/null")
    monkeypatch.setattr(
        subprocess,
        "check_output",
        lambda *args, **kw: (
            "LoadState=masked\nActiveState=inactive\nFragmentPath=/dev/null"
            if u.is_symlink()
            else "LoadState=not-found"
        ),
    )
    monkeypatch.setattr(kit.installer, "describe", lambda *args: {"state": "VERIFIED"})
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: u.unlink() if cmd[2:] == ["unmask", u.name] else pytest.fail(),
    )
    assert kit.service_snapshot(u, p, c)["service"] == "MASKED"
    args = kit.parser().parse_args(["service", "unmask"])
    with pytest.raises(ValueError, match="approve"):
        kit.perform(args, False)
    assert u.is_symlink()
    args.approve = u.name
    assert kit.perform(args, False) == 0
    assert not u.is_symlink() and list(p.glob("maintenance/service-history/*/before.json"))


@pytest.mark.parametrize(
    ("extra", "result"),
    [
        ("DropInPaths=/other", "CONFLICT"),
        ("FragmentPath=/other", "CONFLICT"),
        ("ActiveState=failed", "FAILED"),
        ("ActiveState=inactive", "INACTIVE"),
        ("NeedDaemonReload=yes", "BINDING_MISMATCH"),
        ("", "RESTART_REQUIRED"),
    ],
)
def test_service_states(kit, monkeypatch, extra, result):
    p, c, _, u, _ = kit.layout.defaults()
    u.parent.mkdir(parents=True)
    exe = f"{p}/current/bin/ofn-edge --config {c}"
    u.write_text(f"ExecStartPre={exe} validate\nExecStart={exe} run\n")
    monkeypatch.setattr(
        subprocess,
        "check_output",
        lambda *args, **kw: (
            f"LoadState=loaded\nFragmentPath={u}\nMainPID=21\nActiveState=active\n{extra}"
        ),
    )
    monkeypatch.setattr(kit.update, "running", lambda p: [{"pid": 21, "package": "old"}])
    monkeypatch.setattr(kit.installer, "describe", lambda *args: {"package": "new"})
    snap = kit.service_snapshot(u, p, c)
    assert snap["service"] == result and snap["health"] == "UNKNOWN"


def test_long_lock(kit):
    field = importlib.import_module("edge_field")
    p, c, _, _, _ = kit.layout.defaults()
    (p / "maintenance").mkdir(parents=True)
    c.parent.mkdir(parents=True)
    c.write_text('[node]\nid="pi4-fixed"')
    with pytest.raises(ValueError, match="confirm-long"):
        kit.perform(kit.parser().parse_args(["bench", "--level", "4"]), False)
    marker = p / "maintenance/bench-active.json"
    marker.write_text('{"directory":"someone else"}')
    assert kit.update.protected(p)
    with (
        kit.layout.lock(p / ".install.lock"),
        pytest.raises(ValueError, match="active"),
        kit.layout.lock(p / ".install.lock"),
    ):
        pytest.fail()
    assert (
        field.reasons(
            {"mode": "NON_REFERENCE", "acceptance": {"environment": {"status": "NOT_RUN"}}}, None
        )["environment"]["reason_code"]
        == "CLOUD_OR_UNKNOWN"
    )


def test_recovery(kit, tmp_path):
    worker = importlib.import_module("edge_normalize")
    paths = kit.layout.defaults()
    p, c, state, _, _ = paths
    journal = tmp_path / ("a" * 32) / "journal.json"
    journal.parent.mkdir()
    record = {
        "plan": {"target": list(map(str, paths))},
        "originals": list(map(str, paths[:3])),
        "state": "REBUILD",
    }
    for path in (p, c, state):
        path.parent.mkdir(parents=True, exist_ok=True)
        old = worker.sibling(path, journal.parent.name, "original")
        if path == c:
            old.write_text("original")
            path.write_text("partial")
        else:
            old.mkdir()
            (old / "proof").touch()
            path.mkdir()
    worker.restore(journal, record, paths)
    assert c.read_text() == "original" and (p / "proof").exists() and (state / "proof").exists()
    assert worker.sibling(c, journal.parent.name, "interrupted").read_text() == "partial"
    with pytest.raises(ValueError):
        worker.restore(journal, json.loads(journal.read_text()), paths)


def test_plan_change(kit, tmp_path, monkeypatch):
    worker = importlib.import_module("edge_normalize")
    paths = kit.layout.defaults()
    args = SimpleNamespace(action="normalize", dry_run=False, preflight_only=False, approve=None)
    src = tmp_path / "source"
    src.mkdir()
    proposal = {"source": {"prefix": str(src)}, "external_fields": [], "fingerprint": "before"}
    args.approve = worker.digest(proposal)
    plans = iter([proposal, dict(proposal, fingerprint="after")])
    monkeypatch.setattr(worker, "plan", lambda *args: (next(plans), ""))
    with pytest.raises(ValueError, match="plan changed"):
        worker.dispatch(args, *paths, kit)
    assert not paths[0].exists()


def test_conversion(kit, tmp_path):
    worker = importlib.import_module("edge_normalize")
    c = tmp_path / "config"
    c.write_text(
        'version=1\n[node]\nid="pi4-fixed"\n[storage]\ndirectory="state"\n[runtime]\nsample_interval=7\n[diagnostics]\ntoken_file="token"'
    )
    text, review = worker.converted(c, tmp_path / "new", [])
    assert (
        review == ["diagnostics.token_file"]
        and str(tmp_path / "token") in text
        and "sample_interval = 7" in text
    )
    with pytest.raises(ValueError):
        worker.converted(c, tmp_path / "new", [tmp_path])


def test_non_reference_and_peripheral_reason(kit):
    field = importlib.import_module("edge_field")
    board = {
        "model": "Raspberry Pi 4 Model B Rev 1.2",
        "architecture": "aarch64",
        "pi_image": True,
        "os_release": {"ID": "debian"},
        "memory_bytes_visible": 4000000000,
    }
    assert not field.bench.reference_check(board, "4B")[0]
    results = field.reasons(
        {
            "level": 2,
            "mode": "NON_REFERENCE",
            "acceptance": {
                "environment": {"status": "NOT_RUN"},
                "peripheral": {"status": "NOT_APPLICABLE"},
            },
        },
        "4B",
    )
    assert results["environment"]["reason_code"] == "NON_REFERENCE"
    assert results["peripheral"]["reason_code"] == "NOT_CONFIGURED"


def test_approval_binds_key_and_database(kit, tmp_path, monkeypatch):
    worker = importlib.import_module("edge_normalize")
    src = tmp_path / "independent"
    src.mkdir()
    c = tmp_path / "source.toml"
    c.write_text('version=1\n[node]\nid="pi4-fixed"\n[storage]\ndirectory="data"')
    (src / "update.toml").write_text("[update]\nrequire_signature=true\n")
    (src / "publisher.pem").write_text("public-key-A")
    monkeypatch.setattr(
        kit,
        "legacy",
        lambda *args: {
            "current": {"state": "VERIFIED"},
            "protected": False,
            "schema": "NOT_INITIALIZED",
            "units": [],
            "database": str(tmp_path / "data/edge.db"),
        },
    )
    first = worker.details(kit, src, c)
    (src / "publisher.pem").write_text("public-key-B")
    assert worker.digest(first) != worker.digest(worker.details(kit, src, c))
    (src / "publisher.pem").unlink()
    (src / "publisher.pem").symlink_to(c)
    with pytest.raises(ValueError, match="unsafe"):
        worker.details(kit, src, c)


def test_bench_export_allowlist(kit, tmp_path):
    import zipfile

    field = importlib.import_module("edge_field")
    d = tmp_path / ("20260101T000000Z-" + "a" * 32)
    d.mkdir()
    (d / "unrelated-token").write_text("excluded")
    for name in field.FILES[:-1]:
        (d / name).write_text("sample")
    (d / "result.json").write_text(
        json.dumps({"digests": {k: kit.installer.digest_file(d / k) for k in field.FILES[:-1]}})
    )
    args = SimpleNamespace(verb="export", run_id=d.name)
    field.review(args, tmp_path, tmp_path / "marker", tmp_path)
    with zipfile.ZipFile(d / "evidence.zip") as z:
        assert set(z.namelist()) == set(field.FILES)
    with pytest.raises(FileExistsError):
        field.review(args, tmp_path, tmp_path / "marker", tmp_path)
    (d / "dashboard.json").write_text("changed")
    args.verb = "report"
    with pytest.raises(ValueError, match="altered"):
        field.review(args, tmp_path, tmp_path / "marker", tmp_path)


def test_old_layout_pinned_after_bind(kit, tmp_path):
    p, c, _, u, link = kit.layout.defaults("lab")
    binding = p / "maintenance/layout.json"
    binding.parent.mkdir(parents=True)
    c.parent.mkdir(parents=True)
    c.write_text('[storage]\ndirectory="observations"')
    previous = {"config": str(c), "unit": str(u), "cli": str(link), "gnss": {"state": "kept"}}
    kit.layout.atomic(binding, previous)
    args = kit.parser().parse_args(["status", "--instance", "lab"])
    assert kit.layout.paths(args)[2] == c.parent / "observations"
    assert json.loads(binding.read_text()) == previous
    kit.layout.bind(p, c, u, link)
    assert json.loads(binding.read_text())["gnss"] == previous["gnss"]
    args.state_dir = tmp_path / "not-authorized"
    with pytest.raises(ValueError, match="conflicting state"):
        kit.layout.paths(args)
    args.state_dir = None
    c.write_text('[storage]\ndirectory="other"')
    with pytest.raises(ValueError, match="migration"):
        kit.layout.paths(args)


def test_instance_companion_only_exact_template(kit, monkeypatch):
    from ofn_edge import acquisition

    p, c, _, u, link = kit.layout.defaults("field")
    (p / "maintenance").mkdir(parents=True)
    c.parent.mkdir(parents=True)
    c.write_text('[storage]\ndirectory="local"')
    kit.layout.bind(p, c, u, link)
    monkeypatch.setattr(acquisition.PROCESS, "root", p / "releases/test")
    assert acquisition.config_path().name == "gnss-field.toml"
    assert acquisition.default_state().name == "openfieldnet-gnss-field"
    template = p / "current/verified-bundle/deployments/systemd/ofn-gnss.service"
    template.parent.mkdir(parents=True)
    template.write_text(Path("deployments/systemd/ofn-gnss.service").read_text())
    unit = u.with_name("ofn-gnss-field.service")
    unit.parent.mkdir(parents=True)
    unit.write_text(template.read_text().replace("%h/.local/share/openfieldnet-edge", str(p)))
    assert not kit.units(p)
    unit.write_text(unit.read_text() + "# foreign")
    assert kit.units(p) == [unit]


@pytest.mark.parametrize(
    "path",
    [
        "scripts/install.sh",
        "scripts/gnss_pi_test.py",
        "packages/transport/probe",
        "configs/edge/gnss.toml",
        "deployments/systemd/ofn-gnss.service",
        "docs/deployment/gnss-recovery.zh-CN.md",
        "DEVELOPMENT_PHASE",
    ],
)
def test_dirty_guard_and_native_trigger(path, tmp_path):
    from fnmatch import fnmatch

    workflow = Path(".github/workflows/phase-06-edge.yml").read_text()
    assert any(
        fnmatch(path, line.strip()[3:-1])
        for line in workflow.splitlines()
        if line.strip().startswith("- '")
    )

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "--allow-empty",
        "-m",
        "base",
    )
    file = tmp_path / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("dirty")
    run = subprocess.run(
        ["sh", Path("scripts/edge_bundle.sh").absolute(), "out"],
        check=False,
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert run.returncode == 2 and "Commit candidate" in run.stderr


def test_integrated_evidence_detects_altered_member(kit, tmp_path):
    import zipfile

    field = importlib.import_module("edge_field")
    run = tmp_path / ("20260101T000000Z-" + "a" * 32)
    run.mkdir()
    sources = (*field.FILES[:-1], field.OPTIONAL)
    for name in sources:
        (run / name).write_text("original")
    (run / "result.json").write_text(
        json.dumps({"digests": {name: kit.installer.digest_file(run / name) for name in sources}})
    )
    field.review(
        SimpleNamespace(verb="export", run_id=run.name), tmp_path, tmp_path / "marker", tmp_path
    )
    package = run / "evidence.zip"
    assert field.verify_zip(package)["members"] == 7
    tampered = run / "tampered.zip"
    with zipfile.ZipFile(package) as old, zipfile.ZipFile(tampered, "w") as new:
        for name in old.namelist():
            new.writestr(name, b"changed" if name == field.OPTIONAL else old.read(name))
    with pytest.raises(ValueError, match="changed evidence"):
        field.verify_zip(tampered)


def test_recorder_growth_and_service_restart_have_separate_outcomes(kit):
    from copy import deepcopy

    field = importlib.import_module("edge_field")
    identity = {
        "node_id": "bench",
        "role": "fixed-station",
        "configuration_sha256": "config",
        "build": {"build_id": "native"},
        "transport": {},
        "boot": {},
        "boot_id": "boot",
        "architecture": "aarch64",
    }
    row = {
        "enabled": True,
        "status": "RECORDING",
        "service": {"MainPID": "18", "NRestarts": "0"},
        "running_build": {"build_id": "native"},
        "source": "LINUX_SERIAL",
        "config_sha256": "config",
        "session": "session",
        "recording": {"bytes_durable": 1, "valid_frames": 1},
        "index": {"integrity": "PASS"},
    }
    before = dict(identity, recorders={"gnss": row})
    after = deepcopy(before)
    after["recorders"]["gnss"]["recording"]["bytes_durable"] = 2
    assert (
        field.integration(before, after, 3, physical=True)["protocols"]["gnss"]["status"] == "PASS"
    )
    after["recorders"]["gnss"]["service"]["NRestarts"] = "1"
    assert (
        field.integration(before, after, 3, physical=True)["protocols"]["gnss"]["status"]
        == "BLOCKED"
    )
    after["boot_id"] = "reboot"
    assert (
        field.integration(before, after, 3, physical=True)["protocols"]["gnss"]["status"] == "FAIL"
    )
