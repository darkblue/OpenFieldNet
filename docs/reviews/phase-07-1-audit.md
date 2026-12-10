# Phase 7.1 基线审计

基线为 main 的 `d62a1b06bcce63ba2a67401809af8033f745171a8189a071477307d696cf21d7`（PR #11）。本地使用 Python 3.12.14，执行 `uv sync --locked --all-packages` 和 `pytest -q`，67 项通过，Starlette 发出一项已有弃用告警。主分支独立边缘、云端、PX4 和 ArduCopter 工作流成功，详见对应运行记录。

| 范围 | 基线实现 | Phase 7.1 发现或剩余工作 |
| --- | --- | --- |
| 独立运行与故障 | Edge wheel、Linux/Mock Provider、诊断服务器、HTTPS 与可选媒体探测已运行；站点沿用 MQTT 与独立会话。 | tick 内同步 HTTPS/外部工具会拖延归档；没有每项最后有效时间。存储状态每轮被磁盘阈值覆盖，掩盖持续写入错误。 |
| SQLite 与 MQTT | WAL、行数配额、FIFO、中心事务提交后 ACK，独立 archive 表与路由；站点 receipt 继续使用原有表。 | 超限仅有进程内计数；磁盘保护静默；未确认占满配额无结构化统计；缺少 WAL 大小、持久化时间和保留窗口。 |
| 来源与控制隔离 | 原始 MAVLink、SITL 与回放各走现有路由；Edge MQTT 只发布独立历史主题；中心仅接收 MOCK/LINUX 容器。 | 验证嵌套 REPLAY 证据不改变中心当前设备视图。 |
| USB、GNSS、媒体 | 显式只读 tty，PTY 验证；GNSS 只有归档 JSON；Linux 枚举视频节点，独立 MediaMTX 和可选 FFprobe/GStreamer。 | 空读、拒绝访问与热插拔差异需明确；增加静态 NMEA 和 UVC 能力；实体 USB/摄像头无云端结果。 |
| 平台、安装与验收 | 原生 amd64/arm64 CI、pip 离线 wheelhouse、单 wheel 升级/回滚、systemd 用户单元、参考机采样。 | 缺少预检、阶段化验收、版本化整包清单和签名；物理板卡时长、功耗、驱动、系统服务待台架。 |
| 第三方与容量 | PX4/ArduCopter SITL、MQTT 与实验 Zenoh、回放解析和坐标配准已有自动化证据；Mission Planner 仍在人工路径。 | 保留已有回归；用短时 PostgreSQL 故障试验补齐持久化证据；持续压测仍单列。 |

先增加运行时边界、状态与容量回归，保持版本 1 配置和 Station schema；随后补齐只读外设、安装包和验收工具；最后执行本地和原生 CI，分别记录云端能力与台架待测项。

[PR #11](https://github.com/darkblue/OpenFieldNet/pull/11) · [独立边缘](https://github.com/darkblue/OpenFieldNet/actions/runs/48671631579) · [云端](https://github.com/darkblue/OpenFieldNet/actions/runs/48671631490) · [PX4](https://github.com/darkblue/OpenFieldNet/actions/runs/48671631563) · [ArduCopter](https://github.com/darkblue/OpenFieldNet/actions/runs/48671631765)
