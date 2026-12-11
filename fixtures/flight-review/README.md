# Flight Review fixtures

- **clock.webm** is an eight-second 512 × 288 VP9 test pattern generated locally with FFmpeg at 15 fps. The image shows presentation seconds. The synthetic rows in demo.json use these same presentation seconds as the virtual scenario clock by construction. They contain no real observations. The runtime reads the file through authenticated HTTP with Range support.
- **px4-reclocked.tlog** contains the 60 original MAVLink wire frames from the repository's isolated PX4 SIH capture. Each frame is unchanged, with an artificial receiver timestamp at 100 ms spacing. This exercises the standard TLog parser. The new timestamps convey no measured transport timing or clock synchronization.
- The SITL integration jobs validate the Flight Review adapter using logs produced by PX4 and ArduPilot. Those logs are distinct from the paired video.

[Source wire fixture](../mavlink/README.md)
