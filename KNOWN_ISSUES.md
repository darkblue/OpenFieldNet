# Known issues

- A bounded batching update cleared queue overflow in short 100-node MQTT/SQLite trials at 2 and 5 Hz per device. Persistent PostgreSQL load and long-duration saturation are still unmeasured. See the [throughput report](docs/reviews/telemetry-throughput.md).
- Distributed wall clocks have no validated synchronization bound. Live network view reports center-local reception age and labels source capture age as an estimate. Live RTT, one-way delay and true packet-loss rate require active probes and independent sender counters.
- Experiment history retains the last 40 runs. The controller has one active experiment and runs on demand. It does not run multiple background experiments, allocate resources per user or cancel long virtual missions. Its exported packet trace is a bounded sample rather than a full capture.
- Optical evidence uses an HTTP test clip and authorized manual frame annotations. Recorded media catalogues, arbitrary uploads, WebRTC and control from video data are outside the current implementation.
- The terrain fixture supports synthetic and recorded local JSON rasters. GeoTIFF/CRS reprojection, nonrectangular obstacles, and 3D terrain rendering remain open. Clearance results apply only to the supplied terrain and area evidence.
- Gazebo and Webots remain possible adapters behind SimulationBackend. Their compatibility, CPU budgets and dependency/licence inventory require a separate demonstration. Default tests and services run with the Python backend.
- The cloud desktop preview currently runs the older demo. Its nested VFS storage has insufficient free space for a parallel full build. GitHub Actions verifies the default Compose setup.

- PX4 SIH exposes process health, flight logs and passive telemetry. The deterministic lab's pause, step and Ground Truth evaluation remain specific to the Python backend. SIH-specific station fusion, ULog parsing and a common scene with terrain/video evidence are pending.
- SITL accepts one fixed System 1 / Component 1 stream. Clock offsets and MAVLink signatures have no independent validation. The 10,000-frame archive and the 500 ms duplicate window are intended for short experiments. ULog volume retention still requires an explicit quota policy.
- The GCS link is a send-only stream. Features that require bidirectional parameter or mission exchange are outside the compatibility scope.

- Zenoh is an isolated research transport. Persistent query storage, production routing and expanded multi-node Zenoh deployments remain pending.
- Cloud HTTP-only previews need a separate ICE path. Capture-to-display delay, QGroundControl RTSP video, Mission Planner, SRT/HLS playback and ARM64 media performance remain unverified. RTSP H.264 has an internal FFprobe acceptance test.
