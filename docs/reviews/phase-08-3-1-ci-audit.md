# Phase 8.3.1 测试与 CI 审计

基线为 main 的 bafd914，PR #30 已合并。生产软件版本维持 0.8.3。

## 优化前

| 范围 | 测试定义 | 展开用例 | 本地 JUnit 累计用例秒数 |
| --- | ---: | ---: | ---: |
| Python 单元 | 69 | 83 | 6.66 |
| Python 集成 | 144 | 239 | 33.76 |
| 其中 Edge 集成文件 | 110 | 181 | 27.14 |
| 全部 Python | 213 | 322 | 40.41 |

全量 pytest 墙钟 41.85 秒，322 通过。最慢的是 CRSF PTY 生命周期 4.24 秒、三协议并行及 MAVLink 恢复 3.73 秒、CRSF 封存不可变 2.48 秒、GNSS 两种波特率的正常 PTY 分别 2.39 和 2.32 秒。时序与平台验证都属于有效测试。

同一候选 8968511 的 Cloud push 与 PR 各执行一次完整 pytest，累计 runner 时间 622 秒。Native 两架构又各执行一次完整 pytest，连同升级制品及回读审计再用 721 秒。该组总计 1,343 runner 秒，尚未计入 SITL 等专项。原 Cloud acceptance 在 bootstrap、demo、review 中有三次 npm ci 和两轮 Compose 构建。浏览器分组和模拟器验收针对各自的被测接口，继续保留。[Cloud push](https://github.com/darkblue/OpenFieldNet/actions/runs/50539682073) · [Cloud PR](https://github.com/darkblue/OpenFieldNet/actions/runs/50539690240) · [旧 Native](https://github.com/darkblue/OpenFieldNet/actions/runs/50539682046)

Playwright 现有五份配置共收集 33 个用例，其中通用 9、历史回放 19、ArduCopter 审查 3、媒体 1、PX4 SITL 1。媒体用例在 WebRTC 与 SRT 两个环境执行。浏览器清单按配置收集，SITL 构建、MQTT/Zenoh、PostgreSQL、离线安装和候选回读是工作流场景，分别统计。

## 三轮本地实测

云端 Linux x86_64、3 个可见逻辑 CPU、Python 3.12.14、uv 0.13.9。`python3 scripts/benchmark_ci.py <空目录>` 保存每轮 JUnit、duration 日志和汇总 JSON。冷缓存使用空依赖缓存和新虚拟环境。热缓存复用依赖缓存并创建新虚拟环境。增量复用虚拟环境，用实际 Git 差异模拟一次 Dashboard 地图修改，分类器只选择浏览器专项。下列用例数量依据每轮 JUnit，时间为墙钟秒数。

| 测量 | 依赖同步 | 快速测试（209 定义／328 例） | 全量 Python（221 定义／343 例） |
| --- | ---: | ---: | ---: |
| 冷缓存 | 2.307 | 23.954 | 52.388 |
| 热缓存 | 0.115 | 23.401 | 51.744 |
| 普通增量 | 0.032 | 19.897 | 51.661 |

每轮 328 个快速用例及 343 个完整用例均通过。完整 Python 增加到 93 个单元用例及 250 个集成用例。Native 选集从原来 Edge 集成文件中的 181 个用例，扩大到 196 个相关用例，包含独立站与新统一协议采集契约。每轮保留 15 个完整套件专属时序用例。增量计时覆盖 Python 及路由，浏览器和其它重型专项计时以 Actions 为准。

没有开放 PR 的新 L1 push 实测 job 占用 26 runner 秒，工作流含排队 31 秒。作为旧默认 push 工作量的参照，旧 Cloud push 三个 job 共用 328 runner 秒。旧 push 包含后来转交 PR 的浏览器、ARM64 和数据库检查。这些数据说明普通 push 等待变化，仓库整体资源下降 30%～50% 的目标仍需在合并后用等长采样周期与同类提交分布验证。[L1 实测](https://github.com/darkblue/OpenFieldNet/actions/runs/50544221288)

## 取舍及覆盖

- 原有业务断言没有直接删除。CRSF 的容量保护和连接代际判断从一个函数拆开，容量保护和 SQLite 争用恢复复用于三协议。CRSF 正常和 SIGKILL 分开计数并保留一秒软件回归。三协议新增批量持久化水位和超过五秒输入长度的 SIGKILL 试验。
- 安装和媒体测试明确设置被测磁盘容量并验证空间不足时的失败；并发去重试验给 SQLite 锁充足等待时间，已有零等待返回未确认试验继续单独执行。业务阈值及代码保持一致。
- phase76 与 phase77 文件变更为地面归档时钟及记录器分卷两个功能模块。原 NMEA/UBX/CRSF/MAVLink 解析、波特率、签名与来源、隐私投影、回放、中心入库、清理租约、升级前后字节检查保留。
- L1 将 timed PTY、异步采集跨度及会等待的文件分卷试验移至完整回归。正常功能和异常用例仍进 L2。Native smoke 保留机型、平台依赖、Linux 串口与文件权限、SQLite、安装及站点测试。正式候选仍在两种架构分别执行完整 Python 和离线升级校验。
- 合并 Cloud 浏览器环境。Docker 使用原 review 构建选项并先后运行原通用与回放配置；权限、MQTT、PostgreSQL、重启脚本保留。现有 PX4/ArduCopter、Zenoh、客户端媒体、吞吐压力和持续 PostgreSQL 入口由触发矩阵调用。
- 历史基线缓存方案评估后仅缓存锁定依赖。直接缓存带包内自校验的历史候选无法单独证明构建来源、解释器兼容性和外层索引身份。L4 继续从固定提交重新组装历史升级夹具，并验证当前 Run/Attempt 的候选。
- 本次无法读取旧分支保护的管理员接口。已有 acceptance 名称保持稳定，仓库的保护设置没有被更改。实际控制器及树莓派 UART、重启、断电、24/72 小时运行保持 NOT_RUN。

[触发矩阵、本地命令和发布门槛](../development-ci.zh-CN.md)
