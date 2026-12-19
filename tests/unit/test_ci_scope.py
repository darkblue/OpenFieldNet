import importlib
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def ci_scope(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    return importlib.import_module("ci_scope")


@pytest.mark.parametrize(
    "path",
    [
        "packages/protocol/src/example.py",
        "packages/transport/src/example.py",
        "uv.lock",
        "shared/new_dependency.toml",
        ".github/workflows/ci.yml",
        "apps/dashboard/package-lock.json",
    ],
)
def test_shared_and_unknown_inputs_expand_specialist_coverage(path, ci_scope):
    assert ci_scope.select([path]) == ci_scope.ALL


def test_documentation_dashboard_and_edge_changes_have_distinct_scopes(ci_scope):
    assert not ci_scope.select(["README.md", "docs/architecture/test-tiers.md"])
    assert ci_scope.select(["apps/dashboard/src/FieldMap.tsx"]) == {"browser"}
    assert ci_scope.select(["packages/edge/src/ofn_edge/gnss_store.py"]) == {"native"}
    assert ci_scope.select(["docs/deployment/edge-install.zh-CN.md"]) == {"native"}


def test_persistent_schema_changes_cover_db_and_broker_trials(ci_scope):
    assert {"arm64", "postgres", "scale", "sustained", "ardu"} <= ci_scope.select(
        ["deployments/migrations/versions/0013_schema.py"]
    )
    assert {"browser", "px4", "ardu", "media"} <= ci_scope.select(
        ["apps/center_api/src/ofn_center/api.py"]
    )
    assert {"browser", "px4", "ardu"} <= ci_scope.select(
        ["apps/simulator/src/ofn_simulator/station.py"]
    )


def test_git_changes_include_both_sides_of_renames(monkeypatch, ci_scope):
    def output(command, **_):
        assert "--no-renames" in command
        assert "a...b" in command
        return b"packages/edge/old.py\0docs/new.md\0"

    monkeypatch.setattr(subprocess, "check_output", output)
    assert ci_scope.select(ci_scope.changed("a", "b")) == {"native"}


def test_missing_comparison_selects_full_and_writes_stable_outputs(tmp_path, monkeypatch, ci_scope):
    output = tmp_path / "scope"
    monkeypatch.setenv("BASE_SHA", "a")
    monkeypatch.setenv("HEAD_SHA", "b")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def missing(_, **__):
        raise subprocess.CalledProcessError(128, "git diff")

    monkeypatch.setattr(subprocess, "check_output", missing)
    ci_scope.main()
    assert set(output.read_text().splitlines()) == {suite + "=true" for suite in ci_scope.ALL}
