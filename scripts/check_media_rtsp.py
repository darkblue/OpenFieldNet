"""Check permissions and codec on the media profile's internal RTSP listener."""

import json
import os
import subprocess
import time
from pathlib import Path

COMPOSE = [
    "docker",
    "compose",
    "-f",
    "compose.yaml",
    "-f",
    "compose.media.yaml",
    "--profile",
    "media",
]


def probe(credential: str = "") -> subprocess.CompletedProcess:
    command = (
        "exec ffprobe -v error -rtsp_transport tcp -show_entries stream=codec_name,width,height "
        '-of json "$OFN_RTSP_URL"'
    )
    return subprocess.run(
        [*COMPOSE, "exec", "-T", "-e", "OFN_RTSP_URL", "media-source", "/bin/sh", "-ec", command],
        env=os.environ | {"OFN_RTSP_URL": f"rtsp://{credential}media-server:8554/synthetic"},
        capture_output=True,
        check=False,
        timeout=10,
    )


def main() -> None:
    secret = Path(".local/media/reader").read_text().strip()
    for _ in range(6):
        result = probe(f"viewer-gateway:{secret}@")
        if result.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("Authenticated internal RTSP probe failed")
    video = json.loads(result.stdout)["streams"][0]
    assert video == {"codec_name": "h264", "width": 640, "height": 360}
    unauthenticated = probe()
    assert unauthenticated.returncode and b"401" in unauthenticated.stderr
    print(json.dumps({"rtsp": video, "unauthenticated": "401"}))


if __name__ == "__main__":
    main()
