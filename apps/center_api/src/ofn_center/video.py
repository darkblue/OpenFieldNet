"""Clock alignment for independent synthetic video and telemetry timelines."""

from datetime import datetime


def correlate(frame_at: datetime, telemetry_at: datetime, now: datetime) -> dict:
    skew = (frame_at - telemetry_at).total_seconds()
    age = (now - frame_at).total_seconds()
    return {
        "frame_at": frame_at,
        "telemetry_at": telemetry_at,
        "offset_s": round(skew, 3),
        "frame_age_s": round(age, 3),
        "state": "STALE" if age > 5 else ("MISALIGNED" if abs(skew) > 1 else "ALIGNED"),
        "source": "synthetic_video",
    }
