"""Bounded archive smoke benchmark. Uses temporary files and no external service."""

import argparse
import json
import platform
import resource
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from ofn_center.ground import routes


def sustained(hours: int):
    from ground_import import segments

    wall, cpu = perf_counter(), process_time()
    count = hours * 3600 * 10
    with TemporaryDirectory() as directory:
        root = Path(directory)
        data = root / "raw.jsonl"
        metadata = json.loads(Path("fixtures/flight-review/ground-a.json").read_bytes())
        for key in ("session", "observations"):
            metadata.pop(key)
        with data.open("w") as output:
            for i in range(count):
                output.write(
                    json.dumps(
                        {
                            "t": i / 10,
                            "temperature_c": 20 + (i % 25) / 10,
                            "received": i,
                            "event": "ALERT" if i % 997 == 0 else None,
                        }
                    )
                    + "\n"
                )
        start = perf_counter()
        parts = segments(data, metadata, "jsonl", root / "parts")
        measurements = {
            "stage": "7.7",
            "source": "SYNTHETIC_SOFTWARE_ONLY",
            "machine": platform.machine(),
            "python": platform.python_version(),
            "hours_of_data": hours,
            "hz": 10,
            "count": count,
            "parts": len(parts),
            "raw_bytes": data.stat().st_size,
            "conversion_s": perf_counter() - start,
        }
        app = FastAPI()
        app.include_router(routes(lambda _: None, lambda _: None, lambda: root, None))
        with TestClient(app) as client:
            start = perf_counter()
            paths = []
            for part in parts:
                raw = (root / "parts" / part["file"]).read_bytes()
                result = client.post("/ground", content=raw)
                result.raise_for_status()
                paths.append("/ground/" + result.json()["session"])
            measurements.update(
                import_s=perf_counter() - start,
                sqlite_bytes=(root / "ground.sqlite").stat().st_size,
            )
            start = perf_counter()
            url = "/ground/series/" + json.loads(raw)["series_id"]
            with ThreadPoolExecutor(2) as pool:
                for r in pool.map(
                    lambda _: client.get(url + "/samples?metric=temperature_c&offset=4998&limit=4"),
                    range(2),
                ):
                    r.raise_for_status()
                    page = r.json()
                    assert (
                        page["valid"] == count and len({row["part"] for row in page["rows"]}) == 2
                    )
            measurements.update(
                concurrent_queries_s=perf_counter() - start,
                clients=2,
                missing=count - page["count"],
            )
            start = perf_counter()
            result = client.get(url + "/archive?metric=temperature_c")
            result.raise_for_status()
            measurements.update(
                series_export_s=perf_counter() - start, series_zip_bytes=len(result.content)
            )
            start = perf_counter()
            rows = 0
            for path, part in zip(paths, parts, strict=True):
                response = client.get(
                    path + "/samples", params={"start": part["start"], "limit": 500}
                )
                response.raise_for_status()
                rows += len(response.json()["rows"])
            measurements.update(paged_rows=rows, page_total_s=perf_counter() - start)
            start = perf_counter()
            total = 0
            for path in paths:
                detail = client.get(path)
                detail.raise_for_status()
                total += detail.json()["stats"]["received"]["count"]
            assert total == count
            measurements.update(statistics_s=perf_counter() - start, analyzed=total)
            start = perf_counter()
            checksum = sha256()
            size = 0
            for path in paths:
                reply = client.get(path + "/export/evidence.zip")
                reply.raise_for_status()
                checksum.update(reply.content)
                size += len(reply.content)
            measurements.update(
                export_s=perf_counter() - start,
                zip_total_bytes=size,
                combined_sha256=checksum.hexdigest(),
            )
        db = sqlite3.connect(root / "ground.sqlite")
        measurements.update(
            check=db.execute("PRAGMA integrity_check").fetchone()[0],
            row_count=db.execute("SELECT COUNT(*) FROM samples").fetchone()[0],
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
        db.close()
        measurements.update(wall_s=perf_counter() - wall, cpu_s=process_time() - cpu)
        print(json.dumps(measurements, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, choices=(1, 4, 24))
    args = parser.parse_args()
    if args.hours:
        sustained(args.hours)
        return
    document = json.loads(Path("fixtures/flight-review/ground-a.json").read_bytes())
    # Keep missing samples and restart flags, with monotonically increasing virtual time.
    inputs = document["observations"]
    document["observations"] = [inputs[i % len(inputs)] | {"t": i} for i in range(20000)]
    raw = json.dumps(document, separators=(",", ":")).encode()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        app = FastAPI()
        app.include_router(routes(lambda _: None, lambda _: None, lambda: root, None))
        metrics = {
            "source": "SYNTHETIC_SOFTWARE_ONLY",
            "machine": platform.machine(),
            "python": platform.python_version(),
            "rows": 20000,
            "bytes": len(raw),
        }
        with TestClient(app) as client:
            path = "/ground/" + document["session"]
            for key, route in (
                ("upload", ""),
                ("overview", path),
                ("page", path + "/samples?start=18500&limit=500"),
                ("export", path + "/export/evidence.zip"),
            ):
                started = perf_counter()
                response = client.get(route) if route else client.post("/ground", content=raw)
                elapsed = perf_counter() - started
                response.raise_for_status()
                metrics[key] = {"elapsed_s": round(elapsed, 4), "bytes": len(response.content)}
                if key == "overview":
                    metrics["overview_rows"] = len(response.json()["points"])
                if key == "page":
                    assert len(response.json()["rows"]) == 500
            metrics["max_rss_linux_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            metrics["sqlite_bytes"] = (root / "ground.sqlite").stat().st_size
        print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
