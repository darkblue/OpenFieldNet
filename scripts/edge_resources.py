"""Measure a bounded run of the standalone mock edge service on this Linux host."""

import argparse
import json
import os
import platform
import statistics
import subprocess
import time
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory


def measure(program: str, config_template: Path, samples: int) -> dict:
    with TemporaryDirectory(prefix="ofn-edge-resource-") as directory:
        base = Path(directory)
        config = base / "node.toml"
        config.write_text(
            config_template.read_text().replace("sample_interval = 1", "sample_interval = 0.1")
        )
        began = time.monotonic()
        task = subprocess.Popen(
            [program, "--config", str(config), "run", "--samples", str(samples)],
            stdout=subprocess.PIPE,
            text=True,
        )
        startup = None
        rss = []
        cpu = []
        io_written = None
        proc = Path("/proc") / str(task.pid)
        hertz = os.sysconf("SC_CLK_TCK")
        previous_s, previous_cpu = began, 0.0
        state = base / tomllib.loads(config.read_text())["storage"]["directory"]
        try:
            while task.poll() is None:
                if time.monotonic() - began > samples * 0.1 + 30:
                    raise TimeoutError("Edge resource run did not finish")
                stamp = time.monotonic()
                if startup is None and (state / "edge.db").is_file():
                    startup = stamp - began
                try:
                    info = (proc / "status").read_text()
                    rss_line = next(line for line in info.splitlines() if line.startswith("VmRSS:"))
                    rss.append(int(rss_line.split()[1]) * 1024)
                    stat = (proc / "stat").read_text().split(") ", 1)[1].split()
                    elapsed_cpu = (int(stat[11]) + int(stat[12])) / hertz
                    cpu.append(100 * (elapsed_cpu - previous_cpu) / (stamp - previous_s))
                    previous_s, previous_cpu = stamp, elapsed_cpu
                    io = (proc / "io").read_text()
                    io_written = int(
                        next(
                            line.split()[1]
                            for line in io.splitlines()
                            if line.startswith("write_bytes:")
                        )
                    )
                except (OSError, StopIteration):
                    pass
                time.sleep(0.05)
            stdout, _ = task.communicate(timeout=3)
            if task.returncode:
                raise RuntimeError("Edge sample process exited unsuccessfully")
        finally:
            if task.poll() is None:
                task.kill()
                task.wait()
        final = json.loads(stdout)
        elapsed = time.monotonic() - began
        return {
            "profile": final["profile"],
            "source": "MOCK",
            "architecture": platform.machine(),
            "os": platform.platform(),
            "samples": samples,
            "sampling_period_s": 0.1,
            "first_database_seen_s": round(startup, 4) if startup is not None else None,
            "wall_s": round(elapsed, 3),
            "cpu_mean_pct_of_one_core": round(100 * final["process"]["cpu_s"] / elapsed, 2),
            "cpu_peak_sample_pct_of_one_core": round(max(cpu), 2) if cpu else None,
            "rss_mean_bytes": round(statistics.mean(rss)) if rss else None,
            "rss_peak_bytes": final["process"]["peak_rss_bytes"],
            "last_sampled_process_write_bytes": io_written,
            "database_bytes_after_close": (state / "edge.db").stat().st_size,
            "log_bytes_after_close": (state / "runtime.log").stat().st_size,
            "events_written": final["events_written"],
            "network": "disabled in application profile",
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("program")
    cli.add_argument("template", type=Path)
    cli.add_argument("--samples", type=int, default=40)
    args = cli.parse_args()
    if not 10 <= args.samples <= 500:
        cli.error("samples must be 10..500")
    print(json.dumps(measure(args.program, args.template, args.samples), indent=2))
