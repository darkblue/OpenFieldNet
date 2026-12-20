"""Bounded approach research for local metric scenarios and offline evidence."""

from dataclasses import dataclass, replace
from math import hypot, isfinite


@dataclass(frozen=True)
class State:
    position_m: tuple[float, float, float]
    velocity_m_s: tuple[float, float, float]
    at_s: float
    frame: str
    height_ref: str
    horizontal_uncertainty_m: float
    vertical_uncertainty_m: float
    origin: str
    valid: bool = True


HORIZON = 30.0
HORIZONTAL = 40.0
VERTICAL = 15.0


def evaluate(own: State, other: State, now_s: float) -> dict:
    summary = {
        "mode": own.origin,
        "horizon_s": HORIZON,
        "horizontal_threshold_m": HORIZONTAL,
        "vertical_threshold_m": VERTICAL,
    }
    if (
        own.origin not in ("SYNTHETIC", "RECORDED_OFFLINE")
        or other.origin != own.origin
        or any(
            not state.valid
            or not isfinite(state.at_s)
            or any(not -100000 <= v <= 100000 for v in state.position_m)
            or any(not -500 <= v <= 500 for v in state.velocity_m_s)
            or not 0 <= state.horizontal_uncertainty_m <= 200
            or not 0 <= state.vertical_uncertainty_m <= 100
            or not 0 <= now_s - state.at_s <= 5
            for state in (own, other)
        )
        or not own.frame
        or own.frame != other.frame
        or own.height_ref not in ("LOCAL_TEST", "WGS84_HAE")
        or own.height_ref != other.height_ref
        or abs(own.at_s - other.at_s) > 0.5
    ):
        return summary | {"result": "INSUFFICIENT_DATA"}

    relative = tuple(
        p + v * (now_s - other.at_s) - a - b * (now_s - own.at_s)
        for p, v, a, b in zip(
            other.position_m, other.velocity_m_s, own.position_m, own.velocity_m_s, strict=True
        )
    )
    x, y, z = relative
    vx, vy, vz = (b - a for a, b in zip(own.velocity_m_s, other.velocity_m_s, strict=True))
    h = HORIZONTAL + own.horizontal_uncertainty_m + other.horizontal_uncertainty_m
    v = VERTICAL + own.vertical_uncertainty_m + other.vertical_uncertainty_m
    low, high = 0.0, HORIZON
    if vz:
        crossing = sorted(((-v - z) / vz, (v - z) / vz))
        low, high = max(low, crossing[0]), min(high, crossing[1])
    elif abs(z) > v:
        high = -1
    if low > high:
        return summary | {"result": "NO_PROXIMITY_IN_WINDOW", "vertical_overlap": False}
    speed_squared = vx * vx + vy * vy
    t = min(high, max(low, -(x * vx + y * vy) / speed_squared)) if speed_squared else low
    distance = hypot(x + vx * t, y + vy * t)
    return summary | {
        "result": "PROXIMITY_IN_WINDOW" if distance <= h else "NO_PROXIMITY_IN_WINDOW",
        "horizontal_m": round(distance, 2),
        "vertical_m": round(abs(z + vz * t), 2),
        "at_offset_s": round(t, 2),
    }


REFERENCE = State((0, 0, 30), (10, 0, 0), 0, "test-enu", "LOCAL_TEST", 3, 2, "SYNTHETIC")
APPROACH = replace(REFERENCE, position_m=(200, 0, 30), velocity_m_s=(-10, 0, 0))
SCENARIOS = {
    "approach": APPROACH,
    "parallel": replace(REFERENCE, position_m=(0, 100, 30)),
    "layers": replace(APPROACH, position_m=(200, 0, 130)),
    "crossing": replace(REFERENCE, position_m=(100, -100, 30), velocity_m_s=(0, 10, 0)),
    "interrupted": replace(APPROACH, valid=False),
    "invalid_position": replace(APPROACH, position_m=(float("nan"), 0, 0)),
    "height_unknown": replace(APPROACH, height_ref="UNKNOWN"),
    "stale": replace(APPROACH, at_s=-6),
    "quality_lost": replace(APPROACH, horizontal_uncertainty_m=float("inf")),
}
