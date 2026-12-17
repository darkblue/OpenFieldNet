"""Pin identity once, independently observe the mutable installation link."""

import json
import platform
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import package_version


def receipt(root: Path) -> dict:
    try:
        item = json.loads((root / "openfieldnet-build.json").read_bytes())
        if isinstance(item.get("package"), dict):
            return item
    except (OSError, ValueError, AttributeError):
        pass
    return {}


class ProcessBuild:
    def __init__(self, root: Path, program: Path):
        self.started = datetime.now(UTC).isoformat()
        self.root = root.resolve()
        self.program = str(program.resolve())
        self.version = package_version()
        self.running = receipt(self.root).get("package", {})
        self.current = (
            self.root.parent.parent / "current"
            if self.root.parent.name == "releases"
            else self.root
        )
        try:
            self.model = Path("/proc/device-tree/model").read_text().strip("\0\n")
        except OSError:
            self.model = "UNKNOWN"

    def observe(self, device: str, config_digest: str | None) -> dict:
        installed = receipt(self.current)
        disk = installed.get("package", {})
        state = "UNKNOWN"
        if self.running.get("manifest_sha256") and disk.get("manifest_sha256"):
            state = (
                "MATCH"
                if self.running == disk and self.current.resolve() == self.root
                else "RESTART_REQUIRED"
            )
            if self.running.get("version") != self.version:
                state = "INTEGRITY_FAILURE"
        return {
            "kind": "inventory",
            "device": device,
            "hardware": self.model,
            "program": self.program,
            "interpreter": str(self.root / "bin/python"),
            "process_started_at": self.started,
            "installed_at": installed.get("installed_at"),
            "installed_package": disk,
            "running_package": self.running,
            "development_phase": self.running.get("development_phase", "UNKNOWN"),
            "feature_manifest": self.running.get("feature_manifest", "UNKNOWN"),
            "configuration_sha256": config_digest,
            "software_version": self.version,
            "architecture": platform.machine(),
            "observed_at": datetime.now(UTC).isoformat(),
            "verification": state,
        }


PROCESS = ProcessBuild(Path(sys.prefix), Path(sys.argv[0] or sys.executable))


def config_digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()
