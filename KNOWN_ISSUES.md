# Known issues

- The 100-node MQTT/SQLite matrix shows queue overflow under synchronized bursts. These short runs measure source-to-center reception and persisted throughput in a single cloud workspace. Repeat with controlled concurrency and PostgreSQL before setting capacity targets.
- Distributed wall clocks have no validated synchronization bound. Live network view reports center-local reception age and labels source capture age as an estimate. Live RTT, one-way delay and true packet-loss rate require active probes and independent sender counters.
- Experiment history retains the last 40 runs. The controller has one active experiment and runs on demand. It does not run multiple background experiments, allocate resources per user or cancel long virtual missions. Its exported packet trace is a bounded sample rather than a full capture.
- Optical evidence uses an HTTP test clip and authorized manual frame annotations. Recorded media catalogues, arbitrary uploads, WebRTC and control from video data are outside the current implementation.
- The terrain fixture supports synthetic and recorded local JSON rasters. GeoTIFF/CRS reprojection, nonrectangular obstacles, and 3D terrain rendering remain open. Clearance results apply only to the supplied terrain and area evidence.
- Gazebo and Webots remain possible adapters behind SimulationBackend. Their compatibility, CPU budgets and dependency/licence inventory require a separate demonstration. Default tests and services run with the Python backend.
- The cloud desktop preview currently runs the older demo. Its nested VFS storage has insufficient free space for a parallel full build. GitHub Actions verifies the default Compose setup.
