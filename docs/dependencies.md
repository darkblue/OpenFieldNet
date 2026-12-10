# Dependency inventory

Versions and declared licenses from Python distribution metadata and the npm lockfile. Python includes development tools. The browser table covers production dependencies. The lockfiles also record build and test inputs. Review base images and bundled native libraries before redistributing binaries.

## Python

|Distribution|Version|Declared license|
|---|---|---|
|alembic|1.20.1|MIT|
|annotated-doc|0.0.7|MIT|
|annotated-types|0.8.0|MIT|
|anyio|4.16.0|MIT|
|certifi|2026.11.20|Mozilla Public License 2.0 (MPL 2.0)|
|click|8.5.1|BSD-3-Clause|
|fastapi|0.166.0|MIT|
|greenlet|3.5.6|MIT AND PSF-2.0|
|h11|0.16.0|MIT License|
|httpcore|1.0.9|BSD-3-Clause|
|httptools|0.9.0|MIT|
|httpx|0.29.0|BSD-3-Clause|
|idna|3.21|BSD-3-Clause|
|iniconfig|2.3.1|MIT|
|librt|0.17.0|MIT|
|Mako|1.4.3|MIT|
|MarkupSafe|3.0.4|BSD-3-Clause|
|mypy|1.20.2|MIT|
|mypy_extensions|1.2.0|MIT|
|opentelemetry-api|1.46.1|Apache-2.0|
|packaging|26.4|Apache-2.0 OR BSD-2-Clause|
|paho-mqtt|2.2.0|EPL-2.0 OR BSD-3-Clause|
|pathspec|1.1.1|Mozilla Public License 2.0 (MPL 2.0)|
|pluggy|1.7.0|MIT License|
|prometheus_client|0.26.0|Apache-2.0 AND BSD-2-Clause|
|psycopg|3.3.10|LGPL-3.0-only|
|psycopg-binary|3.3.10|LGPL-3.0-only|
|pydantic|2.14.4|MIT|
|pydantic_core|2.50.5|MIT|
|Pygments|2.21.0|BSD-2-Clause|
|pytest|9.2.0|MIT|
|pytest-asyncio|1.5.0|Apache-2.0|
|python-dotenv|1.2.4|BSD-3-Clause|
|PyYAML|6.0.4|MIT License|
|ruff|0.17.6|MIT|
|SQLAlchemy|2.0.59|MIT|
|starlette|1.10.0|BSD-3-Clause|
|typing-inspection|0.4.5|MIT|
|typing_extensions|4.16.0|PSF-2.0|
|uvicorn|0.56.0|BSD-3-Clause|
|uvloop|0.24.0|Apache Software License, MIT License|
|watchfiles|1.3.0|MIT License|
|websockets|17.4|BSD-3-Clause|

## Browser runtime

|Package path|Version|Declared license|
|---|---|---|
|@mapbox/jsonlint-lines-primitives|2.0.3|MIT|
|@mapbox/point-geometry|1.1.0|ISC|
|@mapbox/tiny-sdf|2.3.0|BSD-2-Clause|
|@mapbox/unitbezier|0.0.1|BSD-2-Clause|
|@mapbox/vector-tile|2.0.5|BSD-3-Clause|
|@mapbox/whoots-js|3.1.0|ISC|
|@maplibre/geojson-vt|6.3.3|ISC|
|@maplibre/maplibre-gl-style-spec|24.10.0|ISC|
|@maplibre/maplibre-gl-style-spec/node_modules/@mapbox/unitbezier|1.0.0|BSD-2-Clause|
|@maplibre/mlt|1.4.0|(MIT OR Apache-2.0)|
|@maplibre/vt-pbf|4.3.3|MIT|
|@maplibre/vt-pbf/node_modules/pbf|5.2.1|BSD-3-Clause|
|@types/geojson|7946.0.16|MIT|
|earcut|3.2.4|ISC|
|gl-matrix|3.4.4|MIT|
|json-stringify-pretty-compact|4.0.0|MIT|
|kdbush|4.1.0|ISC|
|maplibre-gl|5.24.1|BSD-3-Clause|
|minimist|1.2.8|MIT|
|murmurhash-js|1.0.0|MIT|
|pbf|4.0.2|BSD-3-Clause|
|potpack|2.1.0|ISC|
|protocol-buffers-schema|3.6.1|MIT|
|quickselect|3.0.0|ISC|
|react|19.3.1|MIT|
|react-dom|19.3.1|MIT|
|resolve-protobuf-schema|2.1.0|MIT|
|scheduler|0.28.0|MIT|
|tinyqueue|3.0.0|ISC|

## Phase 04 additions

| Component | Pinned version | Declared license and boundary |
| --- | --- | --- |
| pymavlink | 2.4.50 | LGPLv3 in Python distribution metadata. Loaded as an unmodified library with Linux CPython 3.12 wheels for AMD64 and ARM64. |
| lxml | 6.2.1 | BSD-3-Clause in installed Python metadata. |
| fastcrc | 0.5.0 | MIT in the upstream repository. |
| PX4 Autopilot | v1.16.0 (`6ea3539157ca358c70a515878b77077af7d4611d`) | BSD-3-Clause. Built as a separate SIH process. Third-party submodules retain their respective notices. |
| MAVProxy | 1.8.75 | GPLv3 in Python distribution metadata. External GCS client used in integration CI. |
| QGroundControl | 5.1.5 | Apache-2.0 / GPLv3 per upstream project license, with third-party notices. External release AppImage used for compatibility verification. |

[Pymavlink release](https://pypi.org/project/pymavlink/2.4.50/) · [Fastcrc](https://github.com/overcat/fastcrc) · [PX4 license](https://github.com/PX4/PX4-Autopilot/blob/v1.16.0/LICENSE) · [MAVProxy release](https://pypi.org/project/MAVProxy/1.8.75/) · [QGroundControl license](https://github.com/mavlink/qgroundcontrol/blob/v5.1.5/LICENSE-APACHE)

## Phase 05 additions

| Component | Version | License and use |
| --- | --- | --- |
| Eclipse Zenoh / Python SDK | 1.10.2 | EPL-2.0 / Apache-2.0. Optional abi3 wheel and private OCI router. |
| MediaMTX | 1.22.1 | MIT. Pinned AMD64/ARM64 media server images. |
| FFmpeg and libx264 | bundled in MediaMTX 1.22.1-ffmpeg | Independent H.264 process. FFmpeg terms depend on build features; libx264 is GPL or commercial. Retain the upstream image's notices for distribution. |
| GStreamer | evaluated for a follow-up | External multimedia framework, core LGPL. Plugin and codec licenses depend on the installation. |

[Eclipse Zenoh](https://github.com/eclipse-zenoh/zenoh-python/tree/1.10.2) · [MediaMTX](https://github.com/bluenviron/mediamtx/tree/v1.22.1) · [FFmpeg legal](https://ffmpeg.org/legal.html) · [GStreamer licensing](https://gstreamer.freedesktop.org/documentation/frequently-asked-questions/licensing.html)

The optional format benchmark uses protobuf 7.37.0 (BSD-3-Clause) and a typed attitude descriptor. Core and media deployments do not install this benchmark extra.

## Phase 5.1 additions

| Component | Version | License and distribution |
| --- | --- | --- |
| ArduCopter SITL | 4.6.3 official AMD64 executable | GPL-3.0. Optional independently run upstream component. The Dockerfile downloads a pinned binary. The upstream source and binary are referenced in the architecture documentation. Review GPL corresponding-source duties before distributing this image. |
| Mission Planner | Windows version to be recorded at acceptance | GPL-3.0. External client; test and compatibility documentation only. |
| pyulog | 1.4.0 | BSD-3-Clause. Optional Python parser with NumPy. |
| NumPy | 2.5.5 | BSD-3-Clause plus bundled component notices. Resolved in the lock for the review extra. |
| pyproj / PROJ | pyproj 3.8.0 | MIT wrapper and MIT-family upstream PROJ notices. Wheel includes compiled components and coordinate database terms. Keep bundled notices if redistributing. |
| Gazebo Sim | version undecided | Apache-2.0 upstream core; remaining plugins and assets require separate review before packaging. |

[ArduCopter executable](https://firmware.ardupilot.org/Copter/stable-4.6.3/SITL_x86_64_linux_gnu/) · [Corresponding upstream tag](https://github.com/ArduPilot/ardupilot/tree/Copter-4.6.3) · [Mission Planner license](https://github.com/ArduPilot/MissionPlanner) · [pyulog](https://github.com/PX4/pyulog) · [PROJ](https://proj.org/en/stable/about.html)

## Phase 06 edge distribution

The minimal ofn-edge wheel uses Python 3.12 and its standard library only. It includes the Apache-2.0 LICENSE and NOTICE; CPython uses the PSF license and SQLite is public domain. Network, integrity and station profiles reuse the locked Paho MQTT, Pydantic and pymavlink dependency trees already described above. The optional Zenoh SDK is in the ARM64 wheelhouse, without a mandatory dependency for Lite. FFprobe, GStreamer and MediaMTX are separate components. The license of a deployed multimedia build depends on its enabled codecs and plugins. pyserial, psutil and pyudev are not installed in the Phase 06 runtime.

## Phase 7.1 hardware readiness

No new edge run-time wheel dependencies are required. GGA parsing uses the Python standard library and V4L2 diagnostics use Linux read-only enumeration. The optional ARM64 bundle retains the Phase 06 dependency lock and separate media tools. The staging manifest lists the exact resolved wheels and digests. Review upstream license and corresponding-source obligations before redistributing any release outside the existing staging workflow.
