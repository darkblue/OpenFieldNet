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

同一候选 8968511 的 Cloud push 与 PR 各执行一次完整 pytest，累计 runner 时间 622 秒。Native 两架构又各执行一次完整 pytest，连同升级制品及回读审计再用 721 秒。该组总计 1,343 runner 秒，尚未计入 SITL 等专项。原的 Cloud acceptance 在 bootstrap、demo、review 中有三次 npm ci，两个真实 Compose 环境构建。真实浏览器分组和模拟器验收有各自的被测接口，都保留。[Cloud push](https://github.com/darkblue/OpenFieldNet/actions/runs/50539682073) · [Cloud PR](https://github.com/darkblue/OpenFieldNet/actions/runs/50539690240) · [旧 Native](https://github.com/darkblue/OpenFieldNet/actions/runs/50539682046)

## 取舍及覆盖

- 原有业务断言没有直接删除。CRSF 的容量保护和连接代际判断从一个函数拆开，容量保护和 SQLite 争用恢复复用于三协议。CRSF 正常和 SIGKILL 分开计数并保留一秒软件回归。三协议新增批量持久化水位和超过五秒输入长度的 SIGKILL 试验。
- phase76 与 phase77 文件变更为地面归档时钟及记录器分卷两个功能模块。原 NMEA/UBX/CRSF/MAVLink 解析、波特率、签名与来源、隐私投影、回放、中心入库、清理租约、升级前后字节检查保留。
- L1 将 timed PTY、异步采集跨度及会等待的文件分卷试验移至完整回归。正常功能和异常用例仍进 L2。Native smoke 保留机型、平台依赖、Linux 串口与文件权限、SQLite、安装及站点测试。正式 Native 的双架构升级脚本保留，平台无关全量在 AMD64 一次执行。
- 合并 Cloud 浏览器环境。Docker 使用原 review 构建选项并先后运行原通用与回放配置；权限、MQTT、PostgreSQL、重启脚本保留。现有 PX4/ArduCopter、Zenoh、客户端媒体、吞吐压力和持续 PostgreSQL 入口由触发矩阵调用。
- 历史基线缓存方案评估后仅缓存锁定依赖。直接缓存带包内自校验的历史候选无法单独证明构建来源、解释器兼容性和外层索引身份。L4 继续从固定提交重新组装历史升级夹具，并验证当前 Run/Attempt 的候选。
- 本次无法读取旧分支保护的管理员接口。已有 acceptance 名称保持稳定，仓库的保护设置没有被更改。实际控制器及树莓派 UART、重启、断电、24/72 小时运行保持 NOT_RUN。

[触发矩阵、本地命令和发布门槛](../development-ci.zh-CN.md)
