# Phase 7.4 软件验收报告

从 e4f8c0a 开发。本机执行了 111 项 pytest 和 7 项 Chromium 测试，Ruff、mypy、TypeScript 检查和 Vite 构建均通过。事务一致性使用隔离计数器，覆盖与网络统计使用合成温度和预先定义的逻辑路径。报告保存实验 ID、时间、软件环境及原始事件。

## 本机实验

| 场景 | 结果 |
| --- | --- |
| 单路径 | 20 原始事件、20 次接收、20 唯一事件入档 |
| 多路径 | 20 原始事件、97 次接收、20 唯一事件入档。保留不同接收会话和同一路径的重复、乱序证据 |
| 共享 Broker、中断与恢复 | 78 次接收、18 唯一事件入档、14 条历史收件恢复，重复导入无效。全部观测源中断时中心为 UNKNOWN，最后有效时间仍可查 |
| 多路径计数器 | 8 个逻辑请求、14 次交付、4 次重复、1 次冲突、7 个提交事务、4 次状态变化、6 项已确认、2 项未确认 |
| SQLite 失败与进程退出 | 注入回执写入异常后状态与回执均回滚。独立进程退出码 71，重新打开 SQLite 未见部分写入，重启进程退出码 0 |

预设每组 100 次首次尝试，2 ms 为本实验的本机耗时参考期限。短、长保留组在相同负载下分别整理 48、0 份过期详情，首笔请求无需等待保留期。该次记录中，历史写入竞争的等待组 100 次首次确认，最大 18.544 ms，1 次超过 2 ms。No-wait 组最大 0.382 ms，71 次首次确认，经预设重复交付后共 75 次提交。未确认继续保留未知语义。上述值为单次软件测试，本机负载变化会改变分布。

测试还分别测量 2 MiB 合成 HTTP 回环下载、独立本机 FFmpeg 录像解码与合成遥测同时运行。文件字节通过 SHA-256 校验。覆盖场景的 RTT 是独立虚拟探针时间。浏览器 DOM 观测和 Mock 滑杆事件耗时由 Chromium 单独归档，均使用浏览器本机单调钟。

## 验收矩阵

| 范围 | 验收入口 |
| --- | --- |
| C01–C10 | 单元测试和 SQLite 子进程，覆盖重复、冲突、过期、权限、回执缺失、查询、回滚、重启及并发 |
| N01–N08、N11–N13 | 四个软件网络场景、独立会话、历史归档、显式覆盖分类和未知时钟 |
| N09 | 合成遥测历史回传以及实际 SQLite 历史竞争。一起查看短/长保留、等待写锁和 No-wait 的结果 |
| N10 | 本机录像解码竞争与独立的 MediaMTX/WebRTC 软件 CI 属于不同测量 |
| N14 | 认证和只读接口集成测试、Chromium 统一回放与覆盖页面 |
| N15 | 软件 SITL 和边缘回归，以关联 GitHub Actions 结果为准 |
| 实体 Pi 3B/4B、Xbox 1708、局域网 | NOT_RUN，需要项目负责人提供实机证据。Phase 7.2 长测独立保留 |

模拟覆盖是有时效的合成点证据。实验内单调钟结果的口径是软件处理、回环或页面更新。真实无线覆盖、物理动作、长期稳态及跨设备单向时延均需独立验收。

[架构审计](phase-07-4-audit.md) · [原始测试文件与复现](../benchmarks/phase-07-4/README.md) · [局域网台架步骤](../deployment/phase-07-4-network-bench.zh-CN.md)

## GitHub Actions 证据

代码提交 24321ec 的云端、双 SITL、媒体、传输及边缘回归均通过。回环 MQTT 与 Zenoh 各运行一次相同的合成温度源，两只独立接收进程各得到 20 条，单向时间均为未知。媒体工作流分别保存 WebRTC 与 SRT 实验样本，原生 AMD64 与 ARM64 Edge 构建保存独立产物。

[云端完整回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48862655391) · [软件及浏览器原始证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48862655391/artifacts/16563991174) · [双协议回环](https://github.com/darkblue/OpenFieldNet/actions/runs/48862533072) · [PX4](https://github.com/darkblue/OpenFieldNet/actions/runs/48862533027) · [ArduCopter](https://github.com/darkblue/OpenFieldNet/actions/runs/48862533024) · [媒体](https://github.com/darkblue/OpenFieldNet/actions/runs/48862629058) · [原生边缘](https://github.com/darkblue/OpenFieldNet/actions/runs/48862629170)

## 扩展软件负载

云端开发机的本地 Docker 在创建临时 broker 时因存储耗尽退出，未产生 100 节点测量。扩展工作流在单独的 GitHub runner 复用原有基准，保持私有回环 MQTT 5 mTLS，使用 100 个合成发送源、每节点 2 Hz、60 秒。原始 JSON 由工作流归档。板端持续负载与实际局域网验收另行执行。

[扩展工作流结果与产物](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-07-4-scale.yml)
