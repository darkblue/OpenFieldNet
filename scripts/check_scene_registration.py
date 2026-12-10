"""Numerical acceptance for the synthetic offline scene reference."""

import json
from math import dist
from pathlib import Path

from ofn_mavlink.registration import SceneReference, coordinates, model_direction_enu

MANIFEST = Path("configs/scenes/phase51-reference.json")
DATUM = "WGS84_ELLIPSOID"


def main() -> None:
    scene = SceneReference.model_validate_json(MANIFEST.read_bytes())

    def convert(point, source, target, datum=DATUM):
        return coordinates(scene, point, source, target, datum)

    ned = (20.0, 10.0, -5.0)
    enu = convert(ned, "NED", "ENU")["coordinates"]
    wgs84 = convert(ned, "NED", "WGS84")["coordinates"]
    ecef = convert(wgs84, "WGS84", "ECEF")["coordinates"]
    mercator = convert(wgs84, "WGS84", "EPSG:3857")["coordinates"]
    recovered = convert(ecef, "ECEF", "NED")["coordinates"]
    recovered_map = convert(mercator, "EPSG:3857", "NED")["coordinates"]
    anchor = convert((0.0, 0.0, 0.0), "ENU", "WGS84")["coordinates"]
    heading = model_direction_enu((1.0, 0.0, 0.0), (0.0, 0.0, 90.0))
    assert dist(enu, (10.0, 20.0, 5.0)) < 1e-6
    assert dist(anchor, (0.0, 0.0, 25.0)) < 1e-6
    assert abs(wgs84[2] - 30.00004) < 1e-4
    assert dist(recovered, ned) < 1e-5
    assert dist(recovered_map, ned) < 1e-5
    assert dist(heading, (1.0, 0.0, 0.0)) < 1e-10
    assert convert(ned, "NED", "WGS84", "ORTHOMETRIC")["status"] == "unregistered"
    assert convert(ned, "NED", "WGS84", None)["status"] == "unregistered"
    assert convert(ned, "GAZEBO_ENU", "ENU")["reason"] == "gazebo_transform_missing"
    print(
        json.dumps(
            {
                "scene": scene.scene_id,
                "ned_m": ned,
                "enu_m": enu,
                "wgs84": wgs84,
                "model_forward_enu": heading,
                "ecef_round_trip_error_m": dist(recovered, ned),
                "map_round_trip_error_m": dist(recovered_map, ned),
                "unknown_or_unmatched_datum": "unregistered",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
