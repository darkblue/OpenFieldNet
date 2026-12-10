# 运行架构

```mermaid
flowchart LR
    U[浏览器 React / MapLibre] <-->|HTTPS / WSS| P[云预览入口]
    P <--> N[Nginx]
    N <--> A[FastAPI 只读会话]
    D[3 个独立 Robot Edge Agent] -->|各自证书 / 1 Hz| B[Mosquitto MQTT 5]
    F[2 个固定站] --> B
    M[1 个移动站] --> B
    F --> J[各站独立 SQLite WAL]
    M --> J
    B -->|订阅模拟遥测| I[有界接收队列]
    I -->|同一事务| E[(PostgreSQL / PostGIS)]
    E -->|事件历史 / 当前状态| A
```

六个来源均为合成数据。每个站点运行一个进程，绑定独立证书和卷，先写本地日志，再发布站点自身坐标。进程离开中心后继续采样。两个固定站的位置保持恒定，移动站沿确定性轨迹更新。Compose 为三个飞行器分别启动 Robot Edge Agent，每个有配置、证书、MQTT 连接和 SQLite 卷。飞行器和站共享配置及定时模块。每个配置可指定固定/随机延迟、抖动、丢失、重复、乱序和断线时间窗。网络模型处理合成遥测，操作请求和回执走独立主题。

中心使用 MQTT 回调线程、512 条有界遥测队列和 64 条独立操作回执队列。工作线程优先处理回执，每次最多取 32 条遥测或观察。遥测事件、最新状态和风险事件在同一事务内处理。中心使用 UTC 接收时间记录到达，浏览器以服务端时间及本地单调时钟计算采集龄。实时连接每秒发送一份全量快照。浏览器重连时先读取 HTTP 快照，再订阅 WebSocket。每个浏览器每秒读取一次完整投影视图，浏览器并发扩容仍需单独测试。

## 演进边界

模拟操作入口已实现角色与目标校验、短时请求、模拟器回执及持久化审计，详见 [操作协议](../protocol/simulation.md)。导航完整性、视频时间关联、人工观察、DEM 安全评估和确认后历史回传是独立管道。它们的职责、误差及停止条件见根目录 CODEX_PROMPT.md。

Simulation Controller runs separately behind the center's authenticated lab API. Station evidence and navigation risk history are separate from telemetry projections. The dashboard fetches the synthetic video as a static HTTP resource. The terrain endpoint reads an independent synthetic provider and has no operation output. [ADR 0005](../adr/0005-research-evidence.md)

## Phase 03 仿真及评价边界

```mermaid
flowchart LR
    W[Python Simulation World / virtual clock] --> S[Sensor reports]
    W --> T[Ground Truth and scenario labels]
    S --> Q[Seeded packet impairment]
    Q --> I[Navigation assessment]
    O[Independent station evidence] --> I
    I --> E[Experiment evaluator]
    T --> E
    Q --> M[Packet metrics and AoI]
    E --> X[(Experiment archive)]
    M --> X
    X --> L[Authorized experiment detail]
```

真值与场景标签只进入评价侧。中心实时遥测、历史回放及操作路径沿用现有协议。视频地标与站点观察分别入库。参见 [ADR 0006](../adr/0006-experiment-boundary.md)。
