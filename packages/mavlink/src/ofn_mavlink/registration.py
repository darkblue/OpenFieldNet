"""Reference-frame registry for replay and offline simulation visualization."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FrameName = Literal[
    "WGS84", "ECEF", "ENU", "NED", "GAZEBO_ENU", "DEVICE_FRD", "MODEL_FLU", "EPSG:3857"
]


class SceneReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    scene_id: str
    version: int = Field(ge=1)
    longitude_deg: float = Field(ge=-180, le=180)
    latitude_deg: float = Field(ge=-89, le=89)
    elevation_m: float
    vertical_datum: Literal["WGS84_ELLIPSOID", "ORTHOMETRIC", "UNKNOWN"]
    horizontal_crs: Literal["EPSG:4326"] = "EPSG:4326"
    linear_unit: Literal["m"] = "m"
    gazebo_aligned_to_enu: bool = False
    model_forward: Literal["+X"] = "+X"
    model_axes: Literal["FLU"] = "FLU"
    source: str


def coordinates(
    reference: SceneReference,
    point: tuple[float, float, float],
    source: FrameName,
    target: FrameName,
    vertical_datum: str | None,
) -> dict:
    if reference.vertical_datum != "WGS84_ELLIPSOID" or vertical_datum != reference.vertical_datum:
        return {"status": "unregistered", "reason": "unverified_or_different_vertical_datum"}
    if "GAZEBO_ENU" in (source, target) and not reference.gazebo_aligned_to_enu:
        return {"status": "unregistered", "reason": "gazebo_transform_missing"}
    if {source, target} & {"DEVICE_FRD", "MODEL_FLU"}:
        return {"status": "unregistered", "reason": "device_pose_required"}
    from pyproj import Transformer
    from pyproj.exceptions import ProjError

    lng, lat, h = reference.longitude_deg, reference.latitude_deg, reference.elevation_m
    geocentric = Transformer.from_crs("EPSG:4979", "EPSG:4978", always_xy=True)
    mercator = Transformer.from_crs("EPSG:4979", "EPSG:3857", always_xy=True)
    local = Transformer.from_pipeline(
        f"+proj=topocentric +ellps=WGS84 +lon_0={lng} +lat_0={lat} +h_0={h}"
    )
    try:
        if source == "WGS84":
            ecef = geocentric.transform(*point, errcheck=True)
        elif source == "EPSG:3857":
            ecef = geocentric.transform(
                *mercator.transform(*point, direction="INVERSE", errcheck=True), errcheck=True
            )
        elif source == "ECEF":
            ecef = point
        else:
            e, n, u = point if source != "NED" else (point[1], point[0], -point[2])
            ecef = local.transform(e, n, u, direction="INVERSE", errcheck=True)
        if target == "WGS84":
            result = geocentric.transform(*ecef, direction="INVERSE", errcheck=True)
        elif target == "EPSG:3857":
            geo = geocentric.transform(*ecef, direction="INVERSE", errcheck=True)
            lon, lat, alt = geo
            result = mercator.transform(lon, lat, alt, errcheck=True)
        elif target == "ECEF":
            result = ecef
        else:
            e, n, u = local.transform(*ecef, errcheck=True)
            result = (n, e, -u) if target == "NED" else (e, n, u)
    except (ValueError, ProjError):
        return {"status": "unregistered", "reason": "invalid_coordinate"}
    return {"status": "registered", "coordinates": result, "target": target, "mode": "REPLAY"}


def body_axes_for_model(frd: tuple[float, float, float]) -> tuple[float, float, float]:
    """Map a forward/right/down direction onto the scene model's FLU axes."""
    return frd[0], -frd[1], -frd[2]


def model_direction_enu(
    vector_flu: tuple[float, float, float], roll_pitch_yaw_deg: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Apply explicit aerospace body-to-NED Euler rotation to a model direction."""
    from math import cos, radians, sin

    roll, pitch, yaw = (radians(value) for value in roll_pitch_yaw_deg)
    x, y, z = body_axes_for_model(vector_flu)
    y, z = cos(roll) * y - sin(roll) * z, sin(roll) * y + cos(roll) * z
    x, z = cos(pitch) * x + sin(pitch) * z, -sin(pitch) * x + cos(pitch) * z
    north, east = cos(yaw) * x - sin(yaw) * y, sin(yaw) * x + cos(yaw) * y
    return east, north, -z
