"""Stable identifiers for deterministic projections of archived sources."""

import json
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

VERSION = "ground-7.7.0"


def lineage(
    digest: str, settings: dict, topic: str, epoch: int = 0, part: int = 0, version: str = VERSION
) -> dict:
    config = sha256(
        json.dumps(
            settings, sort_keys=True, default=str, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()
    series = uuid5(NAMESPACE_URL, f"ofn:{digest}:{config}:{version}:{topic}:{epoch}")
    return {
        "log_sha256": digest,
        "config_sha256": config,
        "converter": version,
        "topic": topic,
        "series_id": series,
        "epoch": epoch,
        "part": part,
        "session": uuid5(series, str(part)),
    }


def content_identity(meta: dict) -> str | None:
    if not meta.get("log_sha256"):
        return None
    values = {
        key: val for key, val in meta.items() if key not in {"session", "series_id", "videos"}
    }
    return sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()
