# Phase 7.3 仿真输入与综合回放

基线 b108db5。GitHub 确认 Phase 7.2 PR #13 已合并，默认云端、原生边缘及 ArduCopter CI 在基线通过。变更前 97 项 pytest 通过。项目负责人报告两台树莓派初测通过、长测在进行；本轮不改写台架结果。

| 既有入口 | 职责 |
| --- | --- |
| Event Replay | 浏览中心近期业务遥测历史。 |
| Log Review | 使用现有 ULog、DataFlash、TLog 和 JSON 提供器，浏览文件、导出 CSV、配置时间锚点。 |
| MAVLink Inspector | 报文计数、原始帧及协议来源。 |
| Dynamic Topology 与 Station Observation | 历史拓扑、站点观察及接收证据。站点来源时钟独立。 |
| Live Video、FieldMap、SimulationConsole、ExperimentArchive | 实时媒体及地图、原有模拟运维、Python 实验及历史。 |

新增本地 Controller Inspector、只读时间轴、MapLibre 历史轨迹、既有 Canvas 曲线、站点拓扑、异常事件与 HTTP 文件录像。授权单步写入 Python 实验档案。中心实时投影、MQTT 和 SITL 命令链路保持各自边界。

## 验证范围

云端开发机执行 102 项 pytest、5 项新增 Chromium 回归、Ruff、mypy 和 TypeScript 检查。Vite 生产构建完成，仍报告主 bundle 体积提示。

- 本地 Chromium 实际播放 VP9 样例，覆盖播放、暂停、跳转、倍速、下一帧、拓扑事件及录像缺失。
- Gamepad 通过浏览器注入验证连接、重连、失焦及历史只读。Mock 提供器通过实验室 API 执行显式单步。后端拒绝历史提交、物理标识、过期和未授权请求。
- Python 用例验证三类日志字段的统一格式、锚点范围、原始时间、未知时基、只读投影、8 MiB 上限、独立文件 HTTP Range。TLog 样例保留 60 条 PX4 SIH 原始帧，接收时间是人工合成的。
- 浏览器为两份导入日志分别配置并保留锚点。播放头离开来源可同步区间后，位置和姿态读数隐藏，原始日志仍可检查。
- Windows USB 真机与 Mission Planner GUI 日志验收保留人工路径。

日志维持既有资源上限。使用越界样例验证拒绝，对解析结果按主题分页和时间降采样。原生 ULog 和 DataFlash 从对应的隔离 SITL 作业产生。

## CI 与可下载样例

| 验证 | 实际证据 |
| --- | --- |
| 默认云端 | MQTT、PostgreSQL 持久化与重启、Chromium 回放、原生 ARM64 中心镜像。 [PR 检查](https://github.com/darkblue/OpenFieldNet/actions/runs/48762808353) |
| 原生 Linux 边缘 | AMD64 与 ARM64 构建、离线安装和树莓派工具回归。 [边缘工作流](https://github.com/darkblue/OpenFieldNet/actions/runs/48761676298) |
| ArduCopter SITL | 解析并投影运行中产生的 DataFlash 与 MAVProxy TLog。 [集成工作流](https://github.com/darkblue/OpenFieldNet/actions/runs/48761677084) · [DataFlash/TLog 样例](https://github.com/darkblue/OpenFieldNet/actions/runs/48761677084/artifacts/16510203341) |
| PX4 SIH | 解析并投影运行中产生的 ULog 与 MAVProxy TLog。 [集成工作流](https://github.com/darkblue/OpenFieldNet/actions/runs/48761677062) · [ULog/TLog 样例](https://github.com/darkblue/OpenFieldNet/actions/runs/48761677062/artifacts/16511137747) |

GitHub Actions 保存用于测试的原始文件及解析摘要。Actions 样例受产物保留期限制。仓库自带可重复播放的 WebM 与 TLog 样例。

## 日志容量实测

在 x86_64 云端开发机、Python 3.12.14 上，用独立解析子进程测试一份 8 MiB 合成 JSON 日志。输入包含 22,000 条位置样本，使用 JSON 尾部空白填充到字节上限。单次解析耗时 0.580 秒，解析子进程峰值 RSS 57,556 KiB，生成 4,493,954 字节的报告并保留 20,000 点。自动化测试确认超过 8 MiB 的 HTTP 上传被拒绝。保留现有配额，并为回放响应提供分页和降采样。该次结果适用于此 JSON 样例，ULog、DataFlash、并发上传及长录像的容量需要单独量测。

## 三维评估

当前二维 MapLibre 负责 WGS 84 轨迹，原有 Scene Registration 用已知合成点和姿态验证坐标轴约定。地图俯仰不能作为三维模型姿态证据。CesiumJS 可用于地球尺度场景与 glTF，后续需要明确高程基准、复核模型朝向，并量化下载和渲染开销。

[架构决策](../adr/0016-unified-flight-review.md) · [中文手册](../deployment/flight-review.zh-CN.md) · [样例来源](../../fixtures/flight-review/README.md)

## 扩展 · Xbox Wireless Controller Model 1708

基线 main a322df2，Phase 7.3 PR #14 已合并。基线 102 项 pytest 及原有 Gamepad 重连用例通过。扩展后在 Linux 云端开发机执行 103 项 pytest 和 5 项 Chromium 156 回归，包含标准与非标准映射、两台设备枚举、范围与可调死区、断开与同槽位重连、窗口失焦、模拟扳机归档及回放。390 与 1280 像素宽度的实际预览探测确认手柄控件可见、设备名未撑出面板。Ruff、mypy、TypeScript 和 Vite 构建通过。校准和模拟幅值存入原有显式虚拟单步事件，旧归档继续支持按钮布尔值回放。

Windows 11 Chrome／Edge 的 Micro USB 与蓝牙四组实体测试均为 NOT_RUN。自动化证据来自 Mock 与浏览器注入。[1708 人工验收](../deployment/xbox-1708-acceptance.zh-CN.md) · [适配及校准 ADR](../adr/0017-controller-provider-and-calibration.md)
