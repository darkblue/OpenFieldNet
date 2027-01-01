"""Assemble immutable release inputs from the native jobs in one workflow run."""

import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from edge_channel import REPO, WORKFLOW, require, version
from edge_install import digest_file, verify, wheel_versions


def create(root, out, platforms=(("arm64", "aarch64"), ("amd64", "x86_64"))):
    v = Path("VERSION").read_text().strip()
    version(v)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    out.mkdir()
    assets = {}
    builds = set()
    for arch, cpu in platforms:
        folder = root / ("pi-" + arch)
        d = verify(folder)
        require(
            d["architecture"] == cpu
            and d["release_version"] == v
            and d["git_commit"] == commit
            and d["dependency_lock_sha256"] == digest_file(Path("uv.lock")),
            "build drift",
        )
        builds.add(d["build_id"])
        stem = f"ofn-edge-{v}-{arch}"
        archive = out / (stem + ".zip")
        with ZipFile(archive, "x") as z:
            for name in sorted([*d["files"], "release.json", "SHA256SUMS"]):
                z.write(folder / name, name)
        manifest = folder / "release.json"
        (out / (stem + ".release.json")).write_bytes(manifest.read_bytes())
        bom = {
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "version": 1,
            "components": [
                {"type": "library", "name": n, "version": w, "purl": f"pkg:pypi/{n}@{w}"}
                for n, w in wheel_versions(d["files"]).items()
            ],
        }
        (out / (stem + ".cdx.json")).write_text(json.dumps(bom, indent=2))
        assets[arch] = {
            "file": archive.name,
            "bytes": archive.stat().st_size,
            "sha256": digest_file(archive),
            "manifest_sha256": digest_file(manifest),
        }
    require(len(builds) == 1, "mixed native runs")
    info = {
        "schema": 1,
        "version": v,
        "tag": "v" + v,
        "repository": REPO,
        "workflow": WORKFLOW,
        "commit": commit,
        "build_id": builds.pop(),
        "created": d["build_timestamp"],
        "assets": assets,
    }
    changes = subprocess.check_output(["git", "log", "-10", "--format=- %h %s"], text=True)
    notes = (
        f"# OpenFieldNet {v}\n\nLinux ARM64 and AMD64, Python 3.12. Candidate software checks only. Hardware NOT_RUN. No database migration. Older clients need offline bootstrap. Stop protected experiments before maintenance.\n\n"
        + changes
        + "\n"
        + Path("KNOWN_ISSUES.md").read_text()
    )
    (out / "NOTES.md").write_text(notes)
    for trial in root.glob("*-trial.json"):
        (out / trial.name).write_bytes(trial.read_bytes())
    info["metadata"] = {f.name: digest_file(f) for f in sorted(out.iterdir()) if f.suffix != ".zip"}
    for name, channel in [("release-index", "candidate"), ("stable-index", "stable")]:
        (out / (name + ".json")).write_text(
            json.dumps(info | {"channel": channel}, sort_keys=True, indent=2) + "\n"
        )
    (out / "SHA256SUMS").write_text(
        "".join(f"{digest_file(f)}  {f.name}\n" for f in sorted(out.iterdir()))
    )


def check_gnss(d, trial, arch, digest):
    evidence = trial.get("gnss", {})
    require(
        bool(d.get("development_phase"))
        and bool(d.get("feature_manifest"))
        and evidence.get("manifest_sha256") == digest
        and evidence.get("arch") == arch
        and trial.get("build") == d["build_id"]
        and trial.get("commit") == d["git_commit"]
        and all(
            evidence.get(k) == "PASS"
            for k in (
                "distribution",
                "no_data",
                "nmea_ubx",
                "pty_raw",
                "sigkill",
                "upgrade_rollback",
            )
        ),
        "missing or unrelated GNSS native trial",
    )


def check_crsf(document, trial, arch, digest):
    if document.get("feature_manifest", {}).get("crsf_passive") != "INCLUDED":
        require(document["release_version"] != "0.8.1", "CRSF missing from 0.8.1")
        return
    evidence = trial.get("crsf", {})
    require(
        evidence.get("arch") == arch
        and evidence.get("manifest_sha256") == digest
        and trial.get("build") == document["build_id"]
        and trial.get("commit") == document["git_commit"]
        and all(
            evidence.get(check) == "PASS"
            for check in ("distribution", "pty_raw", "sigkill", "upgrade_rollback")
        ),
        "missing or unrelated CRSF native trial",
    )


def check_mavlink(document, trial, arch, digest):
    if document.get("feature_manifest", {}).get("mavlink_passive") != "INCLUDED":
        require(
            document["release_version"] not in ("0.8.2", "0.8.3", "0.8.4", "0.8.5", "0.8.6"),
            "MAVLink missing",
        )
        return
    evidence = trial.get("mavlink", {})
    require(
        evidence.get("arch") == arch
        and evidence.get("manifest_sha256") == digest
        and trial.get("build") == document["build_id"]
        and trial.get("commit") == document["git_commit"]
        and all(
            evidence.get(check) == "PASS"
            for check in ("distribution", "pty_raw", "sigkill", "upgrade_rollback", "parallel")
        ),
        "missing or unrelated MAVLink native trial",
    )


def check_history(document, trial, arch, digest):
    if document["release_version"] not in ("0.8.3", "0.8.4", "0.8.5", "0.8.6"):
        return
    require(
        document.get("feature_manifest", {}).get("local_history_retention") == "INCLUDED"
        and trial.get("history", {}).get("upgrade_rollback") == "PASS"
        and trial.get("mavlink", {}).get("arch") == arch
        and trial.get("mavlink", {}).get("manifest_sha256") == digest,
        "missing native upgrade and sealed-history trial",
    )


def check_remoteid(document, trial, arch, digest):
    if (
        document["release_version"] not in ("0.8.4", "0.8.5", "0.8.6")
        and document.get("feature_manifest", {}).get("remoteid_ble_monitor") != "INCLUDED"
    ):
        return
    evidence = trial.get("remoteid", {})
    require(
        document.get("feature_manifest", {}).get("remoteid_history") == "INCLUDED"
        and evidence.get("arch") == arch
        and evidence.get("manifest_sha256") == digest
        and evidence.get("distribution") == evidence.get("rebuild") == "PASS"
        and evidence.get("hardware") == "NOT_RUN",
        "missing matching native Remote ID distribution evidence",
    )


def check_integrated_bench(manifest, trial, arch, digest):
    if (
        manifest["release_version"] in ("0.8.5", "0.8.6")
        or manifest.get("feature_manifest", {}).get("integrated_bench_evidence") == "INCLUDED"
    ):
        require(
            manifest.get("feature_manifest", {}).get("integrated_bench_evidence") == "INCLUDED"
            and trial.get("integrated_bench")
            == {"arch": arch, "manifest_sha256": digest, "status": "PASS"},
            "missing matching native integrated bench evidence",
        )


if __name__ == "__main__":
    source = Path(sys.argv[1])
    for platform in ("arm64", "amd64"):
        folder = source / ("pi-" + platform)
        manifest = verify(folder)
        result = json.loads((source / (platform + "-trial.json")).read_text())
        digest = digest_file(folder / "release.json")
        check_gnss(manifest, result, platform, digest)
        check_crsf(manifest, result, platform, digest)
        check_mavlink(manifest, result, platform, digest)
        check_history(manifest, result, platform, digest)
        check_remoteid(manifest, result, platform, digest)
        check_integrated_bench(manifest, result, platform, digest)
    create(Path(sys.argv[1]), Path(sys.argv[2]))


def deployment(root, out, dest, arch):
    """Ship only the requested ZIP plus its launcher and the unchanged index."""
    import shutil

    dest.mkdir(parents=True)
    index = out / "release-index.json"
    row = json.loads(index.read_text())["assets"][arch]
    folder = root / ("pi-" + arch)
    for path in (index, out / row["file"], folder / "install.sh"):
        shutil.copyfile(path, dest / path.name)
    for name in ("scripts", "configs", "deployments", "docs"):
        shutil.copytree(folder / name, dest / name)
    with (dest / "SHA256SUMS").open("x") as f:
        for path in sorted(dest.rglob("*")):
            if path.is_file() and path.name != "SHA256SUMS":
                f.write(f"{digest_file(path)}  {path.relative_to(dest)}\n")
