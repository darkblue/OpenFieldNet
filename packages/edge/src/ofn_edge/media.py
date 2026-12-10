"""Observe an independent media source without carrying frames on telemetry."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import Config


def inspect(config: Config) -> dict[str, Any]:
    origin = config.media
    if origin == "none":
        return {"state": "DISABLED", "source": origin}
    if origin == "synthetic":
        return {
            "state": "AVAILABLE",
            "source": "MOCK",
            "width": 640,
            "height": 360,
            "frame_rate": 15,
            "bit_rate": None,
            "capture_timestamp": None,
        }
    if origin == "recorded" and not Path(config.media_input or "").is_file():
        return {"state": "NOT_AVAILABLE", "source": origin}
    binary = shutil.which("ffprobe")
    if binary is None:
        return {"state": "NOT_AVAILABLE", "source": origin, "reason": "ffprobe_unavailable"}
    try:
        result = subprocess.run(
            [
                binary,
                "-v",
                "error",
                "-nostdin",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,width,height,avg_frame_rate,bit_rate",
                "-of",
                "json",
                "-i",
                config.media_input or "",
            ],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=3,
            check=True,
        )
        details = json.loads(result.stdout).get("streams", [])
        if details:
            stream = details[0]
            return {
                "state": "AVAILABLE",
                "source": origin,
                "width": stream.get("width"),
                "height": stream.get("height"),
                "codec": stream.get("codec_name"),
                "frame_rate": stream.get("avg_frame_rate"),
                "bit_rate": stream.get("bit_rate"),
                "capture_timestamp": None,
            }
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {"state": "NOT_AVAILABLE", "source": origin, "reason": "probe_failed"}
