# Phase 5.1 · 多 SITL 与离线审阅

```mermaid
flowchart LR
  PX[PX4 SIH] --> PI[PX4 loopback ingress]
  AP[ArduCopter SITL] --> AI[ArduCopter loopback ingress]
  PI --> PB[PX4 私有 MQTT 5 mTLS]
  AI --> AB[ArduCopter 私有 MQTT 5 mTLS]
  PB --> CI[中心独立 MAVLink 归档]
  AB --> CI
  PB --> PG[只发送网关 · UDP 14651]
  AB --> AG[只发送网关 · UDP 14652]
  AB --> A[固定站 A · SQLite]
  AB --> B[固定站 B · SQLite]
  AB --> C[移动站 C · SQLite]
  A --> AB
  B --> AB
  C --> AB
  AB <-->|事件与接收记录 / 持久化确认| EA[中心接收证据表]
  CI --> UI[认证 Dashboard]
  EA --> UI
  FL[飞控/站点/视频元数据日志] --> PR[可选离线解析子进程]
  PR --> UI
  MT[独立 MediaMTX] -->|WebRTC| UI
```

## 启动与版本

- `make demo` 启动已有合成环境。PX4 SIH 1.16.0 使用 `make sitl`。ArduCopter 4.6.3、固定站 A/B 与移动站 C 使用 `make ardupilot`。ArduCopter 档案拉取固定 SHA-256 的 AMD64 官方模拟器。每个 SITL 使用不同的 Compose internal 网络、broker、CA 和凭据。
- `make review` 为中心镜像安装可选 pyulog、pyproj 及依赖，并挂载独立命名卷。要与 ArduCopter 一起使用，在成功执行 `make ardupilot` 后保留相同的 Compose 参数并追加 `-f compose.review.yaml`。重建 API，随后启动 API 和 Web。
- 双后端可由同一项目装载两个 Compose 文件。以下示例依次准备各自的镜像和证书。最后一条命令同时保留两个 broker 配置。预留足够磁盘，避免与默认开发环境争用。

```sh
make sitl
make ardupilot
docker compose -f compose.yaml -f compose.sitl.yaml -f compose.ardupilot.yaml \
  --profile sitl --profile ardupilot up -d --no-build --wait
```

`make viewer` 和 `make operator` 读取各自的开发令牌。Dashboard 走 3000 私有预览。检查 MAVLink Inspector 的 PX4 和 ArduCopter 来源、Station Observation 的接收账本，以及 Log Review 和 Scene Registration 的 REPLAY 状态。原始 Ardu 日志可从容器 `arducopter:/state/logs` 导出。PX4 日志导出方式见 [PX4 部署说明](sitl.md)。

## 数据及时间边界

| 数据 | 身份与用途 |
| --- | --- |
| 原始 MAVLink | 按后端保留二进制及原始校验数据。帧和归档会话分属各自后端。ArduCopter 的 `custom_mode`、AHRS2 和 EKF 字段保留原含义。 |
| TelemetryEvent | 由采集会话和源序号派生的事件 ID。最近的重复帧沿用事件 ID。附独立 SHA-256、类型、系统/组件、源和接收 UTC。 |
| ReceptionRecord | 每站每次收件的独立记录和站点进程会话。记录站点位置、时间及钟质。独立 SQLite WAL 在重启后重发未确认记录。中心在事务提交后确认。 |
| SensorObservation | 单独的独立传感观测类型。本阶段的三个站输出 MQTT 收件证据，其位置是合成的站点自身位置。相同 MAVLink 广播从三个进程收到，仍只有一个设备测量来源。 |
| 离线日志 | 上传原件按 SHA-256 归档。派生报告标识日志身份、格式、时间基准、来源、固件（如有）、解析状态及主题。持久化与 live 状态和操作各走独立路径。 |
| 合成配准 | 使用 PROJ 对 WGS84、ECEF、ENU、NED 与 EPSG:3857 做显式变换。模型采用 FLU，机体姿态采用航姿 FRD 到 NED。未知或不匹配的高程基准返回无法配准。 |

日志入口要求 operator，读取要求 viewer。默认配额 16 份原件、每份 8 MiB。解析在独立子进程执行，限时 12 秒、地址空间 768 MiB，派生结果按主题查询及 CSV 导出。上传的数据集来自受控仿真环境。CSV 导出会处理可能被表格程序当成公式的字符串。有限点数和 ULog 抽样率适用于浏览和实验诊断。完整审查使用保存的原始文件。

时钟关联需要双方日志的明确锚点、时钟基准、证据、不确定度及有效范围。一条锚点只定义指定区间内的偏移模型，时钟漂移和真实单向时延需要独立测量。当前 Replay 可选日志、主题、字段和采样位置。用户确认锚点后可查看不确定度区间内的目标日志样本。视频使用同一离线关联接口的元数据 provider。实际播放器继续通过独立媒体通道。

场景清单见 [合成基准场景](../../configs/scenes/phase51-reference.json)。其中记录坐标原点、垂直基准、单位、模型朝向和 Gazebo 配准状态。场景页面绘制已知姿态的模型轴。真实 Gazebo World 以及其他垂直基准需要独立证据。
