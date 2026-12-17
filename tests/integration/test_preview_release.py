"""No GitHub writes. Use native bundle builders, a fake artifact API and a draft server."""

import importlib
import json
import platform
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def p(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    return importlib.import_module("preview_release")


@pytest.mark.parametrize(
    "tag",
    [
        "v0.8.0",
        "v0.8.0-rc.1",
        "v0.8.1-preview.1",
        "v0.8.0-preview.01",
        "v0.8.0-preview.0",
        "v0.8.0-preview.1\n",
        "v0.8.0-preview.1/..",
        "v0.8.0-preview.$(id)",
    ],
)
def test_tags(p, tag):
    p.validate_tag("v0.8.0-preview.2", "0.8.0")
    with pytest.raises(ValueError):
        p.validate_tag(tag, "0.8.0")


def native(p):
    return {
        "id": 91,
        "run_attempt": 2,
        "head_sha": "a" * 64,
        "head_branch": "main",
        "event": "push",
        "repository": {"full_name": p.REPO},
        "head_repository": {"full_name": p.REPO},
        "path": p.WORKFLOW,
        "name": p.WORKFLOW_NAME,
        "status": "completed",
        "conclusion": "success",
        "updated_at": "2026-12-17T08:00:00Z",
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"head_repository": {"full_name": "other/repo"}},
        {"head_sha": "b" * 64},
        {"event": "pull_request"},
        {"status": "in_progress"},
        {"conclusion": "failure"},
        {"head_branch": "demo"},
        {"run_attempt": 0},
        {"id": 92},
        {"path": "other.yml"},
        {"name": "Other"},
    ],
)
def test_trust(p, bad):
    run = native(p)
    p.check_run(run, run["head_sha"], "91")
    with pytest.raises(ValueError):
        p.check_run(run | bad, run["head_sha"], "91")


@pytest.mark.parametrize("name", ["../file", "/tmp/file", "a/../../file", "a\\b", "file:stream"])
def test_zip(p, name, tmp_path):
    archive = tmp_path / "src.zip"
    with ZipFile(archive, "w") as z:
        z.writestr(name, b"No")
    with pytest.raises(ValueError):
        p.unpack(archive, tmp_path / "out")


def pack(folder):
    path = folder.with_suffix(".zip")
    with ZipFile(path, "x") as z:
        for f in folder.rglob("*"):
            if f.is_file():
                z.write(f, str(f.relative_to(folder)))
    return path


def test_collect_native(p, tmp_path, monkeypatch):
    import edge_channel
    import edge_install
    import edge_publish

    run = native(p)
    sha = p.git("rev-parse", "HEAD")
    run["head_sha"] = sha
    v = Path("VERSION").read_text().strip()
    tag = "v" + v + "-preview.2"
    for arch, cpu in p.ARCHES.items():
        folder = tmp_path / ("pi-" + arch)
        folder.mkdir()
        for n in ("configs", "scripts", "docs", "deployments"):
            (folder / n).mkdir()
            (folder / n / "file").write_text("fixture")
        for f in ("VERSION", "uv.lock"):
            shutil.copyfile(f, folder / f)
        (folder / "install.sh").write_text("exit 99")
        for name in ("edge", "protocol", "transport", "mavlink"):
            with ZipFile(folder / f"ofn_{name}-{v}-py3-none-any.whl", "w") as wheel:
                wheel.writestr(
                    f"ofn_{name}-{v}.dist-info/METADATA", f"Name: ofn-{name}\nVersion: {v}\n"
                )
        monkeypatch.setattr(platform, "machine", lambda cpu=cpu: cpu)
        edge_install.manifest(folder, sha, "gha-91.2")
        (tmp_path / f"{arch}-trial.json").write_text(
            json.dumps(
                {
                    "build": "gha-91.2",
                    "arch": arch,
                    "commit": sha,
                    "runs": [{"states": [{"state": "COMPLETED"}]}],
                }
            )
        )
    candidate = tmp_path / "assembled"
    edge_publish.create(tmp_path, candidate)
    files = [pack(candidate)]
    names = ["release-candidate-"]
    for arch in p.ARCHES:
        folder = tmp_path / arch
        edge_publish.deployment(tmp_path, candidate, folder, arch)
        names.append(f"ofn-install-{v}-{arch}-")
        files.append(pack(folder))
    artifacts = [
        {
            "name": names[i] + sha + "-91.2",
            "id": i,
            "workflow_run": {"id": 91, "head_sha": sha},
            "size_in_bytes": f.stat().st_size,
            "digest": "sha256:" + p.digest_file(f),
            "expired": False,
        }
        for i, f in enumerate(files)
    ]

    def fake(route, dest=None):
        if dest is None:
            return {"artifacts": artifacts}
        shutil.copyfile(files[int(route.split("/")[-2])], dest)

    monkeypatch.setattr(p, "api", fake)

    def collect(i, run):
        work = tmp_path / f"work{i}"
        out = work / "release"
        out.mkdir(parents=True)
        doc = p.collect(work, out, run, tag, v, p.digest_file(Path("uv.lock")))
        notes = p.describe(out, doc, run, tag, "changes", "Phase test")
        assert "UNSIGNED" in notes and "NOT_RUN" in notes and "安装" in notes
        assert not (out / "stable-index.json").exists()
        assert json.loads((out / "release-manifest.json").read_text())["channel"] == "preview"
        assert (out / "SHA256SUMS").read_text() == p.sums(out)
        for f in out.glob("*.zip"):
            assert "install.sh" in ZipFile(f).namelist()
        with pytest.raises(ValueError):
            edge_channel.catalogue(out / "release-index.json", "stable", None, None)

    collect(0, run)
    with pytest.raises(ValueError):
        collect(1, run | {"run_attempt": 3})
    artifacts[1]["expired"] = True
    with pytest.raises(ValueError):
        collect(2, run)
    artifacts[1].update(expired=False, digest="sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="SHA256"):
        collect(3, run)
    artifacts.pop(1)
    with pytest.raises(ValueError, match="missing"):
        collect(4, run)


def test_resume(p, tmp_path, monkeypatch):
    state = {}
    tag = "v0.8.0-preview.2"
    sha = "a" * 64
    for name in ("release-manifest.json", "a", "b"):
        (tmp_path / name).write_text("OK")
    monkeypatch.setattr(p, "lookup", lambda _: state or None)
    monkeypatch.setattr(p, "ref", lambda *_: True)

    def fake(route, data=None, method="GET"):
        if method == "POST":
            assert not state
            state.update(data, id=1, assets=[], html_url="mock")
        if method == "PATCH":
            assert len(state["assets"]) == 3
            state.update(data)
        return state

    monkeypatch.setattr(p, "api", fake)

    def send(_, path):
        assert state["draft"]
        state["assets"].append(
            {
                "name": path.name,
                "size": 2,
                "state": "uploaded",
                "digest": "sha256:" + p.digest_file(path),
            }
        )
        if len(state["assets"]) == 1:
            raise OSError("connection closed")

    monkeypatch.setattr(p, "upload", send)

    def execute(mode):
        p.promote(tmp_path, tag, sha, "notes", mode)

    execute("dry-run")
    assert not state
    with pytest.raises(OSError):
        execute("publish")
    assert state["draft"]
    with pytest.raises(ValueError):
        p.promote(tmp_path, tag, sha, "different notes", "draft")
    execute("draft")
    assert state["draft"] and len(state["assets"]) == 3
    execute("publish")
    assert state["prerelease"] and state["make_latest"] == "false"
    with pytest.raises(ValueError, match="immutable"):
        execute("publish")


def test_workflow_boundaries():
    workflow = Path(".github/workflows/preview-release.yml").read_text()
    assert workflow.count("contents: write") == 1 and "cancel-in-progress: false" in workflow
    assert "if: github.event_name != 'pull_request'" in workflow
    assert "default: false" in workflow
    assert not any("${{ inputs." in line and "run:" in line for line in workflow.splitlines())
    stable = Path(".github/workflows/edge-release.yml").read_text()
    assert "environment: edge-stable" in stable and "openssl pkeyutl -verify" in stable


def test_moved_tag(p, monkeypatch):
    monkeypatch.setattr(
        p,
        "api",
        lambda path: (
            [{"ref": "refs/tags/v0.8.0-preview.1"}]
            if path.startswith("git/")
            else {"sha": "b" * 64}
        ),
    )
    with pytest.raises(ValueError, match="points elsewhere"):
        p.ref("v0.8.0-preview.1", "a" * 64)


def test_select_exact_latest_and_reject_mixed_attempt(p, monkeypatch):
    base = native(p)
    sha = base["head_sha"]

    def read(route):
        if "workflows/" in route:
            return {
                "workflow_runs": [base | {"id": 89}, base, base | {"id": 92, "head_sha": "b" * 64}]
            }
        assert route == "actions/runs/91"
        return base

    monkeypatch.setattr(p, "api", read)
    assert p.select(sha, "") == base
    with pytest.raises(ValueError):
        p.select(sha, "1;echo x")
    monkeypatch.setattr(p, "api", lambda _: {"workflow_runs": []})
    with pytest.raises(ValueError, match="No successful"):
        p.select(sha, "")


def test_remote_missing_or_changed(p, tmp_path):
    (tmp_path / "zip").write_bytes(b"123")
    with pytest.raises(ValueError, match="missing"):
        p.check_assets(tmp_path, {"assets": []}, True)
    with pytest.raises(ValueError, match="inconsistent"):
        p.check_assets(
            tmp_path,
            {
                "assets": [
                    {"name": "zip", "size": 3, "state": "uploaded", "digest": "sha256:" + "0" * 64}
                ]
            },
            False,
        )


def test_budget_and_symlink(p, tmp_path, monkeypatch):
    import zipfile

    f = tmp_path / "a.zip"
    with ZipFile(f, "x") as z:
        item = zipfile.ZipInfo("symlink")
        item.external_attr = 0o120777 << 16
        z.writestr(item, "target")
    with pytest.raises(ValueError, match="unsafe"):
        p.unpack(f, tmp_path / "unsafe")
    monkeypatch.setattr(p, "BUDGET", 1)
    with pytest.raises(ValueError, match="budget"):
        p.unpack(f, tmp_path / "budget")


@pytest.mark.parametrize(
    "bad", ["arch", "manifest_sha256", "sigkill", "pty_raw", "upgrade_rollback"]
)
def test_gnss_native_gate(p, bad):
    publish = importlib.import_module("edge_publish")
    evidence = dict.fromkeys(
        ("distribution", "no_data", "nmea_ubx", "pty_raw", "sigkill", "upgrade_rollback"), "PASS"
    )
    evidence.update(arch="arm64", manifest_sha256="digest")
    doc = {
        "development_phase": "8.0.1",
        "feature_manifest": {"gnss_raw": "INCLUDED"},
        "build_id": "gha-1.2",
        "git_commit": "sha",
    }
    trial = {"build": "gha-1.2", "commit": "sha", "gnss": evidence}
    publish.check_gnss(doc, trial, "arm64", "digest")
    evidence[bad] = "UNKNOWN"
    with pytest.raises(ValueError, match="native trial"):
        publish.check_gnss(doc, trial, "arm64", "digest")


def test_duplicate_or_concurrently_changed_draft(p, tmp_path, monkeypatch):
    tag = "v0.8.0-preview.2"
    row = {
        "tag_name": tag,
        "draft": True,
        "name": f"OpenFieldNet {tag} – Developer Preview",
        "body": "original",
        "prerelease": True,
        "target_commitish": "abc",
        "assets": [],
        "id": 11,
    }
    monkeypatch.setattr(p, "api", lambda *_: [row, row])
    with pytest.raises(ValueError, match="duplicate"):
        p.lookup(tag)
    monkeypatch.setattr(p, "ref", lambda *_: True)
    monkeypatch.setattr(p, "lookup", lambda _: row)
    (tmp_path / "one").write_text("data")
    monkeypatch.setattr(p, "api", lambda *_: row | {"body": "changed"})
    monkeypatch.setattr(p, "upload", lambda *_: pytest.fail("unexpected upload"))
    with pytest.raises(ValueError, match="draft mismatch"):
        p.promote(tmp_path, tag, "abc", "original", "draft")
    with pytest.raises(ValueError, match="draft mismatch"):
        p.promote(tmp_path, tag, "moved", "original", "draft")
