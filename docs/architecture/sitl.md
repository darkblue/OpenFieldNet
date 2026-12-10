# Phase 04 · SIH 遥测与地面站

```mermaid
flowchart LR
  P[PX4 SIH 1.16 · multirotor] -->|UDP loopback 14550| I[采集器 / PX4 进程所有者]
  I -->|原始 MAVLink · MQTT 5 mTLS| B[隔离 Mosquitto]
  B --> C[中心采集器 · 独立队列]
  B --> G[只发送的 GCS Gateway]
  G -->|UDP loopback 14651| M[第三方地面站]
  C --> A[(最近 10000 条原始帧和标准化观测)]
  C --> L[接收窗口与最新观测]
  A --> R[认证浏览器 · REPLAY]
  L --> V[认证浏览器 · SITL Inspector]
```

## 启动

普通 `make demo` 仍使用 Python Mock 设备和实验室。可选 SIH 需要能构建 C++ 的 Linux Docker 主机，建议预留至少 12 GiB 可用磁盘、4 GiB 内存和 2 个 CPU 核作为起始预算。该预算为部署计划，镜像峰值和构建缓存仍待测。无需 GPU。

```sh
make prepare
python3 scripts/bootstrap.py --sitl
docker compose -f compose.yaml -f compose.sitl.yaml --profile sitl up --build -d
make viewer
```

通过平台的私有 HTTP 预览访问 Web 的 3000，输入 viewer token，打开 **MAVLink Inspector**。启动后等待 PX4 心跳，再查看姿态和位置。停止时，在相同的 Compose 参数后运行 `down`。SITL 原生日志位于 `sitl-ingress:/state/log`，可使用 `docker compose ... cp sitl-ingress:/state/log ./sitl-logs` 导出。业务数据、数据库和飞控日志使用命名卷。可使用 `sh scripts/sitl-resources.sh` 读取资源占用，脚本不执行清理。

第三方地面站运行在 `sitl-ingress` 的网络命名空间内，UDP 监听 14651。Compose 默认只启动适配器，客户端需在同一命名空间独立启动。临时网络、图形和 Windows 运行环境由集成操作者管理。网关不读 UDP 回包，地面站的参数协商、任务同步等双向会话无法完成。

## 身份、时间与历史

可选档案有独立的 broker、CA、证书及 ACL。发信身份 `px4-sih` 只可发布 `ofn/v1/mavlink/px4-sih/raw` 与 `…/ingress`。归档中心与 GCS 具有单独的只读权限。HTTP 接口要求 viewer 会话。Compose 的 SITL 网络为 internal，MAVLink 端口没有 host 映射。

- **Raw** 是一条 MAVLink 1/2 报文，包括原始校验、签名与长度。MQTT 为 QoS 0、非 retained。每条消息先按 common dialect 做 CRC 验证，再按固定的 System/Component ID 和消息清单筛选。签名存在时原样传输并标记未验证。
- **Normalized** 为按消息类型规范化的 schema v1 观测。WGS84 位置显示十进制度，MSL 海拔和参考点相对高度分别以米记录。相对高度不等于离地高度。局部坐标与速度分别保留 NED 轴向，四元数保持 w/x/y/z，姿态为度，角速率为 rad/s。缺失或非有限字段显示为未知。
- **Live** 以中心 MQTT 接收时间计算接收龄。原始启动毫秒、可能是启动或 UTC 的微秒仍携带原始单位与时间基准。新的 PX4 进程产生新采集会话；一个会话中，已带启动时钟的迟到观测保留在历史，最新值按启动时钟保护。启动时钟回卷需要新的采集会话。消息频率为最近 10 秒内的实际到达次数。达到 5 秒旧化阈值时标注陈旧。
- **REPLAY** 是授权 HTTP 游标查询，对最新 10000 次有效接收分页。原始字节以十六进制呈现。浏览器按中心接收间隔逐帧播放。短窗内同字节报文（初始值 500 ms）作为疑似重复，保留到达记录并跳过实时更新。重复判断有窗口、缓存容量和序号回卷限制。

| 接口 | 用途 |
| --- | --- |
| `GET /api/v1/mavlink/live` | 当前会话、状态、计数、最新观测和接收龄 |
| `GET /api/v1/mavlink/history?limit=50&before=…` | 历史帧、原始字节、标准化值及下一页游标 |
| `GET /metrics` | 中心已归档、解析失败、去重、乱序和丢弃计数 |

现有 Mock 实验的时间、Ground Truth 与操作状态独立。SIH 进程支持启动、停止，公开健康和能力。暂停和可控步进未实现；Web 只观察 SIH。系统默认以单架 PX4 SIH、固定 System 1 / Component 1 验证。切换到其他实体、真实硬件及公网转发超出本实验范围。

[协议决策](../adr/0008-passive-sitl-observation.md) · [第三阶段审计](../reviews/phase-03-audit.md)
