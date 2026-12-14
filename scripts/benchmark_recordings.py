"""Index one hour of accelerated synthetic media and verify seekable original bytes."""

import json
import resource
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from ofn_center import recorded_media


def main():
    result = {"source": "SYNTHETIC_SOFTWARE_ONLY", "generator": "testsrc2", "clips": []}
    start = time.monotonic()
    result["ffmpeg"] = subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]
    with TemporaryDirectory() as work:
        root = Path(work)
        app = FastAPI()
        app.include_router(
            recorded_media.routes(lambda _: None, lambda _: None, lambda: root / "archive")
        )
        series = str(uuid4())
        with TestClient(app) as client:
            for part in range(2):
                path = root / f"{part}.webm"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "testsrc2=size=96x64:rate=2",
                        "-t",
                        "1800",
                        "-threads",
                        "1",
                        "-c:v",
                        "libvpx",
                        "-deadline",
                        "realtime",
                        str(path),
                    ],
                    check=True,
                )
                info = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-count_frames",
                            "-show_entries",
                            "format=duration:stream=nb_read_frames",
                            "-of",
                            "json",
                            str(path),
                        ]
                    )
                )
                duration = float(info["format"]["duration"])
                frames = int(info["streams"][0]["nb_read_frames"])
                assert duration == 1800 and frames == 3600
                raw = path.read_bytes()
                t = time.monotonic()
                r = client.post(
                    "/recordings/webm",
                    params={
                        "series": series,
                        "segment": part,
                        "duration_s": duration,
                        "device": "test",
                        "source": "ffmpeg",
                        "experiment": "software",
                        "width": 96,
                        "height": 64,
                        "frame_rate": frames / duration,
                    },
                    content=raw,
                )
                r.raise_for_status()
                item = r.json()
                assert item["sha256"] == sha256(raw).hexdigest()
                read = client.get(
                    "/recordings/" + item["id"] + "/content", headers={"Range": "bytes=-2048"}
                )
                assert read.status_code == 206 and read.content == raw[-2048:]
                result["clips"].append(
                    {
                        "sha256": item["sha256"],
                        "bytes": len(raw),
                        "duration": duration,
                        "frames": frames,
                        "range": read.status_code,
                        "import_and_range_s": time.monotonic() - t,
                    }
                )
            assert [
                m["segment"]
                for m in client.get("/recordings").json()["recordings"]
                if m.get("series") == series
            ] == [0, 1]
    result.update(
        wall_s=time.monotonic() - start,
        python_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
