import importlib
import json
from copy import deepcopy
from pathlib import Path

import pytest


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    return importlib.import_module("edge_pi_bench")


def scenario(evidence, level=4, mode="PHYSICAL_REFERENCE", reference="3B", apply=None):
    interval = 60
    duration = 300 if level == 3 else evidence.HOURS[reference] * 3600
    preflight = {
        "checks": {
            key: {"status": "PASS"}
            for key in (
                "reference",
                "architecture",
                "configuration",
                "bundle",
                "installed_provenance",
            )
        },
        "configuration_sha256": "a" * 64,
        "configuration_features": {"mqtt_archive": False},
        "configuration_version": 1,
        "package": {"build_id": "candidate", "git_commit": "b" * 64},
    }
    header = {
        "mode": mode,
        "level": level,
        "reference": reference,
        "preflight": preflight,
        "sample_interval_s": interval,
        "hardware": {},
        "environment_checks": ["reference", "architecture"],
        "required_services": {"agent": "runtime", "station": "station"},
        "required_databases": ["runtime", "station"],
        "requested_peripherals": [],
        "peripherals": {},
        "required_duration_s": duration,
        "started_at": "2026-12-11T00:00:00+00:00",
    }
    ended = {
        "configuration_sha256": preflight["configuration_sha256"],
        "configuration_status": "PASS",
        "package_status": "PASS",
        "package": deepcopy(preflight["package"]),
        "peripherals": {},
        "at": "2026-12-12T00:00:00+00:00",
    }
    samples = []
    for index, at in enumerate(range(0, duration + 1, interval)):
        services = {
            name: {
                "state": "AVAILABLE",
                "pid": pid,
                "start_ticks": 100,
                "rss_bytes": 24_000_000,
                "cpu_pct_of_one_core": 1.25,
                "release_matches": True,
                "config_matches": True,
                "role": kind,
            }
            for name, kind, pid in [("agent", "runtime", 10), ("station", "station", 11)]
        }
        samples.append(
            {
                "sequence": index,
                "elapsed_s": at,
                "at": "2026-12-11T00:00:00+00:00",
                "services": services,
                "service_cgroups_bytes": 70_000_000,
                "temperature_c": {"cpu": 45},
                "configuration_sha256": preflight["configuration_sha256"],
                "databases": {
                    label: {
                        "status": "PASS",
                        "integrity": "PASS",
                        "instance": [8, i],
                        "last_record": index + 1,
                        "bytes": 4096,
                        "wal_bytes": index,
                    }
                    for i, label in enumerate(("runtime", "station"))
                },
            }
        )
    if apply:
        apply(header, samples, ended)
    evaluator = evidence.SamplingEvidence(header)
    for sample in samples:
        evaluator.add(sample)
    return evaluator.summary(ended)


def test_every_database_is_required_for_long_run(bench):
    evidence = importlib.import_module("edge_bench_evidence")
    assert scenario(evidence)["reference_test_complete"]

    def damage(_, samples, __):
        samples[-1]["databases"]["station"].update(status="FAIL", integrity="FAIL")

    result = scenario(evidence, apply=damage)
    assert result["status"] == "FAIL" and not result["reference_test_complete"]
    assert result["acceptance"]["database_integrity"]["databases"] == {
        "runtime": "PASS",
        "station": "FAIL",
    }

    def transient_missing(_, samples, __):
        del samples[1]["databases"]["station"]

    assert scenario(evidence, apply=transient_missing)["status"] != "PASS"


@pytest.mark.parametrize("level", [3, 4])
@pytest.mark.parametrize(
    "dimension",
    [
        "package_provenance",
        "configuration",
        "service_health",
        "resource_budget",
        "duration",
        "peripheral",
        "environment",
    ],
)
def test_adequate_duration_does_not_override_failed_dimensions(bench, level, dimension):
    evidence = importlib.import_module("edge_bench_evidence")

    def damage(header, samples, end):
        if dimension == "package_provenance":
            end["package"]["build_id"] = "different"
        elif dimension == "configuration":
            header["preflight"]["checks"]["configuration"]["status"] = "FAIL"
        elif dimension == "service_health":
            samples[-1]["services"]["agent"]["pid"] = 999
        elif dimension == "resource_budget":
            samples[-1]["services"]["agent"]["rss_bytes"] = 150_000_001
        elif dimension == "duration":
            samples.pop(-2)
            samples[-1]["sequence"] -= 1
        elif dimension == "peripheral":
            header["requested_peripherals"].append("gnss")
            header["peripherals"]["gnss"] = {"status": "PASS"}
            end["peripherals"]["gnss"] = {"status": "BLOCKED"}
        else:
            header["preflight"]["checks"]["reference"]["status"] = "FAIL"

    result = scenario(evidence, level=level, apply=damage)
    assert result["status"] in {"FAIL", "BLOCKED"}
    assert result["acceptance"][dimension]["status"] in {"FAIL", "BLOCKED"}
    assert not result["reference_test_complete"]


def test_cloud_cannot_pass_physical_and_short_run_cannot_pass_long(bench):
    evidence = importlib.import_module("edge_bench_evidence")
    assert scenario(evidence, mode="CLOUD_SMOKE")["status"] == "NOT_RUN"
    assert scenario(evidence, level=3)["status"] == "PASS"
    assert not scenario(evidence, level=3)["reference_test_complete"]

    def shorten(_, rows, __):
        del rows[-1]

    assert scenario(evidence, apply=shorten)["acceptance"]["duration"]["status"] == "BLOCKED"


def test_sqlite_bench_reports_real_corruption_and_missing(bench, tmp_path):
    db = tmp_path / "edge.db"
    assert bench.sqlite_sample(db, integrity=True, role="runtime")["status"] == "BLOCKED"
    db.write_bytes(b"not sqlite" * 100)
    assert bench.sqlite_sample(db, integrity=True, role="runtime")["status"] == "FAIL"


def test_manifest_rejects_extra_files_and_distinguishes_builds(bench, tmp_path):
    installer = importlib.import_module("edge_install")
    (tmp_path / "ofn_edge-0.1.0-py3-none-any.whl").write_bytes(b"fixture")
    (tmp_path / "NOTICE").write_text("fixture")
    first = installer.manifest(tmp_path, "a" * 64, "build-1")
    before = installer.package_identity(tmp_path, installer.verify(tmp_path))
    second = installer.manifest(tmp_path, "a" * 64, "build-2")
    after = installer.package_identity(tmp_path, installer.verify(tmp_path))
    assert first["version"] == second["version"]
    assert before["core_sha256"] == after["core_sha256"]
    assert before["manifest_sha256"] != after["manifest_sha256"]
    (tmp_path / "unexpected.whl").touch()
    with pytest.raises(ValueError, match="unlisted"):
        installer.verify(tmp_path)


def test_report_import_checks_board_and_recomputes_status(bench, tmp_path):
    from argparse import Namespace

    installer = importlib.import_module("edge_install")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "ofn_edge-0.1.0-py3-none-any.whl").write_bytes(b"fixture")
    doc = installer.manifest(bundle, "a" * 64, "test-01")
    package = bench.package_identity(bundle, doc)
    config = tmp_path / "edge.toml"
    config.write_text("version=1\n")
    report = tmp_path / "bench.jsonl"
    attachment = tmp_path / "redacted.log"
    attachment.write_text("marker intentionally excluded from imported summary")
    digest = installer.digest_file(config)
    records = [
        {
            "kind": "environment",
            "schema": 2,
            "reference": "4B",
            "mode": "PHYSICAL_REFERENCE",
            "level": 4,
            "hardware": {
                "model": "Raspberry Pi 3 Model B",
                "architecture": "aarch64",
                "memory_bytes_visible": 900_000_000,
                "pi_image": True,
                "os_release": {"ID": "debian"},
            },
            "environment_checks": [],
            "required_services": {},
            "required_databases": [],
            "sample_interval_s": 60,
            "required_duration_s": 1,
            "requested_peripherals": [],
            "peripherals": {},
            "started_at": "2026-12-11T00:00:00+00:00",
            "preflight": {
                "checks": {"configuration": {"status": "PASS"}},
                "package": package,
                "configuration_sha256": digest,
                "configuration_features": {},
                "configuration_version": 1,
            },
        },
        {"kind": "end", "at": "2026-12-11T00:00:01+00:00", "configuration_sha256": digest},
        {"kind": "summary", "status": "PASS"},
    ]
    report.write_text("".join(json.dumps(row) + "\n" for row in records))
    out = tmp_path / "import.json"
    args = Namespace(
        bundle=bundle,
        config=config,
        reference="4B",
        import_report=report,
        attachment=[("service", str(attachment))],
        output=out,
    )
    result = bench.import_evidence(args)
    assert result["status"] == "FAIL"
    assert result["acceptance"]["environment"]["status"] == "FAIL"
    assert result["acceptance"]["duration"]["status"] == "BLOCKED"
    assert "intentionally" not in out.read_text()
    config.write_text("version=1\n# new\n")
    with pytest.raises(ValueError, match="does not match"):
        bench.import_evidence(args)
