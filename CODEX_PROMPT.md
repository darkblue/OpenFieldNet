# OpenFieldNet — Codex 项目启动任务书

来源：仓库初始提交仅含 LICENSE。本文件依据项目负责人在项目启动对话中提供的任务书及第一阶段补充要求整理，作为总体研发任务书。仓库根目录 AGENTS.md 保存负责人提供的规范原文。

## 1. 项目定位与范围

OpenFieldNet 是面向民用巡视、环境监测与科研的通用移动机器人平台，支持无人机、无人车、无人船及固定或移动地面站。第一版以陆上无人机巡视的实时遥测、模拟操作、视频观察、导航完整性与地形安全评估为重点；历史巡视文件回传不是第一阶段主线。许可证 Apache-2.0；核心语言 Python；开发、仿真、CI 与中心服务全部云端运行；未来边缘端部署于 ARM Linux，STM32/ESP32 仅预留协议边界。Web UI 使用 TypeScript/React（非核心后端语言）。

V0.1 仅模拟设备、合成地形及录制/合成视频，真实设备接口保持只读且默认禁用。独立飞控负责实际飞行与故障保护；平台不输出真实执行器指令，不自动解除限制，不替代认证导航。GPS 欺骗或电磁异常仅做完整性风险识别、记录、告警及安全演练；不实现干扰信号生成、规避干扰或失去可信导航时继续飞行的能力。

## 2. 总体架构

```text
Browser Dashboard (Map / Video / Telemetry / Simulation Console)
                   HTTPS / WebSocket
Cloud API + Auth + State Projection + Audit
                   MQTT broker (TLS / ACL)
     ┌─────────────┼──────────────────┐
Virtual vehicle  Fixed station(s)  Mobile station(s)
     │             │                  │
Telemetry       Observation        Observation
Video metadata  Local journal      Local journal
     └─────────────┴──────────────────┘
Cloud event store + terrain safety evaluator + integrity monitor
```

模拟地面站具有独立身份、位置、观测来源和本地持久化；不能把地面站与运营商基站混为一谈。公网、局部连接均建模为独立网络路径。中心断线时页面明确显示状态陈旧，设备本地记录不依赖中心。真实边缘设备的物理部署是后续阶段，不与“全部云端部署”的当前目标混淆。

## 3. 技术栈与环境

- Python 3.12 作为拟定基线，uv + pyproject.toml workspace，锁定依赖；检查当前稳定版与 ARM64 wheel 可用性后记录 ADR。
- FastAPI / Pydantic / asyncio；Eclipse Paho MQTT 5 + Mosquitto；提供 Transport Protocol 接口，预留 Zenoh Python adapter，不在 V0.1 同时实现两套协议。
- PostgreSQL + PostGIS 用于中心事件与地理数据；SQLite WAL 用于边缘事件日志。SQLAlchemy + Alembic 管理迁移。
- React + TypeScript + Vite + MapLibre GL JS；地图与视频可使用独立通道。第一阶段播放合成/录制测试视频，后续评估 WebRTC/GStreamer 的合法民用视频接入。
- Rasterio / pyproj / Shapely 用于离线合成 DEM 与安全评估；不默认下载真实敏感场地数据。
- pytest、pytest-asyncio、Ruff、mypy、Playwright（关键 UI 路径）；GitHub Actions，Dev Container/Codespaces，Docker Compose。
- 中心部署提供通用 OCI 镜像、健康检查和云端反向代理配置；不绑定某一家云厂商，不自动创建付费资源，不将 broker 或数据库直接暴露公网。
- Prometheus 指标、结构化日志；Grafana 可选。所有示例凭据仅限开发，生产秘密经环境变量/secret store 注入。

## 4. 仓库与模块

```text
openfieldnet/
  AGENTS.md  README.md  README.zh-CN.md  LICENSE  NOTICE
  pyproject.toml  uv.lock  compose.yaml  Makefile  .env.example
  apps/
    center_api/          # API、认证、实时状态、历史事件、审计
    edge_agent/          # 模拟机载/车载进程、遥测、本地日志
    station_agent/       # 固定/移动站位置与观察记录
    simulator/           # 确定性场景、虚拟时间、故障注入
    dashboard/           # React Web UI
  packages/
    protocol/            # 类型、schema、序列化、版本兼容
    transport/           # MQTT / mock / future Zenoh interfaces
    telemetry/           # 采集规范化、实时状态投影
    edge_store/          # SQLite、重启恢复、保留策略
    sync/                # 非实时事件恢复、去重、确认
    integrity/           # 导航与通信质量异常检测
    station_observation/ # 站点位置、时间、来源及不确定性
    video/               # 测试视频与遥测时间关联
    terrain_safety/      # DEM、路线安全检查与模拟预览
    simulation_ops/      # 模拟操作状态机、授权、审计
    device_adapter/      # 模拟设备及只读接口边界
    observability/       # logs/metrics/traces
  configs/  deployments/  scripts/  fixtures/
  tests/{unit,integration,e2e,fault_injection}/
  docs/{architecture,adr,protocol,safety,roadmap}/
  .devcontainer/  .github/workflows/
```

各 Python package 使用 src layout 和独立 pyproject；先建立可运行垂直切片，再按需拆分，避免只有空目录。应用依赖共享包，共享包不得依赖应用；协议层不得依赖数据库或传输实现。

## 5. P0：实时遥测、消息与状态

定义设备、会话、消息 ID、源序号、采集时间、接收时间、时钟质量、数据来源、schema version、位置质量及有效性。支持姿态、电量、模式、位置、速度、链路状态等模拟遥测。维护历史事件与实时状态两个视图；重复事件幂等，旧会话或晚到事件不覆盖更新状态。时钟异常时显示不确定性，不靠未经验证的设备时间强行排序。

MQTT 5：高频可替代状态采用 QoS 0；重要事件采用 QoS 1 并在应用层去重；状态快照可 retained，但必须附带采集时间与过期语义；模拟操作请求不 retained，不在恢复连接后重放。设置有界队列与背压，避免视频阻塞遥测；连接状态与数据新鲜度分别展示。Broker ACL 按设备/站点身份隔离读写权限。QoS 确认不等于最终数据库持久化确认。

中心通过 WebSocket 向浏览器推送状态，支持断线后重新取快照。第一版目标是可靠观测，不宣称 MQTT 或公网具备安全关键实时控制保证。

## 6. P0：模拟操作和安全边界

模拟控制台支持启动、暂停、结束虚拟巡视、切换模拟模式及注入故障。操作需有身份、请求 ID、有效期、状态确认及审计记录。多用户只能在明确授权下操作模拟设备。真实设备命令、飞控参数写入、自动解锁和真实路线下发均不实现；测试必须证明模拟操作无法作用于硬件。

失联、导航质量下降、数据不可信时展示告警及模拟安全状态，真实部署由独立飞控与经批准的安全程序负责。不可因云端恢复而自动清除安全告警或假设可以返航。

## 7. P0/P1：导航完整性与电磁环境风险

实现可解释的风险监测，不把异常直接认定为攻击。输入模拟或只读记录的 GNSS fix、精度估计、时间质量、接收机健康、飞控估计状态、IMU/姿态摘要以及链路丢包、时延和信号质量。分开显示通信异常、GNSS 异常、传感器故障和时钟异常。支持 synthetic position jump、time discontinuity、stale position、link outage 等测试 fixture。

输出 NORMAL / DEGRADED / UNTRUSTED / UNKNOWN 等状态及原因、数据年龄、置信信息、观测来源。报警与风险解除均保留审计；数据不足必须 UNKNOWN。不得生成虚假的可信位置或从风险监测输出直接控制真实设备。对定位欺骗和电磁干扰只做检测、证据保存、风险提示与安全停机演练。

## 8. P1：地面站辅助位置观察

固定站记录经授权的站点坐标、坐标参考系、时间、精度和校准状态；移动站记录自身位置及质量。站点可以记录接收到的遥测、人工可视观察、视频观察及对应时间，区分站点自身位置与设备位置。提供可插拔 ObservationProvider 接口，输出原始观察、来源、质量和不确定性。

V0.1 不将 RSSI 或站点坐标直接推算成可信无人机位置，不实现实际射频定位、跨站定位解算或失去 GNSS 后的自主导航；可展示合成观测与模拟真值偏差，用于研究观测可信度。未来真实辅助定位需要合法测量条件、独立标定、时钟与误差验证以及独立安全评审。

## 9. P1：视频观察和位置复核

视频与遥测分离传输；以 frame timestamp、device_id、session_id 关联，展示帧龄、遥测龄、同步偏差与来源。第一版用合成视频/已授权录制视频，支持同步回放、画面叠加位置质量、人工标记已知地标及观察记录。视频证据只能用于人工复核，画面与遥测矛盾时显示不确定，不自动推算真实地理位置或直接驱动飞控。禁止把视频识别结果当成经过验证的定位替代方案。

## 10. P1：地形及返航方案安全评估

使用合成 DEM 建立独立地形服务，支持坐标参考系、水平/垂直基准、栅格分辨率、数据来源、版本和 NoData 标记。用户可在模拟地图绘制正常巡视路线与候选返航路线，展示地形剖面、地形净空估算、地理围栏、限制区域和数据缺失风险。根据模拟场景可生成简单候选路线供比较，但不得自动下发；限制区域不可绕过，未知地形不得默认安全。

返航预览需区分已知起点、可信当前位置和模拟安全点。位置不可信、基准不明、地形缺失或安全条件不足时标记不可评估；不提供真实环境中的自主返航、动态绕障或 GNSS 失效后导航算法。DEM 不等于障碍物模型，建筑、电线、临时障碍需单独的数据与安全验证。路线仅供模拟及人工安全评估。

## 11. P2：历史事件与离线恢复

边缘端以 SQLite WAL + 明确事务策略记录重要遥测摘要、告警、操作审计与同步状态；有限队列和存储配额，重要未确认事件不静默删除。恢复后同步历史事件，中心唯一约束去重，只有持久化确认才进入可清理状态。实时新鲜数据不被历史积压阻塞；不补发历史操作请求。大文件/tus、对象存储及 DTN 留待后续，不影响 V0.1 主线。

## 12. 默认演示与验收

使用 3 个虚拟移动设备、2 个固定站、1 个移动站、模拟公网及局部网络，虚构位置和地形。Dashboard 显示地图、实时状态、链路健康、视频、导航可信度、站点观察、路线地形剖面及事件日志。提供故障按钮（仅仿真）。

验收至少包含：

- 云端一键启动，API、broker、数据库、仿真、Web UI 健康检查通过。
- 重复消息只产生一份有效记录，旧消息不能回滚实时状态。
- 断网时状态明确过期，恢复后历史事件入库且不重放操作。
- 位置跳变/时间异常可触发可解释风险提示，缺测为 UNKNOWN。
- 地面站观察保留来源、时间、不确定性；不被当作已验证机载位置。
- 视频与遥测不同步时可见告警。
- 合成 DEM 剖面可见，限制区/NoData/位置不可信使候选路线标记不安全或不可评估。
- 权限测试、模拟/真实设备隔离测试、ARM64 构建检查。
- 在固定模拟负载下记录端到端时延、状态更新频率、丢弃量、CPU/内存等基线；不将仿真结果宣称为真实飞行 SLA。

## 13. 工作阶段与交付

1. 检查仓库、现有文件、权限和环境；列出风险及假设。若空仓库，先创建 ADR、README 和 AGENTS.md（用户提供版本优先）。
2. 初始化 uv workspace、Compose、Dev Container、CI、许可证、最小 API 和 Dashboard。
3. 建立模拟设备 → MQTT → 中心 → WebSocket → 地图的完整可运行链路。
4. 实现状态新鲜度、幂等、模拟操作、审计和网络故障演示。
5. 实现导航完整性、地面站观察、视频时间关联。
6. 实现合成地形安全检查、路线与返航预览。
7. 实现有限历史事件同步、测试与文档。

每阶段执行测试并记录真实结果，不能声称未执行的测试通过。交付 make bootstrap/dev/demo/test/lint/build 命令、可运行演示、架构图、数据字典、威胁模型、已知限制和后续路线图。未明确授权不发布公开仓库、不推送远程分支、不创建付费云资源。

默认自行决定普通实现细节并写 ADR；遇到云厂商/预算、真实设备控制、实际运行区域、硬件采购、许可或安全边界改变，先询问项目负责人。第一轮任务：完成步骤 1–3 的最小闭环，再报告实际测试证据、阻塞及下一阶段计划；不要仅生成空目录。

## 第一阶段补充要求

请完整读取仓库根目录的 AGENTS.md 和 CODEX_PROMPT.md，将其作为 OpenFieldNet 项目的长期开发规范和总体研发任务书。

1. 检查当前仓库及云端开发环境。
2. 检查依赖版本、开源许可证及技术兼容性。
3. 建立 Python Monorepo、uv workspace、Docker Compose、Dev Container 和 GitHub Actions。
4. 创建总体架构文档及架构决策记录。
5. 建立 FastAPI、MQTT Broker、模拟设备、中心服务和 React Dashboard 的最小可运行闭环。
6. 在网页地图上展示虚拟无人机、固定地面站和移动地面站的实时状态。
7. 建立自动化测试、日志及基础性能监控。
8. 提供云端网页预览和启动方式。

本阶段不要一次性开发全部业务功能，也不要只创建大量空目录。优先保证系统能够真正启动、产生模拟遥测数据，并在网页中实时展示。所有模拟操作必须与真实硬件控制隔离。普通实现细节自行决定并通过 ADR 记录。遇到关键架构、安全边界、云服务成本或许可证问题时，可以向我提问。完成后汇报实际实现内容、测试结果、项目结构、已知问题及下一阶段开发计划。

项目负责人在启动对话中明确授权上传代码到 https://github.com/darkblue/OpenFieldNet 。
