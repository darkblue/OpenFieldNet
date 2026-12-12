# Phase 7.6 研发与恢复验收报告

## 交付范围

本轮交付地面试验的只读记录、原始证据封存、分卷转换、历史主题选择、时钟诊断和逐卷复核。部署使用[三板操作手册](../deployment/phase-07-6-data-recorder.zh-CN.md)，时钟试验另见[固定台架步骤](../deployment/time-reference-bench.zh-CN.md)。[基线审计](phase-07-6-audit.md)、[架构决策](../adr/0021-bounded-historical-evidence.md)、[容量与索引](../architecture/extended-history-archive.md)、[时间含义](../architecture/time-evidence.md)与[原始软件测量](../benchmarks/phase-07-6/README.md)分别归档。

## 工作区恢复记录

恢复时远端 main 为 f6234be，Phase 7.6 分支为 6a23124，无开放 PR。实际工作树为 OpenFieldNet-phase75，另一个 Phase 7.4 工作树保留。git status、git diff、git diff --cached、git log 和对象连通性检查确认本地 aef47d9 已提交但未推送，另有五个未跟踪的测量文件。相对 main 的两次提交改动 28 个文件。没有进行中的合并、变基、拣选、索引锁或运行中的测试。保留四个既有预览和测试服务。核对历史 pytest 和 Playwright 日志后，确认两份日志后仍有源文件变更。

五份 JSON 经解析核对后提交为 2fd0cef，按原分支快进推送。没有重置、强推、删除工作区文件、改动板卡服务或重做原始压测。独立临时目录完成恢复回归。按手册试跑时首次导出发现时钟内的启动 UUID 不能由标准 JSON 编码器直接转换。375ea12 改为在生成分析点时使用模型 JSON 模式，并将带真实类型的时钟、启动会话及附件索引纳入导出回归。原封存样本经重复导入和导出校验通过。见[复核结果](../benchmarks/phase-07-6/recorder-smoke.json)。

## 程序与证据

- 记录器复用 LinuxProvider 和 SQLite Journal，支持手动事件、设备状态、网络计数、资源数据、可选只读串口、附件及独立清单。原始录像和授权日志保留在私有原件包。导出 ZIP 仅包含选定范围的派生结果与索引。
- NMEA 按主题分开，保留校验结果、原始行引用、信号标识和接收机日期。GSA 的 DOP 在每句仅计一次。GSV 的每颗卫星独立列出。未知时间使用原件顺序，禁止近期位置补点。多主题日志复用既有解析器，分别投影姿态、状态、速度、事件、接收机和定位诊断。
- Ground Review 在 Flight Review 内提供分卷选择、历史指标分布、诊断曲线、原件重复提示与 Clock Quality。可按来源、固件、条件和时钟质量筛选。时间映射需匹配有效区间、时钟和误差阈值。未知偏差留空，设备报告同步不构成精度认证。
- SQLite 仅对新插入的分卷建立派生身份。不同配置保留独立记录。旧版随机会话保留原状。缺失位置与连续时间段分别处理。原始事件、轨迹参考和信号统计分开保管。未新增实时发布、设备指令、任务执行或信号预测接口。

## 软件验证

本地 Python 3.12.14、x86_64 Linux。执行 .venv/bin/pytest -q，修复后 136 项通过，1 条 Starlette TestClient 与 httpx 弃用告警。Ruff check、format --check、mypy 通过。TypeScript 检查和 Vite 构建通过，仍有大分块告警。隔离本地 FastAPI、模拟 MQTT、独立 SQLite 和 Chromium 的 playwright.flight.config.ts 通过 9 项，用时 22.6 秒。最后的服务器序列化修复另由 Python 回归与云端工作流验证。模拟浏览器输入和软件样例不能证明硬件可用。

| GitHub Actions | 证据范围 |
|---|---|
| [Cloud 2fd0cef](https://github.com/darkblue/OpenFieldNet/actions/runs/48969131019) | 成功。pytest 136 项、两组浏览器各 9 项、PostgreSQL 故障恢复和架构检查 |
| [Native Edge](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130967) | 成功。两种原生 Linux runner 的 wheelhouse、离线安装、回滚、容器及记录器采样和 ZIP 校验 |
| [PX4 SIH](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130923) | 成功。新生成的 ULog 和 TLog 经主题投影，ULog 中包含 288 条姿态及 293 条局部位置主题样本 |
| [ArduCopter SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130966) | 成功。新生成 DataFlash 和 TLog 解析、复核及多站回归 |
| [修复后 Cloud](https://github.com/darkblue/OpenFieldNet/actions/runs/48969676256) 和 [修复后 SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48969676268) | 2969166，含时钟 JSON 修复。两项工作流均成功 |

可下载[原生 ARM64 包](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130967/artifacts/16614851775)和[原生 AMD64 包](https://github.com/darkblue/OpenFieldNet/actions/runs/48969130967/artifacts/16614317874)。其输入为 2fd0cef，阶段 7.6，Edge 版本 0.1.0，后续修复仅涉及中心分析与测试。包内使用构建号和提交区分同版本产物。[CI 摘录](../benchmarks/phase-07-6/actions.json)包括上传 ZIP 的 SHA-256。包内另有文件校验清单。候选包 UNSIGNED，下载受 GitHub 仓库权限和保留期限限制。

## A01 至 A24

下表 PASS 只覆盖该行注明的软件范围。未安排的硬件与第三方 GUI 试验不计入通过数。

| 项 | 状态 | 覆盖范围 |
|---|---|---|
| A01 | PASS | 授权格式的合成 NMEA，原件摘要与行审计 |
| A02 | PASS | GGA、RMC、GSA、GSV、GST 的有效、缺失、无定位、校验失败及多星座样本 |
| A03 | PASS | 同源重复上传、不同会话的相同派生身份、内容冲突 |
| A04 | PASS | 配置变更和转换器版本变更均生成独立派生 ID，保留原件摘要、转换器标识和配置摘要 |
| A05 | PASS | 三种日志格式的独立主题及各自时段，见 CI 原始投影计数 |
| A06 | PASS | 高度缩放及参考，坐标存在但定位依据缺失时保持未知 |
| A07 | PASS | 午夜、闰秒、回跳、启动毫秒值回退及异常退出 |
| A08 | PASS | GPS 与 UTC、时钟未知、跨启动、区间外和误差超限拒绝关联 |
| A09 | PASS | 无定位、间断和重启断开历史轨迹 |
| A10 | PASS | 概览保留异常行和相邻边界 |
| A11 | PASS | 逐卷统计、分布计数、浏览器曲线与地图联动 |
| A12 | PASS | 重复身份检测，派生版本保留，比较按会话独立 |
| A13 | PASS | 信号键、卫星标识、单位与设备条件隔离 |
| A14 | PASS | 10 Hz 合成 1 小时和 4 小时历史，36,000 与 144,000 条，8 与 29 卷 |
| A15 | PASS | SQLite 分页首批共 4,000 与 14,500 行，完整扫描行数相符，完整性 ok。另用 102 条记录分 3 卷，重复提交 3 次均识别，49 到 50 秒查询命中前两卷且保留边界 GAP |
| A16 | PARTIAL | 测试 WebM 和 TLog 附件与摘要通过，长时间真实录像未执行 |
| A17 | PASS | 清单、原件、工作目录与 ZIP 校验，篡改拒绝 |
| A18 | PASS | 历史 KML、KMZ、GPX、GeoJSON、CSV、JSON、ZIP 和浏览器 PNG |
| A19 | PASS | 原有软件回归，短时 PostgreSQL 故障恢复不代表持续负载 |
| A20 | NOT_RUN | 未收到本轮三台实体板卡原始报告，软件采样单列 |
| A21 | PASS | 离线 Review 授权及回放隔离，硬件接口仅显式只读 |
| A22 | PASS | AMD64 和 ARM64 原生云端 runner，不含树莓派实机验证 |
| A23 | PASS | 配额、重复内容冲突、非法归档路径、压缩和 CSV 公式边界 |
| A24 | NOT_RUN | Windows 下 Mission Planner 与 QGroundControl 历史文件 GUI，见[人工验收单](../deployment/phase-07-6-windows-review.zh-CN.md) |

## 尚待实证

三台 Pi、USB 摄像头、Xbox、移动试验、物理飞控、GNSS、PPS 和局域网/有线授时均无本轮实机结果。云端 Linux 的 system、chrony 和 ptp 探测为 UNAVAILABLE。历史日志的物理采样完整性、未来版本兼容和实际时钟精度不得外推。实测下一步是等待现有长测完成，分配新目录，先做静态采集和原件复核，再开展有乘员的获准地面试验。

当前按卷浏览和导出。自动跨卷播放、长录像滚动管理、持续并发数据库压力、Parquet/DuckDB、签名与三维回放尚未交付。原始飞控日志仍受大小和采样上限约束。不要把历史文件内的样本数当作原始设备采样总数。
