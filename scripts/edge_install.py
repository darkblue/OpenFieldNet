"""Install a checked wheel into an isolated, rollback-capable user prefix."""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tomllib
import venv
import zipfile
from datetime import UTC, datetime
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

RELEASE = re.compile(r"ofn_edge-[0-9A-Za-z_.]+-[0-9a-f]{16}")
MARKER = ".openfieldnet-edge-release"
RECEIPT = "openfieldnet-build.json"
WHEEL = re.compile(r"[a-zA-Z0-9_.+-]+\.whl")
BUILD_ID = re.compile(r"[a-zA-Z0-9_.-]{1,96}")
CHECKSUM = re.compile(r"[0-9a-f]{64}")
MANIFEST_FILES = {"release.json", "SHA256SUMS"}
GIT_OBJECT_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bundle_files(bundle: Path) -> set[str]:
    files = set()
    for path in bundle.rglob("*"):
        name = path.relative_to(bundle).as_posix()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unsupported bundle entry: {name}")
        if path.is_file() and name not in MANIFEST_FILES:
            if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in Path(name).parts):
                raise ValueError(f"Invalid bundle entry name: {name}")
            files.add(name)
    return files


def wheel_versions(files: dict) -> dict[str, str]:
    versions = {}
    for name in files:
        if WHEEL.fullmatch(name):
            distribution, version, *_ = name.split("-")
            key = re.sub(r"[-_.]+", "-", distribution.lower())
            if key in versions:
                raise ValueError(f"More than one wheel for {key}")
            versions[key] = version
    return versions


FEATURES = (
    "standard_install",
    "legacy_migration",
    "preview_distribution",
    "gnss_passive",
    "gnss_raw",
    "gnss_auto_record",
    "gnss_recovery",
    "gnss_selftest",
)


def capabilities(bundle: Path, files: dict, release: str) -> dict:
    if "DEVELOPMENT_PHASE" not in files:
        return {}
    phase = (bundle / "DEVELOPMENT_PHASE").read_text().strip()
    required = {
        "install.sh",
        "configs/edge/gnss.toml",
        "deployments/systemd/ofn-gnss.service",
        *(
            "scripts/" + x + ".py"
            for x in (
                "edge_layout",
                "edge_setup",
                "edge_normalize",
                "gnss_pi_test",
                "gnss_selftest",
                "gnss_recovery_test",
                "gnss_benchmark",
            )
        ),
        *(
            "docs/" + x + ".zh-CN.md"
            for x in (
                "automated-release",
                "release-download",
                "gnss-auto-recording",
                "gnss-selftest",
                "gnss-raspberry-pi",
                "gnss-recovery",
            )
        ),
    }
    crsf = release == "0.8.1" or "configs/edge/crsf.toml" in files
    remoteid = release in ("0.8.4", "0.8.5", "0.8.6") or "configs/edge/remoteid.toml" in files
    if remoteid:
        required.update(
            {
                "configs/edge/remoteid.toml",
                "deployments/systemd/ofn-remoteid.service",
                "docs/remoteid-raspberry-pi.zh-CN.md",
            }
        )
    if crsf:
        required.update(
            {
                "configs/edge/crsf.toml",
                "deployments/systemd/ofn-crsf.service",
                *(
                    "docs/crsf-" + suffix + ".zh-CN.md"
                    for suffix in ("auto-recording", "selftest", "raspberry-pi", "recovery")
                ),
            }
        )
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", phase) or required - files.keys():
        raise ValueError(f"Invalid development phase or missing inputs: {required - files.keys()}")
    with zipfile.ZipFile(bundle / f"ofn_edge-{release}-py3-none-any.whl") as wheel:
        entries = wheel.read(f"ofn_edge-{release}.dist-info/entry_points.txt").decode()
        if "ofn-gnss=ofn_edge.gnss_cli:main" not in entries.replace(
            " ", ""
        ).splitlines() or not all(
            f"ofn_edge/{module}.py" in wheel.namelist()
            for module in ("gnss_cli", "gnss_store", "gnss_stream", "gnss_test", "acquisition")
        ):
            raise ValueError("GNSS distribution incomplete")
        if crsf and (
            "ofn-crsf=ofn_edge.crsf_cli:main" not in entries.replace(" ", "").splitlines()
            or not all(
                f"ofn_edge/{name}.py" in wheel.namelist()
                for name in ("crsf_cli", "crsf_stream", "crsf_test", "linux_baud")
            )
        ):
            raise ValueError("CRSF distribution incomplete")
        if remoteid and (
            "ofn-remoteid=ofn_edge.remoteid_cli:main" not in entries.replace(" ", "").splitlines()
            or any(
                f"ofn_edge/{name}.py" not in wheel.namelist()
                for name in ("remoteid", "remoteid_cli", "remoteid_radio", "traffic_risk")
            )
        ):
            raise ValueError("Remote ID distribution incomplete")
    mavlink = (
        release in ("0.8.2", "0.8.3", "0.8.4", "0.8.5", "0.8.6")
        or "configs/edge/mavlink.toml" in files
    )
    if mavlink:
        required_mavlink = {
            "configs/edge/mavlink.toml",
            "deployments/systemd/ofn-mavlink.service",
            "docs/multi-protocol-bench.zh-CN.md",
        }
        with zipfile.ZipFile(bundle / f"ofn_mavlink-{release}-py3-none-any.whl") as wheel:
            cli = (
                wheel.read(f"ofn_mavlink-{release}.dist-info/entry_points.txt")
                .decode()
                .replace(" ", "")
            )
            if (
                required_mavlink - files.keys()
                or "ofn-mavlink=ofn_mavlink.cli:main" not in cli.splitlines()
                or any(
                    f"ofn_mavlink/{name}.py" not in wheel.namelist()
                    for name in ("journal", "journal_test", "cli")
                )
                or not any(name.startswith("pymavlink-") for name in files)
            ):
                raise ValueError("MAVLink distribution incomplete")
        with zipfile.ZipFile(bundle / f"ofn_edge-{release}-py3-none-any.whl") as wheel:
            if "ofn_edge/observatory.py" not in wheel.namelist():
                raise ValueError("Unified collector registry missing")
    features = dict.fromkeys(FEATURES, "INCLUDED")
    if mavlink:
        features.update(
            dict.fromkeys(
                (
                    "mavlink_passive",
                    "mavlink_raw",
                    "mavlink_recovery",
                    "unified_collector_status",
                    "multiprotocol_archive_samples",
                ),
                "INCLUDED",
            )
        )
    if crsf:
        features.update(
            dict.fromkeys(
                ("crsf_passive", "crsf_raw", "crsf_auto_record", "crsf_recovery", "crsf_selftest"),
                "INCLUDED",
            )
        )
    if release in ("0.8.3", "0.8.4", "0.8.5", "0.8.6"):
        with zipfile.ZipFile(bundle / f"ofn_edge-{release}-py3-none-any.whl") as wheel:
            required_history = {
                "ofn_edge/" + name + ".py"
                for name in ("history_lifecycle", "history_cli", "history_bundle", "provisioning")
            }
            if (
                not required_history.issubset(wheel.namelist())
                or "docs/edge-history-lifecycle.zh-CN.md" not in files
            ):
                raise ValueError("History lifecycle distribution incomplete")
        features.update(
            dict.fromkeys(
                ("sealed_history_archive", "local_history_retention", "unattended_setup"),
                "INCLUDED",
            )
        )
    if remoteid:
        features.update(
            dict.fromkeys(
                ("remoteid_ble_monitor", "remoteid_history", "remoteid_selftest"), "INCLUDED"
            )
        )
    if release in ("0.8.5", "0.8.6") or "docs/phase-08-5-hardware-acceptance.zh-CN.md" in files:
        with zipfile.ZipFile(bundle / f"ofn_edge-{release}-py3-none-any.whl") as wheel:
            if (
                "ofn_edge/bench_inventory.py" not in wheel.namelist()
                or "docs/phase-08-5-hardware-acceptance.zh-CN.md" not in files
            ):
                raise ValueError("Integrated bench distribution incomplete")
        features["integrated_bench_evidence"] = "INCLUDED"
    if release == "0.8.6":
        with zipfile.ZipFile(bundle / f"ofn_edge-{release}-py3-none-any.whl") as wheel:
            if (
                "ofn_edge/link_health.py" not in wheel.namelist()
                or "docs/phase-08-6-link-safety.zh-CN.md" not in files
            ):
                raise ValueError("Link health distribution incomplete")
        features["passive_link_health"] = "INCLUDED"
    return {"development_phase": phase, "feature_manifest": features}


def release_fields(bundle: Path, files: dict) -> dict:
    release = (bundle / "VERSION").read_text().strip()
    if not re.fullmatch(r"0\.[1-9][0-9]*\.(?:0|[1-9][0-9]*)", release):
        raise ValueError("Invalid release version")
    versions = wheel_versions(files)
    for name in ("edge", "protocol", "transport", "mavlink"):
        stem = "ofn_" + name
        if versions.get("ofn-" + name) != release:
            raise ValueError("Internal wheel version mismatch")
        wheel = next(path for path in files if path.startswith(stem + "-"))
        try:
            with zipfile.ZipFile(bundle / wheel) as z:
                with z.open(f"{stem}-{release}.dist-info/METADATA") as f:
                    meta = BytesParser().parsebytes(f.read(262144))
                if meta["Version"] != release or meta["Name"] != "ofn-" + name:
                    raise ValueError("Metadata version mismatch")
        except (zipfile.BadZipFile, KeyError) as exc:
            raise ValueError("Invalid internal wheel") from exc
    return {
        **capabilities(bundle, files, release),
        "release_version": release,
        "package_version": release,
        "stage": release[2:],
        "dependency_lock_sha256": digest_file(bundle / "uv.lock"),
        "supported_features": ["core", "station", "zenoh"],
        "channel": "CANDIDATE",
    }


def manifest(
    bundle: Path, commit: str, build_id: str | None = None, stage: str | None = None
) -> dict:
    if not GIT_OBJECT_ID.fullmatch(commit):
        raise ValueError("Bundle manifest requires a full Git commit SHA")
    build_id = build_id or datetime.now(UTC).strftime("local-%Y%m%dT%H%M%S%fZ")
    if not BUILD_ID.fullmatch(build_id):
        raise ValueError("Invalid build ID")
    files = sorted(bundle_files(bundle))
    edge = [name for name in files if WHEEL.fullmatch(name) and name.startswith("ofn_edge-")]
    if len(edge) != 1:
        raise ValueError("Expected exactly one core wheel in the bundle")
    document = {
        "schema": 2,
        "stage": stage,
        "git_commit": commit,
        "build_id": build_id,
        "version": edge[0].split("-")[1],
        "architecture": platform.machine(),
        "python": "3.12",
        "build_python": platform.python_version(),
        "signature": "UNSIGNED",
        "core_wheel": edge[0],
        "files": {name: digest_file(bundle / name) for name in files},
    }
    if "VERSION" in files:
        fields = release_fields(bundle, document["files"])
        if stage and stage != fields["stage"]:
            raise ValueError("Stage mismatch")
        ci = re.fullmatch(r"gha-([0-9]+)\.([0-9]+)(?:\..*)?", build_id)
        document.update(
            fields,
            schema=3,
            build_timestamp=datetime.now(UTC).isoformat(),
            ci_run_id=ci[1] if ci else None,
            ci_run_attempt=int(ci[2]) if ci else None,
        )
    elif document["version"] != "0.1.0":
        raise ValueError("Missing VERSION")
    else:
        document["stage"] = stage or "7.2"  # Original schema-2 fixture only
    wheel_versions(document["files"])
    metadata = bundle / "release.json"
    metadata.write_text(json.dumps(document, indent=2) + "\n")
    (bundle / "SHA256SUMS").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in document["files"].items())
        + f"{digest_file(metadata)}  release.json\n"
    )
    return document


def verify(bundle: Path) -> dict:
    actual = bundle_files(bundle)
    metadata = bundle / "release.json"
    document = json.loads(metadata.read_text())
    if (
        not isinstance(document, dict)
        or type(document.get("schema")) is not int
        or document["schema"] not in (1, 2, 3)
        or not GIT_OBJECT_ID.fullmatch(document.get("git_commit", ""))
        or document.get("signature") != "UNSIGNED"
        or not isinstance(document.get("files"), dict)
        or not isinstance(document.get("core_wheel"), str)
        or not re.fullmatch(r"ofn_edge-[A-Za-z0-9_.]+-py3-none-any\.whl", document["core_wheel"])
        or document["core_wheel"] not in document["files"]
        or document.get("version") != document["core_wheel"].split("-")[1]
        or document.get("python") != "3.12"
        or document.get("architecture") not in {"x86_64", "aarch64"}
    ):
        raise ValueError("Invalid bundle manifest")
    files = document["files"]
    if (document["schema"] < 3 or "DEVELOPMENT_PHASE" not in files) and (
        "feature_manifest" in document or "development_phase" in document
    ):
        raise ValueError("Unsupported feature claims")
    if document["schema"] >= 2:
        if (
            not re.fullmatch(r"[0-9]+\.[0-9]+", document.get("stage", ""))
            or not BUILD_ID.fullmatch(document.get("build_id", ""))
            or not re.fullmatch(r"3\.12\.[0-9]+", document.get("build_python", ""))
        ):
            raise ValueError("Invalid build identity")
        wheel_versions(files)
    else:
        # Compatibility with 7.1 artifacts, whose documentation was added after packing.
        actual = {name for name in actual if Path(name).suffix == ".whl"}
    if actual != files.keys():
        raise ValueError("Bundle contains unlisted files or is missing declared files")
    for name, expected in files.items():
        if not isinstance(expected, str) or not CHECKSUM.fullmatch(expected):
            raise ValueError("Invalid file digest in manifest")
        if digest_file(bundle / name) != expected:
            raise ValueError(f"SHA-256 mismatch for {name}")
    if document["schema"] >= 2:
        sums = "".join(f"{digest}  {name}\n" for name, digest in files.items())
        if (bundle / "SHA256SUMS").read_text() != sums + f"{digest_file(metadata)}  release.json\n":
            raise ValueError("Checksum list disagrees with manifest")
    if document["schema"] == 3:
        expected = release_fields(bundle, files)
        ci = re.fullmatch(r"gha-([0-9]+)\.([0-9]+)(?:\..*)?", document["build_id"])
        if (
            any(document.get(k) != v for k, v in expected.items())
            or not datetime.fromisoformat(document["build_timestamp"]).tzinfo
            or document["ci_run_id"] != (ci[1] if ci else None)
            or document["ci_run_attempt"] != (int(ci[2]) if ci else None)
        ):
            raise ValueError("Inconsistent release identity")
    return document


def package_identity(bundle: Path, document: dict) -> dict:
    return {
        **(
            {k: v for k, v in document.items() if k not in {"files", "core_wheel"}}
            if document["schema"] == 3
            else {}
        ),
        "git_commit": document["git_commit"],
        "version": document["version"],
        "stage": document.get("stage"),
        "build_id": document.get("build_id"),
        "architecture": document["architecture"],
        "build_python": document.get("build_python"),
        "signature": document["signature"],
        "manifest_sha256": digest_file(bundle / "release.json"),
        "core_sha256": document["files"][document["core_wheel"]],
    }


def installed_versions(python: Path) -> dict[str, str]:
    command = [
        str(python),
        "-I",
        "-c",
        (
            "import json, re, importlib.metadata as m; "
            "print(json.dumps({re.sub(r'[-_.]+','-',d.metadata['Name'].lower()):d.version "
            "for d in m.distributions() if d.metadata['Name'].lower() != 'pip'}))"
        ),
    ]
    return json.loads(
        subprocess.check_output(command, text=True, timeout=15, stderr=subprocess.DEVNULL)
    )


def verify_receipt(program: Path, package: dict, available: dict[str, str]) -> dict:
    release = program.resolve().parent.parent
    receipt = json.loads((release / RECEIPT).read_text())
    if receipt["package"] != package:
        raise ValueError("Installed build does not match the candidate manifest")
    versions = receipt["installed"]
    if (
        versions.get("ofn-edge") != package["version"]
        or any(available.get(name) != version for name, version in versions.items())
        or installed_versions(release / "bin/python") != versions
    ):
        raise ValueError("Installed distributions differ from candidate receipt")
    return receipt


def device_permission(path: Path) -> str:
    try:
        if not stat.S_ISCHR(path.lstat().st_mode):
            return "not_character_device"
        if not os.access(path, os.R_OK, effective_ids=True):
            return "permission_denied"
    except FileNotFoundError:
        return "device_missing"
    except OSError:
        return "device_unavailable"
    return "readable"


def preflight(
    config: Path | None, bundle: Path | None, storage: Path, program: Path | None
) -> dict:
    def result(state, reason):
        return {"status": state, "detail": reason}

    os_metadata = platform.freedesktop_os_release()
    board_path = Path("/proc/device-tree/model")
    model = board_path.read_text(errors="replace").rstrip("\x00\n") if board_path.exists() else None
    system = shutil.which("systemctl")
    active = Path("/run/systemd/system").is_dir()
    machine = platform.machine()
    python = platform.python_version()
    mem = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    disk = shutil.disk_usage(storage)
    checks = {
        "architecture": result("PASS" if machine in ("x86_64", "aarch64") else "FAIL", machine),
        "board": result("PASS" if model else "NOT_APPLICABLE", model or "no device-tree model"),
        "python": result("PASS" if sys.version_info[:2] == (3, 12) else "FAIL", python),
        "memory": result("PASS" if mem >= 700_000_000 else "BLOCKED", mem),
        "disk_free": result("PASS" if disk.free >= 268_435_456 else "BLOCKED", disk.free),
        "account": result(
            "PASS" if os.geteuid() != 0 else "BLOCKED", "use a regular service account"
        ),
        "storage_access": result(
            "PASS" if os.access(storage, os.W_OK | os.X_OK) else "FAIL",
            "selected directory requires write and search permission",
        ),
        "systemd": result(
            "PASS" if system and active else "NOT_APPLICABLE", "PID 1 systemd required"
        ),
    }
    verified = None
    package = None
    if bundle:
        try:
            verified = verify(bundle)
            match = verified["architecture"] == machine
            package = package_identity(bundle, verified)
            checks["bundle"] = result(
                "PASS" if match else "FAIL",
                "SHA-256 verified, unsigned" if match else "architecture mismatch",
            )
        except (OSError, ValueError, TypeError):
            checks["bundle"] = result("FAIL", "bundle or SHA-256 validation failed")
    else:
        checks["bundle"] = result("NOT_RUN", "provide --bundle to verify wheels")
    if package and verified and verified["schema"] >= 2 and program:
        try:
            receipt = verify_receipt(program, package, wheel_versions(verified["files"]))
            checks["installed_provenance"] = result(
                "PASS", "installed build and distribution versions match"
            )
            package = package | {
                "installed_python": receipt["installed_python"],
                "features": receipt["features"],
            }
        except FileNotFoundError:
            checks["installed_provenance"] = result(
                "BLOCKED", "candidate installation receipt missing"
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.SubprocessError,
        ):
            checks["installed_provenance"] = result(
                "FAIL", "installed build or dependencies differ from candidate"
            )
    else:
        checks["installed_provenance"] = result(
            "NOT_RUN", "supply a versioned bundle and installed program"
        )
    configuration_sha256 = None
    configuration_features: dict = {}
    version = None
    if config:
        try:
            raw = config.read_bytes()
            contents = tomllib.loads(raw.decode())
            configuration_sha256 = hashlib.sha256(raw).hexdigest()
            from edge_environment import inspect_state

            try:
                info = inspect_state(config, idle=False)
                checks["runtime_storage"] = result("PASS", info)
            except (OSError, ValueError, KeyError) as err:
                checks["runtime_storage"] = result("FAIL", str(err))
            hardware = contents.get("hardware", {})
            configuration_features = {
                "provider": hardware.get("provider", "mock"),
                "serial_protocol": hardware.get("serial_protocol", "raw"),
                "mqtt_archive": bool(contents.get("communication", {}).get("mqtt_host")),
                "media_configured": contents.get("media", {}).get("provider", "none") != "none",
            }
            version = contents.get("version")
            if type(version) is not int or version != 1:
                raise ValueError("unsupported version")
            if program:
                validation = subprocess.run(
                    [str(program), "--config", str(config), "validate"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if validation.returncode:
                    raise ValueError("edge schema rejected configuration")
            checks["configuration"] = result(
                "PASS" if program else "NOT_RUN",
                "schema valid" if program else "TOML and version only",
            )
            for field in ("serial", "camera"):
                selected = contents.get("hardware", {}).get(field)
                if selected:
                    state = device_permission(config.absolute().parent / selected)
                    checks[field] = result("PASS" if state == "readable" else "BLOCKED", state)
                else:
                    checks[field] = result("NOT_APPLICABLE", "optional device not configured")
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            checks["configuration"] = result(
                "FAIL", "configuration missing, invalid or incompatible"
            )
    else:
        checks["configuration"] = result("NOT_RUN", "provide --config")
    return {
        "os": os_metadata.get("PRETTY_NAME"),
        "checks": checks,
        "configuration_version": version,
        "configuration_sha256": configuration_sha256,
        "configuration_features": configuration_features,
        "package": package,
    }


def select(prefix: Path, name: str, target: Path) -> None:
    with TemporaryDirectory(prefix=".activate-", dir=prefix) as staging:
        link = Path(staging) / name
        link.symlink_to(target)
        link.replace(prefix / name)


def linked(prefix: Path, name: str) -> Path | None:
    path = prefix / name
    if not path.exists() and not path.is_symlink():
        return None
    if not path.is_symlink():
        raise ValueError(f"Unexpected file at {path}")
    resolved = path.resolve()
    if resolved.parent != prefix / "releases" or not (resolved / MARKER).is_file():
        raise ValueError(f"Invalid release link at {path}")
    return resolved


def check(release: Path, config: Path | None) -> None:
    program = release / "bin/ofn-edge"
    command = (
        [str(program), "--config", str(config), "validate"]
        if config
        else [str(program), "--version"]
    )
    subprocess.run(command, check=True, timeout=15, capture_output=True)


def install(
    prefix: Path,
    wheel: Path,
    expected: str,
    config: Path | None,
    bundle: Path | None = None,
    features: str = "core",
) -> None:
    wheel = wheel.resolve(strict=True)
    if not re.fullmatch(r"ofn_edge-[A-Za-z0-9_.]+-py3-none-any\.whl", wheel.name):
        raise ValueError("Expected the standalone ofn_edge wheel")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected a lowercase SHA-256 digest")
    # Inspect and use a private copy so the input cannot change after verifying.
    with TemporaryDirectory(prefix=".wheel-", dir=prefix) as staging:
        copied = Path(staging) / wheel.name
        shutil.copyfile(wheel, copied)
        digest = digest_file(copied)
        if bundle:
            original = verify(bundle)
            if original["architecture"] != platform.machine() or sys.version_info[:2] != (3, 12):
                raise ValueError("Bundle requires the matching architecture and Python 3.12")
            identity = package_identity(bundle, original)
            for name, checksum in original["files"].items():
                if not WHEEL.fullmatch(name):
                    continue
                target = copied.parent / name
                if target != copied:
                    shutil.copyfile(bundle / name, target)
                if digest_file(target) != checksum:
                    raise ValueError(f"Wheel SHA-256 mismatch for {name}")
        if digest != expected:
            raise ValueError("Wheel SHA-256 mismatch")
        old = linked(prefix, "current")
        release_hash = digest
        if bundle:
            bundle_contents = identity["manifest_sha256"].encode()
            release_hash = hashlib.sha256(bundle_contents + features.encode()).hexdigest()
        release = prefix / "releases" / f"{wheel.name.split('-py3-')[0]}-{release_hash[:16]}"
        if release.exists() and not (release / MARKER).is_file():
            raise ValueError("The release directory already exists without an ownership marker")
        if not release.exists():
            release.mkdir()
            try:
                venv.EnvBuilder(with_pip=True).create(release)
                packages = ["--no-deps", str(copied)]
                if (
                    bundle
                    and original.get("feature_manifest", {}).get("mavlink_passive") == "INCLUDED"
                ):
                    packages = ["--find-links", str(copied.parent), "ofn-edge", "ofn-mavlink"]
                if bundle and features != "core":
                    packages = [
                        "--find-links",
                        str(copied.parent),
                        "ofn-edge[network,integrity]",
                        "ofn-mavlink",
                    ]
                    if features == "zenoh":
                        packages.append("ofn-transport[zenoh]")
                subprocess.run(
                    [
                        str(release / "bin/python"),
                        "-I",
                        "-m",
                        "pip",
                        "--isolated",
                        "install",
                        "--no-index",
                        "--report",
                        str(copied.parent / "pip-install.json"),
                        *packages,
                    ],
                    check=True,
                    timeout=120,
                    capture_output=True,
                )
                if bundle and original["schema"] >= 2:
                    staged = copied.parent
                    versions = {}
                    report = json.loads((staged / "pip-install.json").read_text())
                    for entry in report["install"]:
                        download = entry["download_info"]
                        url = urlsplit(download["url"])
                        path = Path(unquote(url.path))
                        checksum = download["archive_info"]["hashes"]["sha256"]
                        if (
                            url.scheme != "file"
                            or path.parent != staged
                            or original["files"].get(path.name) != checksum
                        ):
                            raise ValueError("pip selected a wheel outside the verified snapshot")
                        name = re.sub(r"[-_.]+", "-", entry["metadata"]["name"].lower())
                        versions[name] = entry["metadata"]["version"]
                    python = release / "bin/python"
                    if (
                        installed_versions(python) != versions
                        or versions.get("ofn-edge") != identity["version"]
                    ):
                        raise ValueError("Installed versions differ from verified wheel selections")
                    subprocess.run(
                        [str(python), "-I", "-m", "pip", "--isolated", "check"],
                        capture_output=True,
                        check=True,
                        timeout=20,
                    )
                    if "scripts/edge_update.py" in original["files"]:
                        tools = release / "maintenance-tools"
                        tools.mkdir()
                        for script in (
                            "edge_install.py",
                            "edge_update.py",
                            "edge_channel.py",
                            "edge_environment.py",
                            "storage_guard.py",
                            "edge_setup.py",
                            "edge_layout.py",
                            "edge_normalize.py",
                            "edge_field.py",
                            "edge_pi_bench.py",
                            "edge_bench_evidence.py",
                            "edge_pi_config.py",
                        ):
                            if "scripts/" + script not in original["files"]:
                                continue
                            shutil.copyfile(bundle / "scripts" / script, tools / script)
                            if (
                                digest_file(tools / script)
                                != original["files"]["scripts/" + script]
                            ):
                                raise ValueError("Update helper digest mismatch")
                        if "scripts/edge_field.py" in original["files"]:
                            evidence = release / "verified-bundle"
                            shutil.copytree(bundle, evidence, symlinks=True)
                            if (
                                verify(evidence) != original
                                or digest_file(evidence / "release.json")
                                != identity["manifest_sha256"]
                            ):
                                raise ValueError("retained evidence differs from approved build")
                        for rel, expected_hash in original["files"].items():
                            if (
                                rel.startswith("configs/edge/raspberry-pi/")
                                or rel == "deployments/systemd/ofn-edge.service"
                            ):
                                output = release / rel
                                output.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copyfile(bundle / rel, output)
                                if digest_file(output) != expected_hash:
                                    raise ValueError("Template digest mismatch")
                    shutil.copyfile(bundle / "release.json", release / "release.json")
                    if digest_file(release / "release.json") != identity["manifest_sha256"]:
                        raise ValueError("Manifest changed during installation")
                    (release / RECEIPT).write_text(
                        json.dumps(
                            {
                                "receipt_schema": 2,
                                "installation_path": str(release),
                                "installed_at": datetime.now(UTC).isoformat(),
                                "verification": "PASS",
                                "installation": "PASS",
                                "package": identity,
                                "features": features,
                                "installed": versions,
                                "installed_python": platform.python_version(),
                                "python_executable": sys.executable,
                                "configuration_sha256": digest_file(config) if config else None,
                            },
                            indent=2,
                        )
                        + "\n"
                    )
                check(release, config)
                (release / MARKER).write_text(release_hash + "\n")
            except BaseException:
                shutil.rmtree(release)
                raise
        else:
            if (release / MARKER).read_text().strip() != release_hash:
                raise ValueError("Existing release digest does not match")
            if bundle and original["schema"] >= 2:
                verify_receipt(
                    release / "bin/ofn-edge", identity, wheel_versions(original["files"])
                )
            check(release, config)
        if old and old != release:
            select(prefix, "previous", old)
        select(prefix, "current", release)


def describe(prefix: Path, name: str) -> dict:
    path = linked(prefix, name)
    if not path:
        return {"state": "NOT_INSTALLED"}
    receipt = path / RECEIPT
    if not receipt.is_file():
        return {"state": "UNKNOWN", "path": str(path)}
    data = json.loads(receipt.read_bytes())
    key = hashlib.sha256(
        data["package"]["manifest_sha256"].encode() + data["features"].encode()
    ).hexdigest()
    ok = (
        key == (path / MARKER).read_text().strip()
        and data["installed"].get("ofn-edge") == data["package"]["version"]
        and installed_versions(path / "bin/python") == data["installed"]
    )
    if data.get("receipt_schema") == 2:
        meta = path / "release.json"
        ok = (
            ok
            and meta.is_file()
            and data["package"] == package_identity(path, json.loads(meta.read_bytes()))
        )
    return {**data, "path": str(path), "state": "VERIFIED" if ok else "INTEGRITY_FAILURE"}


def compare(prefix: Path, bundle: Path) -> dict:
    try:
        doc = verify(bundle)
        candidate = package_identity(bundle, doc)
        current = describe(prefix, "current")
        state = current["state"]
        if doc["architecture"] != platform.machine() or sys.version_info[:2] != (3, 12):
            state = "INCOMPATIBLE"
        elif state == "VERIFIED":
            state = "SAME_BUILD" if candidate == current["package"] else "DIFFERENT_BUILD"
        return {"state": state, "current": current, "candidate": candidate, "direction": "UNKNOWN"}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, AttributeError):
        return {"state": "INTEGRITY_FAILURE"}


def main() -> int:
    cli = argparse.ArgumentParser()
    cli.add_argument("--prefix", type=Path, default=Path.home() / ".local/share/openfieldnet-edge")
    cli.add_argument("--config", type=Path)
    commands = cli.add_subparsers(dest="action", required=True)
    adding = commands.add_parser("install")
    source = adding.add_mutually_exclusive_group(required=True)
    source.add_argument("--wheel", type=Path)
    source.add_argument("--bundle", type=Path)
    adding.add_argument("--sha256")
    adding.add_argument("--features", choices=("core", "station", "zenoh"), default="core")
    inspect = commands.add_parser("preflight")
    inspect.add_argument("--bundle", type=Path)
    inspect.add_argument("--storage", type=Path)
    inspect.add_argument("--program", type=Path)
    verifying = commands.add_parser("verify")
    verifying.add_argument("--bundle", type=Path, required=True)
    creating = commands.add_parser("manifest")
    creating.add_argument("--bundle", type=Path, required=True)
    creating.add_argument("--commit", required=True)
    creating.add_argument("--build-id")
    creating.add_argument("--stage")
    commands.add_parser("compare").add_argument("--bundle", type=Path, required=True)
    commands.add_parser("status").add_argument("--json", action="store_true")
    for action in ("rollback", "uninstall"):
        commands.add_parser(action)
    args = cli.parse_args()
    prefix = args.prefix.resolve()
    try:
        os.umask(0o077)
        if args.action == "verify":
            print(json.dumps(verify(args.bundle), indent=2))
            return 0
        if args.action == "manifest":
            if not (args.bundle / "VERSION").is_file():
                raise ValueError("New candidates require VERSION")
            manifest(args.bundle, args.commit, args.build_id, args.stage)
            return 0
        if args.action == "preflight":
            location = args.storage
            if args.config:
                location = (
                    args.config.absolute().parent
                    / tomllib.loads(args.config.read_text())["storage"]["directory"]
                )
            if not location:
                raise ValueError("supply --storage or --config")
            report = preflight(
                args.config,
                args.bundle,
                location if location.is_dir() else Path.home(),
                args.program,
            )
            print(json.dumps(report, indent=2))
            return (
                2
                if any(c["status"] in {"FAIL", "BLOCKED"} for c in report["checks"].values())
                else 0
            )
        if args.action == "compare":
            result = compare(prefix, args.bundle)
            print(json.dumps(result, indent=2))
            return 2 if result["state"] in {"INCOMPATIBLE", "INTEGRITY_FAILURE", "UNKNOWN"} else 0
        if args.action == "status" and args.json:
            info = {name: describe(prefix, name) for name in ("current", "previous")}
            print(json.dumps(info, indent=2))
            return 2 if any(row["state"] == "INTEGRITY_FAILURE" for row in info.values()) else 0
        prefix.mkdir(parents=True, exist_ok=True)
        releases = prefix / "releases"
        releases.mkdir(exist_ok=True)
        if releases.is_symlink():
            raise ValueError("The releases directory cannot be a symbolic link")
        with (prefix / ".install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if any(
                os.path.lexists(flag)
                for flag in (prefix / "PROTECTED", prefix / "maintenance/bench-active.json")
            ):
                raise ValueError("protected installation")
            if args.action == "install":
                if args.bundle:
                    if args.sha256:
                        raise ValueError("Supply wheel digests in the bundle manifest")
                    document = verify(args.bundle)
                    wheel = args.bundle / document["core_wheel"]
                    expected = document["files"][document["core_wheel"]]
                else:
                    if not args.sha256 or args.features != "core":
                        raise ValueError(
                            "Standalone wheel requires --sha256; use a bundle for extras"
                        )
                    wheel, expected = args.wheel, args.sha256
                if args.config:
                    from edge_environment import inspect_state

                    inspect_state(args.config, prefix, create=True)
                install(prefix, wheel, expected, args.config, args.bundle, args.features)
            elif args.action == "rollback":
                current, previous = (linked(prefix, name) for name in ("current", "previous"))
                if not previous or not current:
                    raise ValueError("Two installed releases are needed for rollback")
                if describe(prefix, "previous")["state"] == "INTEGRITY_FAILURE":
                    raise ValueError("Previous installation failed integrity check")
                check(previous, args.config)
                select(prefix, "current", previous)
                select(prefix, "previous", current)
            elif args.action == "uninstall":
                for name in ("current", "previous"):
                    if linked(prefix, name):
                        (prefix / name).unlink()
                for entry in releases.iterdir():
                    if (
                        not entry.is_symlink()
                        and RELEASE.fullmatch(entry.name)
                        and (entry / MARKER).is_file()
                    ):
                        shutil.rmtree(entry)
            else:
                current = linked(prefix, "current")
                print(current or "NOT_INSTALLED")
                if current:
                    check(current, args.config)
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"edge installation: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
