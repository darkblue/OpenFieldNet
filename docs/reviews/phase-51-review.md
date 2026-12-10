# Phase 5.1 集成验收

## 已执行的 SITL 和多站试验

AMD64 Linux GitHub 托管 runner 各自启动 PX4 SIH 1.16.0 与 ArduCopter 4.6.3。两套独立后端经私有 MQTT 到中心，网关在各自的软件回环中另给 GCS 发送遥测。未开放宿主 MAVLink 端口。[双后端同栈验收](https://github.com/darkblue/OpenFieldNet/actions/runs/48524025347) 确认两个后端同时在线，中心各收到心跳、姿态与位置，且以不同的会话 ID 各读取 50 条归档帧。

| 实验 | 本轮证据 |
| --- | --- |
| INT-01 PX4 SITL | 通过。中心归档实际心跳、姿态、定位，MAVProxy 捕获与中心共同观测到至少 95 条字节一致帧。[PX4](https://github.com/darkblue/OpenFieldNet/actions/runs/48519459698) |
| INT-02 ArduCopter SITL | 通过。收到 AHRS2、ATTITUDE、GLOBAL_POSITION_INT 等，中心与 MAVProxy 同次读取 98 条字节一致帧。另一次 Compose 采样确认中心服务的 ArduCopter 历史接口。[ArduCopter](https://github.com/darkblue/OpenFieldNet/actions/runs/48519459824) |
| INT-03 QGroundControl | 实际运行 5.1.5 并分别发现两个后端的设备。图形面板、参数、任务和回放尚待逐项验收。[兼容矩阵](../deployment/mission-planner-acceptance.md) |
| INT-04 Mission Planner | Windows 图形客户端未执行。MAVProxy 1.8.75 的协议结果及可复做的 Windows 步骤已记录。[人工验收](../deployment/mission-planner-acceptance.md) |
| INT-05 多站 | 通过。两固定站加一移动站有 32 个共同事件的各自收件记录。中心停机期间的收件证据在恢复后补收 100 条，移动站重启后出现新会话。[三站运行](https://github.com/darkblue/OpenFieldNet/actions/runs/48522415988) |
| INT-06 去重 | 通过。在上述试验采样时有 255 个独立事件、720 条分站收件记录。SQLite 集成测试另外重复提交了同一收件 ID 并检查冲突输入。原业务记录与独立站点证据分表。 |
| INT-07 ULog | 通过。真实 PX4 ULog 515,837 字节，pyulog 读出 81 个主题，确认姿态、本地位置与原件哈希。[PX4 日志步骤](https://github.com/darkblue/OpenFieldNet/actions/runs/48521857270) |
| INT-08 DataFlash | 通过。真实 ArduCopter 日志 438,272 字节，识别固件 `3fc7011a` 和 51 个主题，含 67 条 ATT、338 条 IMU。原件哈希保持一致。[ArduCopter 日志步骤](https://github.com/darkblue/OpenFieldNet/actions/runs/48522415988) |
| INT-09 TLog | 通过。MAVProxy 生成的 ArduCopter TLog 10,228 字节，含 54 条 ATTITUDE 和 22 条 HEARTBEAT。PX4 的 TLog 25,428 字节，解析出 10 种消息。两份 TLog 均核对原件哈希。 |
| INT-10 时间关联 | 自动化测试覆盖显式锚点、未关联、超出锚点范围、明确回传的时钟不确定度。跨源自动求时偏和连续媒体对齐留待后续。 |
| INT-11 场景坐标 | 合成 ENU 点与 WGS84、ECEF 和 EPSG:3857 往返，NED 轴映射和原点通过数值检查。 |
| INT-12 三维方向 | 已知 yaw/pitch 的合成模型轴验证。Chromium 从实际 API 执行配准并显示合成模型坐标轴，另检查日志导入、字段查询、曲线与 CSV。Gazebo 世界和三维地形未纳入同次验收。 |
| INT-13 高程缺失 | 未知或不匹配的垂直基准显式返回未配准。无垂直栅格或变换时没有补充值。 |
| INT-14 回放隔离 | API 自动化测试对比导入前后实时设备视图，检查 viewer 不能导入、重复时间戳保留、原件哈希和 CSV。 |
| INT-15 独立媒体 | 沿用第五阶段实际 MediaMTX H.264 WebRTC、RTSP/SRT 和停机隔离证据。QGroundControl 5.1.5 实际解码 640×360 RTSP。Mission Planner 视频未验收。[5.1 分支媒体回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48523246954) · [QGC RTSP](https://github.com/darkblue/OpenFieldNet/actions/runs/48485466530) |

## 运行环境

本地开发工作区 AMD64，约 9.7 GiB 可见 RAM。检查时工作区根盘可用空间约 58 MiB，现有预览运行较旧镜像。保留持久卷、实验记录和历史数据，关键容器试验转移到现有 GitHub Actions。[AMD64 runner 的采样](https://github.com/darkblue/OpenFieldNet/actions/runs/48522415988) 使用 Docker stats，采样时主机可用磁盘 84 GiB。标准运行时镜像 250 MB，ArduCopter 257 MB，Dashboard 70 MB。

| 服务 | CPU | 内存 |
| --- | ---: | ---: |
| ArduCopter | 7.78% | 112 MiB |
| 三个接收站 | 每站 1.74%–6.76% | 每站 110.6–111.4 MiB |
| ArduCopter MQTT broker | 4.75% | 2.57 MiB |
| 中心 API | 30.96% | 142.1 MiB |
| PostGIS | 12.18% | 44.17 MiB |

此表是恢复步骤之后的一次采样。完整输出包括各容器网络 I/O。16 GiB 左右内存的 CI runner 与开发工作区的磁盘和 CPU 配额不同，长时负载和真实 ARM Linux 设备性能需要独立测试。

## 后续验收

优先执行 Windows Mission Planner 实时及日志测试，再延长双 SITL 并行运行以验证容量和稳定性。对齐实际视频、飞控日志和站点时间轴需要共享同步事件及可证明的时基。Gazebo 世界、地形和模型加载需要各自清单及验证。端侧保留策略和飞控原生文件的长时存储上限仍需测量。

[架构与启动方式](../architecture/multi-sitl.md) · [审计](phase-05-audit.md) · [决策记录](../adr/0011-passive-multi-sitl-and-offline-review.md)

[56 项 Python、9 项默认 Chromium 与原生 ARM64](https://github.com/darkblue/OpenFieldNet/actions/runs/48524478561) · [三站、日志与专用 Chromium](https://github.com/darkblue/OpenFieldNet/actions/runs/48524478598)
