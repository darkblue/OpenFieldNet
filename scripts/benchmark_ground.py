"""Bounded archive smoke benchmark. Uses temporary files and no external service."""

import json
import platform
import resource
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi import FastAPI
from fastapi.testclient import TestClient
from ofn_center.ground import routes


def main():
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
