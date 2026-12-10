"""Pinned simulation processes behind the same passive ingress lifecycle."""

import os
import signal
import subprocess
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypedDict

LOOPBACK = "127.0.0.1"
VehicleKind = Literal["multirotor", "fixed-wing", "ground-rover", "surface-vehicle"]


class VehicleCapabilities(TypedDict):
    backend: Literal["SITL"]
    firmware: str
    vehicle_type: VehicleKind
    telemetry: bool
    ground_truth: bool
    start_stop: bool
    pause_resume: bool
    simulation_clock: bool
    flight_log_export: bool


@dataclass(frozen=True)
class SITLSource:
    identity: str
    firmware: str
    version: str
    udp_port: int
    gcs_port: int
    vehicle_kind: VehicleKind = "multirotor"

    @property
    def raw_topic(self) -> str:
        return f"ofn/v1/mavlink/{self.identity}/raw"

    @property
    def status_topic(self) -> str:
        return f"ofn/v1/mavlink/{self.identity}/ingress"

    @property
    def evidence_topic(self) -> str:
        return f"ofn/v1/mavlink/{self.identity}/evidence"

    @property
    def capabilities(self) -> VehicleCapabilities:
        return {
            "backend": "SITL",
            "firmware": self.firmware,
            "vehicle_type": self.vehicle_kind,
            "telemetry": True,
            "ground_truth": False,
            "start_stop": True,
            "pause_resume": False,
            "simulation_clock": False,
            "flight_log_export": True,
        }


PX4 = SITLSource("px4-sih", "PX4", "1.16.0", 14550, 14651)
ARDU = SITLSource("arducopter", "ArduCopter", "4.6.3", 14555, 14652)
SOURCES = {source.identity: source for source in (PX4, ARDU)}


class SimulationProcess:
    def __init__(self, source: SITLSource, installation: Path):
        self.source = source
        install = installation.resolve()
        if source == PX4:
            self.cwd = install / "rootfs"
            firmware = install / "bin" / "px4"
            self.args = ["-d", "-w", str(self.cwd), str(install / "etc")]
            self.env = {"PX4_SIM_MODEL": "sihsim_quadx", "PX4_SIMULATOR": "sihsim"}
            if not (install / "etc").is_dir():
                raise FileNotFoundError("Expected the PX4 generated etc directory")
        else:
            firmware = install / "arducopter"
            self.cwd = Path(os.environ.get("OFN_ARDU_STATE", install)).resolve()
            self.args = [
                "-M",
                "quad",
                "--serial0",
                f"udpclient:{LOOPBACK}:{source.udp_port}",
                "--serial1",
                "none",
                "--serial2",
                "none",
                "--defaults",
                str(install / "defaults.parm"),
            ]
            self.env = {}
        if not os.access(firmware, os.X_OK) or not self.cwd.is_dir():
            raise FileNotFoundError(
                f"Expected executable firmware and writable SITL state for {source.identity}"
            )
        self.command = [str(firmware), *self.args]
        self.process: subprocess.Popen | None = None

    def __enter__(self):
        self.process = subprocess.Popen(
            self.command,
            cwd=self.cwd,
            env=os.environ | self.env,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        return self

    def __exit__(self, *_):
        process = self.process
        if process is not None and process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
