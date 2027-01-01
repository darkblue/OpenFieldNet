# Known issues

## Phase 8.4

- Physical Bluetooth reception, board capabilities, boot before SSH, endurance and power interruption are NOT_RUN. Linux HCI monitor needs independently managed receive activity and permissions.
- Wi-Fi Beacon/NAN ingestion and BLE extended fragmentation are unsupported. No raw Bluetooth advertisements or operator fields are retained. Aircraft location summaries require explicit opt-in.

## Phase 8.3

- Physical UART/USB, pre-login recording, SD/SSD endurance, actual power interruption, and 24/72-hour runs remain NOT_RUN. Software durability observations cannot establish a hardware loss bound.
- Central import accepts managed sealed session ZIPs up to 512 MiB. Direct raw protocol files, legacy logs and geospatial formats retain protocol-specific and existing review workflows. Full binary export is whole-session. Media and legacy series stores retain independent lifecycles.
- Center automatic cleanup currently covers managed archive ZIPs and sampled observations. Cross-node identities require a maintainer allocation. Independent clock evidence is required to synchronize hosts.

## Phase 8.2

Physical UART/USB, 24/72-hour runs, unattended boot and power loss remain NOT_RUN. Center archive stores samples and references. Full streams and raw files remain local. Reliable cross-host alignment is unavailable. Raw Inspector bounds one segment at 64 MiB and cannot show a frame crossing segments.

## Phase 8.1

Physical UART rate, USB bridges, receiver combinations, boot and 24/72-hour acceptance require Raspberry Pi evidence. PTY timing is synthetic. Device identifiers without unique serial numbers can match replacements. Advisory device locks require cooperation. Reports of low disk omit bytes never read from the kernel. The combined plot requires a same-host same-boot monotonic overlap. Cross-host precision and hard-power-loss durability remain unverified.

## Phase 8.0.1

Unsigned candidates. Preview.1 lacks the integrated GNSS feature set. A rollback to a pre-GNSS wheel can leave the optional service without an executable. Keep it disabled on that build. User-manager startup, linger, receiver identity, disconnect, sustained recording and hard power loss on Raspberry Pi remain NOT_RUN. A PTY cannot validate USB or SD-card durability.

## Phase 8.0 GNSS

One cloud PTY run exceeded the one-second raw durability target. See [evidence](docs/benchmarks/phase-08/). No Pi, power-cut, USB reconnect, linger, PPS or endurance qualification yet. Keep the periodic serial reader off this tty. Interrupted unsealed bytes have no pre-crash checksum. Browser review uses local historical pages only.
0.8.0 is an unsigned maintenance candidate. Physical 24/72-hour acceptance and real board service handover remain NOT_RUN. Keep space for per-release verification material and SQLite snapshots. Stop unmanaged writers before [normalization](docs/deployment/edge-legacy-migration.zh-CN.md).

0.7.9 candidates are unsigned. Board acceptance, real systemd startup, SSH persistence and power-loss recovery remain NOT_RUN. Only same-user visible processes and managed bindings are detectable. Never schedule updates during collection. See [operator guide](docs/deployment/edge-install-quickstart.zh-CN.md).

## Phase 7.8

- No production signing key or authorized stable release. Offline health uses a disposable runtime. Maintenance never restarts live services. Protect experiments manually, verify real service health after restart and retain evidence. Interrupted downloads retry without resuming. External manifests and media require separate backup.

## Edge 0.7.7 candidate

- UNSIGNED. Verify the trusted build run and artifact hashes. Legacy processes without inventory and snapshots collected before a switch cannot prove the current build. Restart and deployment remain manual. No physical upgrade has been verified.

## Phase 7.7

- No physical results submitted. Raspberry Pi, LAN, Xbox 1708, camera, clock accuracy, third-party desktop applications and endurance checks remain NOT_RUN. Only synthetic media ran in CI.
- Ground Test Monitor requires a Chromium secure context and operator-granted local files. Mounted file caching can delay updates. Growth indicates writes only. Viewer OSD is local. ICE is loopback by default. A manually selected stream, station or JSONL association needs operator verification.
- One immutable report per experiment, role and kind. Original files stay with the operator. No independent signatures. Legacy unbounded-tail series cannot certify completeness. Only compatible timed volumes can auto-switch. Large exports need temporary space and client memory. Media uploads are declared, individually selected segments.
- Keep a separate original recorder for continuous high-rate inputs. The polling loop counts missed slots and may block on device or filesystem calls. Protect the entire working directory after abnormal termination.

## Phase 7.6

- Existing v1 sessions remain immutable. Review pre-7.6 duplicates manually. A derived index is written on new inserts. Part boundaries require manual selection and independent export. Batch uploads can partially succeed.
- Limits are 256 volumes and 512 MiB total raw GroundRun bytes. Indexed storage needs more space. The separate 16-file log archive and parser sampling limits remain. No automatic retention, Parquet store or multi-volume streaming ZIP.
- Recorder ZIPs are for custody. Convert a verified directory on Linux. A single poll reads at most 4,096 serial bytes. High-rate completeness, camera continuity and three-board operation need physical evidence.
- Clock state is self-reported. Linux service diagnostics may be unavailable. Midnight detection is heuristic and leap events are separate. No independent NTP/PTP/PPS accuracy test, automatic leap-table conversion or automatic alignment by experiment.
- Native candidate packages are UNSIGNED. Real peripherals, Windows historical GUI compatibility and physical endurance remain unverified. See [Phase 7.6](docs/reviews/phase-07-6-review.md).

## Phase 7.5 ground mobility extension

- Ground Review is opt-in. At the 7.5 baseline, up to 32 immutable sessions, 20,000 observations or 8 MiB per upload and six sessions per comparison. Retained event boundaries can exceed the nominal 500-point overview. Large exports use process memory.
- In 7.5 a log projection reads one supported geographical topic from the existing parser. It may be sampled. GGA lacks a date. Imported sessions do not infer cross-device clock mappings. Missing positions remain off-map.
- Plan overlays cover simple global reference items. Actual KML, KMZ and GPX viewing in Mission Planner and QGroundControl and all vehicle observations remain unverified. See the [acceptance matrix](docs/reviews/phase-07-5-ground-review.md).
- Retained files may contain precise locations. Review source text and remove private information before import or distribution. Automatic schema checks cannot identify every sensitive label.

## Phase 7.5

Phase 7.5 physical LAN, 24/72-hour workloads, actual USB camera, Xbox 1708, and Mission Planner GUI remain pending the associated reports. The recorded TCP connection sample is a transport diagnostic. Protocol RTT, one-way latency, and physical network loss rate remain unknown.

- A bounded batching update cleared queue overflow in short 100-node MQTT/SQLite trials at 2 and 5 Hz per device. Persistent PostgreSQL load and long-duration saturation are still unmeasured. See the [throughput report](docs/reviews/telemetry-throughput.md).
- Distributed wall clocks have no validated synchronization bound. Live network view reports center-local reception age and labels source capture age as an estimate. Live RTT, one-way delay and true packet-loss rate require active probes and independent sender counters.
- Experiment history retains the last 40 runs. The controller has one active experiment and runs on demand. It does not run multiple background experiments, allocate resources per user or cancel long virtual missions. Its exported packet trace is a bounded sample rather than a full capture.
- The optional MediaMTX profile serves synthetic WebRTC, RTSP and SRT alongside authorized manual frame annotations. A recorded media catalogue and continuous cross-log media playback remain open.
- The terrain fixture supports synthetic and recorded local JSON rasters. GeoTIFF/CRS reprojection, nonrectangular obstacles, and 3D terrain rendering remain open. Clearance results apply only to the supplied terrain and area evidence.
- Gazebo and Webots remain possible adapters behind SimulationBackend. Their compatibility, CPU budgets and dependency/licence inventory require a separate demonstration. Default tests and services run with the Python backend.
- The cloud desktop preview currently runs the older demo. Its nested VFS storage has insufficient free space for a parallel full build. GitHub Actions verifies the default Compose setup.

- PX4 SIH exposes process health, flight logs and passive telemetry. The deterministic lab's pause, step and Ground Truth evaluation remain specific to the Python backend. The initial three independent reception journals subscribe to ArduCopter. PX4 station subscriptions and a common registered scene with terrain and video evidence remain open.
- Each SITL source accepts one fixed System 1 / Component 1 stream. Clock offsets and MAVLink signatures have no independent validation. The 10,000-frame archive and the 500 ms duplicate window are intended for short experiments. ULog volume retention still requires an explicit quota policy.
- The GCS link is a send-only stream. Features that require bidirectional parameter or mission exchange are outside the compatibility scope.

- Zenoh is an isolated research transport. Persistent query storage, production routing and expanded multi-node Zenoh deployments remain pending.
- Cloud HTTP-only previews need a separate ICE path. Capture-to-display delay, Mission Planner, HLS playback and ARM64 media performance remain unverified. RTSP H.264 has internal FFprobe and QGroundControl 5.1.5 decoding evidence.

- Mission Planner Windows discovery, graphical telemetry, log replay and video remain unverified. MAVProxy automated evidence covers the passive protocol path only.
- Flight review is bounded to 16 files with 8 MiB per file. ULog series are sampled, large-log workflows and native event taxonomy remain open, and time maps require explicit anchors.
- ArduCopter SITL uses an AMD64 upstream executable. Coordinate registration verifies a synthetic frame and known pose axes. Gazebo, terrain meshes and vertical transformations need separately registered data.

- Phase 5.2 controls run through the trusted development host CLI. The Dashboard reads current and historical topology. Independent observation and backhaul sessions can share the same private broker. Separate physical paths and long station workloads still need evaluation.
- Zenoh Liveliness has a separate experimental namespace. ArduCopter enrollment, topology projection and durable recovery use MQTT. Production credential rotation and multi-instance membership writes remain open.
- A station that lost its local identity database needs a new identity or explicit recovery. Older generations can be rejected to prevent stale state rollback.

- Phase 06 evidence covers native cloud Linux runners, mock devices and a pseudo-terminal. Physical board behavior, drivers, power draw, hardware codecs and RF behavior remain unverified.
- MQTT history requires a certificate and the optional archive profile. Zenoh remains available to the transport lab. Mission Planner Windows remains on the manual acceptance path.
- Recorded/RTSP probes require optional external media tools. Cross-source capture clocks and camera workload tests remain open. Signed release distribution and fleet rollout are follow-up items.

- Phase 7.2 验收保留真实 Raspberry Pi 的安装、systemd／Docker、USB 与 UVC 驱动、功耗、SSD、实际媒体性能与 24／72 小时运行。原生云 runner 仅提供软件构建和离线安装证据。
- 当磁盘或 SQLite 停止接受写入，拒绝计数暂存内存并在恢复后持久化。若进程在恢复前终止，该段拒绝计数无法恢复。WAL 长读事务可能推迟检查点。
- ARM64 wheelhouse 使用 SHA-256 和 Git 提交清单，状态为 UNSIGNED；待建立 OIDC 签名和独立验证流程。Mission Planner Windows 标记 MANUAL_TEST_REQUIRED。NMEA 当前仅覆盖 GGA。

- Phase 7.2 的 Pi 3B 和 Pi 4B 物理结果均为 NOT_RUN。实际驱动、设备枚举重连、systemd、SSD 和 24／72 小时报告待项目负责人提供。联网独立站与视频业务需要各自的负载证据。
- 逻辑探测超时不取消内核系统调用。关闭时仍卡住的 daemon worker 会报告 WORKER_SHUTDOWN_FAILURE；单个 worker 不会无限重建。GNSS 保持 GGA 支持，日期未知保留；UVC 仅列举所选设备的常见单平面采集模式。
- Phase 7.2 清单与收据证明文件和安装内容的一致性，当前仍为 UNSIGNED。采样峰值可能遗漏两次采样之间的峰值；导入仅重算提交的证据，不替代实际台架观察。

- Phase 7.3 虚拟输入记录原始手柄样本并推进 Python 实验时间，未建模操纵杆飞行动力学。Xbox 1708 的 Windows 11 Chrome/Edge USB 与蓝牙实机矩阵均待执行。其他摇杆和遥控器保留通用通道诊断。
- 统一回放沿用 16 × 8 MiB、12 秒和 20,000 点解析预算；中心历史与浏览器响应均有界。大文件连续时间索引和对象存储待后续。
- Flight Review 使用二维 MapLibre。Scene Registration 保留合成三维姿态检查。CesiumJS 和 Mission Planner Windows GUI 日志验收待后续。

- Phase 7.4 覆盖证据限于合成采样点与时间窗。跨独立设备的一向延迟、真实局域网资源上限、无线覆盖、24／72 小时运行和 Xbox 1708 实体输入仍待物理验收。
- SQLite 计数器保留稳定请求身份及最小回执。短期压缩只清理详细内容，长期身份容量和跨数据库恢复待另行评估。No-wait 会把写锁竞争暴露为未确认结果。
- 页面显示的浏览器耗时仅覆盖本机浏览器工作负载。台架接收工具使用各站独立 LAN 记录，现有边缘同步与真实媒体业务有各自的验收。

## Phase 8.5 验收开放项

- Pi 4B 两台的 72 小时及 Pi 3B 的 24 小时、无登录启动、实际 USB 重连、物理断电、无线接入和真实媒体测试等待现场原始证据。
- 默认 MQTT Broker 尚无生产 CRL 部署与现存会话逐节点回收的自动验证。TLS 实验仅验证测试证书及实验配置，现场吊销列为 BLOCKED。
- 应用层可替换仿真快照仍依赖 TCP。真实 Edge 协议状态继续以现有采样归档上报，中心采样不覆盖设备完整原始记录。跨节点时钟证据不足时保留 UNKNOWN。
- 独立采集器的 bench 补充报告采用起止快照。两次快照之间的缺口需要原始分卷、服务日志和序列证据复核。

## Phase 8.6 candidate

- Cellular interface classification is a Linux sysfs heuristic. Optional modem metrics require an explicitly configured Linux ModemManager device and available driver-provided values. Physical modem validation is pending. Independent fault domains remain unknown.
- MAVLink reports heartbeat fields and firmware enum only. Mode interpretation, EKF status and failsafe actions are unverified. Production certificate revocation and physical validation remain outstanding.
