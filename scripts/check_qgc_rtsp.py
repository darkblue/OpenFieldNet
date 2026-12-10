"""Prepare and evaluate a headless QGroundControl RTSP probe in the SIM namespace."""

import argparse
import json
import re
from pathlib import Path


def configure(folder: Path) -> None:
    secret = Path(".local/media/reader").read_text().strip()
    target = folder / "QGroundControl"
    target.mkdir(parents=True, exist_ok=True)
    (target / "QGroundControl.ini").write_text(
        "[AutoConnect]\n"
        "autoConnectUDP=false\n"
        "autoConnectPixhawk=false\n"
        "autoConnectSiKRadio=false\n"
        "autoConnectRTKGPS=false\n"
        "autoConnectLibrePilot=false\n"
        "autoConnectZeroConf=false\n"
        "[Video]\n"
        "videoSource=RTSP Video Stream\n"
        f"rtspUrl=rtsp://viewer-gateway:{secret}@127.0.0.1:8554/synthetic\n"
        "streamEnabled=true\n"
        "disableWhenDisarmed=false\n"
    )


def evaluate(log: Path) -> None:
    text = log.read_text(errors="replace")
    evidence = {
        "gcs": "QGroundControl 5.1.5",
        "source": "isolated H264 RTSP / synthetic FFmpeg",
        "streaming": "streaming changed, active: yes" in text,
        "decoding": "decoding changed, active: yes" in text,
        "resolution_verified": bool(re.search(r"New resolution:\s*640\s*x\s*360", text)),
    }
    print(json.dumps(evidence))
    if not all(evidence[key] for key in ("streaming", "decoding", "resolution_verified")):
        safe = re.sub(r"rtsp://[^\s'\"]+", "<isolated RTSP>", text)
        safe = safe.replace(Path(".local/media/reader").read_text().strip(), "<credential>")
        print("\n".join(safe.splitlines()[-25:]))
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    if args.config:
        configure(args.config)
    if args.log:
        evaluate(args.log)


if __name__ == "__main__":
    main()
