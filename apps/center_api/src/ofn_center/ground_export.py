"""Bounded historical reference files. Radio metrics stay in separate tables."""

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from hashlib import sha256
from itertools import groupby
from xml.etree import ElementTree as ET

from .ground_analysis import GROUPS


def encoded(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()


def table(rows: list[dict]) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(dict.fromkeys(key for r in rows for key in r)))
    writer.writeheader()

    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    writer.writerows({k: safe(v) for k, v in row.items()} for row in rows)
    return output.getvalue().encode("utf-8-sig")


def packed(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


def reference(meta: dict, points: list[dict]) -> dict[str, bytes]:
    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    gpx = ET.Element(
        "gpx", version="1.1", creator="OpenFieldNet", xmlns="http://www.topografix.com/GPX/1/1"
    )
    trk = ET.SubElement(gpx, "trk")
    ref = meta["altitude_reference"]
    datum = meta["vertical_datum"]
    label = f"Historical WGS84 · altitude m {ref} / {datum}"
    ET.SubElement(doc, "description").text = label
    ET.SubElement(trk, "desc").text = label
    features: list[dict] = []
    for _, group in groupby(points, key=lambda p: p["segment"]):
        segment = None
        coords = []
        for p in group:
            props = {
                key: p.get(key)
                for key in ("t", "timestamp", "ground_mps", "altitude_m", "valid", "event", "note")
            }
            props.update(altitude_reference=ref, vertical_datum=datum)
            geometry = None
            if p.get("valid") is True:
                xy = [p["lon"], p["lat"]]
                coords.append(xy)
                geometry = {"type": "Point", "coordinates": xy}
                if segment is None:
                    segment = ET.SubElement(trk, "trkseg")
                marker = ET.SubElement(segment, "trkpt", lat=str(xy[1]), lon=str(xy[0]))
                alt = p.get("altitude_m")
                if alt is not None and ref == "MSL":
                    ET.SubElement(marker, "ele").text = str(alt)
                if meta["basis"] == "utc":
                    ET.SubElement(marker, "time").text = datetime.fromtimestamp(
                        p["t"], UTC
                    ).isoformat()
                placemark = ET.SubElement(doc, "Placemark")
                ET.SubElement(placemark, "name").text = (
                    p.get("note") or p.get("event") or str(p["t"])
                )
                ET.SubElement(placemark, "description").text = encoded(props).decode()
                pt = ET.SubElement(placemark, "Point")
                if ref == "MSL" and alt is not None:
                    ET.SubElement(pt, "altitudeMode").text = "absolute"
                    ET.SubElement(pt, "coordinates").text = f"{xy[0]},{xy[1]},{alt}"
                else:
                    ET.SubElement(pt, "coordinates").text = f"{xy[0]},{xy[1]}"
            features.append({"type": "Feature", "geometry": geometry, "properties": props})
        if len(coords) >= 2:
            line = ET.SubElement(ET.SubElement(doc, "Placemark"), "LineString")
            ET.SubElement(line, "coordinates").text = " ".join(f"{x},{y}" for x, y in coords)
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "properties": {"reference": label},
                }
            )
    return {
        "trajectory.geojson": encoded(
            {"type": "FeatureCollection", "schema_version": 1, "features": features}
        ),
        "trajectory.gpx": ET.tostring(gpx, encoding="utf-8", xml_declaration=True),
        "trajectory.kml": ET.tostring(kml, encoding="utf-8", xml_declaration=True),
    }


def summary_rows(meta: dict, analysis: dict) -> list[dict]:
    identity = {
        name: meta.get(name)
        for name in (
            "log_sha256",
            "config_sha256",
            "converter",
            "series_id",
            "part",
            "epoch",
            "topic",
            "kind",
            "evidence_scope",
            "basis",
            "experiment",
            "session",
            "hardware",
            "source",
            "environment",
            "firmware",
            "observation_height_m",
            "band",
            "gnss_id",
            "receiver_id",
            "receiver_protocol",
            "receiver_unit",
            "network_unit",
            "network_interface",
            "transport",
            "altitude_reference",
            "vertical_datum",
            "started_at",
            "build_id",
        )
    }
    return [identity | {"metric": name} | values for name, values in analysis["stats"].items()]


def export_files(
    meta: dict, analysis: dict, digest: str, only: str | None = None
) -> dict[str, bytes]:
    points = analysis["points"]
    files = {}
    if only is None or only.startswith("trajectory."):
        files = reference(meta, points)
        if only in (None, "trajectory.kmz"):
            files["trajectory.kmz"] = packed({"doc.kml": files["trajectory.kml"]})
        if only:
            return files
    files["statistics.json"] = encoded({k: v for k, v in analysis.items() if k != "points"})
    files["source-index.json"] = encoded(
        {
            k: meta.get(k)
            for k in (
                "log_sha256",
                "config_sha256",
                "converter",
                "evidence_files",
                "series_id",
                "epoch",
                "part",
                "topic",
                "original_session",
            )
        }
    )
    files["clock-evidence.json"] = encoded(
        [
            {
                k: p.get(k)
                for k in (
                    "t",
                    "timestamp",
                    "clock",
                    "reference",
                    "time_unix_usec",
                    "time_boot_ms",
                    "source_time_us",
                    "time_gps_ms",
                    "gps_week",
                )
            }
            for p in points
            if any(
                p.get(k) is not None
                for k in (
                    "clock",
                    "reference",
                    "time_unix_usec",
                    "time_boot_ms",
                    "source_time_us",
                    "time_gps_ms",
                    "gps_week",
                )
            )
        ]
    )
    files["experiment.json"] = encoded(meta)
    files["hardware.json"] = encoded(
        {
            k: meta.get(k)
            for k in (
                "hardware",
                "mounting",
                "firmware",
                "observation_height_m",
                "gnss_id",
                "receiver_id",
                "network_interface",
            )
        }
    )
    files["events.json"] = encoded(
        [{k: p.get(k) for k in ("t", "timestamp", "flags", "note")} for p in points if p["flags"]]
    )
    files["time-anchors.json"] = encoded(meta["anchors"])
    files["video-index.json"] = encoded(meta["videos"])
    files["export-metadata.json"] = encoded(
        {
            "schema_version": 2,
            "altitude_reference": meta["altitude_reference"],
            "vertical_datum": meta["vertical_datum"],
            "missing": "null or empty, never inferred as zero",
            "crs": "EPSG:4326",
            "basis": meta["basis"],
            "start": points[0]["t"],
            "end": points[-1]["t"],
            "mode": "REPLAY",
        }
    )
    files["navigation-summary.csv"] = table(summary_rows(meta, analysis))
    for name, group in (
        ("gnss-diagnostics", "gnss"),
        ("receiver-diagnostics", "receiver"),
        ("communication-statistics", "network"),
        ("resource-statistics", "resources"),
        ("motion", "navigation"),
    ):
        if only and name + ".csv" != only:
            continue
        context = {
            k: meta.get(k)
            for k in (
                "session",
                "experiment",
                "altitude_reference",
                "vertical_datum",
                "receiver_protocol",
                "kind",
                "evidence_scope",
                "source",
                "basis",
                "band",
                "gnss_id",
                "receiver_id",
                "receiver_unit",
                "network_unit",
                "transport",
                "network_interface",
            )
        }
        files[name + ".csv"] = table(
            [context | {k: p.get(k) for k in ["t", "timestamp", *GROUPS[group]]} for p in points]
        )
    if only:
        return files
    files["manifest.json"] = encoded(
        {
            "experiment": meta["experiment"],
            "session": meta["session"],
            "original_sha256": digest,
            "files": sorted(files),
            "scope": "historical-reference",
        }
    )
    files["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in files.items()
    ).encode()
    return files
