"""Create local credentials for the media profile without rotating an existing set."""

import json
import os
import secrets
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def provision_srt(target: Path) -> None:
    override = target / "server-srt.yml"
    if override.exists():
        return
    config = json.loads((target / "server.yml").read_text())
    publisher = next(
        user for user in config["authInternalUsers"] if user["user"] == "simulation-camera"
    )
    config["srt"] = True
    config["paths"]["synthetic"]["srtPublishPassphrase"] = publisher["pass"]
    with open(override, "x", opener=lambda path, flags: os.open(path, flags, 0o400)) as out:
        out.write(json.dumps(config, indent=2) + "\n")


def main() -> None:
    target = ROOT / ".local" / "media"
    if target.exists():
        if not all((target / file).is_file() for file in ("server.yml", "publish.env", "reader")):
            raise RuntimeError("Media development credentials are incomplete")
        provision_srt(target)
        return
    target.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        bundle = Path(temporary) / "media"
        bundle.mkdir(mode=0o700)
        publisher, reader = (secrets.token_urlsafe(24) for _ in range(2))
        config = {
            "logLevel": "warn",
            "api": True,
            "rtsp": True,
            "rtspTransports": ["tcp"],
            "rtmp": False,
            "hls": False,
            "srt": False,
            "webrtc": True,
            "webrtcIPsFromInterfaces": False,
            "webrtcAdditionalHosts": ["127.0.0.1"],
            "authMethod": "internal",
            "authInternalUsers": [
                {
                    "user": "simulation-camera",
                    "pass": publisher,
                    "permissions": [{"action": "publish", "path": "synthetic"}],
                },
                {
                    "user": "viewer-gateway",
                    "pass": reader,
                    "permissions": [{"action": "read", "path": "synthetic"}, {"action": "api"}],
                },
            ],
            "paths": {"synthetic": {"source": "publisher", "maxReaders": 8}},
        }
        (bundle / "server.yml").write_text(json.dumps(config, indent=2) + "\n")
        (bundle / "reader").write_text(reader + "\n")
        (bundle / "publish.env").write_text("OFN_MEDIA_PUBLISH_PASSWORD=" + publisher + "\n")
        for file in bundle.iterdir():
            file.chmod(0o444 if file.name == "reader" else 0o400)
        provision_srt(bundle)
        bundle.rename(target)


if __name__ == "__main__":
    main()
