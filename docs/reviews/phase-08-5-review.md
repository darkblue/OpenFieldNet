# Phase 8.5 实机集成与监视验收

基线 main 为 `89f7ca77ad2e42fbb0e6b69f0abbb84fdda233361b72e439e86fcd60987c8139`，软件 0.8.4，公开 Preview 为 `v0.8.4-preview.1`。基线原生构建为 [50561403257](https://github.com/darkblue/OpenFieldNet/actions/runs/50561403257)。候选软件版本为 0.8.5，开发阶段 8.5，保持协议及数据库 Schema。基线检查另见[审计](phase-08-5-baseline.md)。

| 编号 | 实现与软件证据 | 物理状态 |
|---|---|---|
| 001 | 复用收据及维护锁。台架校验运行进程、配置、启动 ID、安装与运行构建。候选 Native 门禁运行离线安装和 0.8.4 往返试验 | NOT_RUN |
| 002 | `scripts/edge_field.py` 扩展原有 Level 0–4、plan、verify 与补充报告，保持核心时长和采样条件 | 两台 4B 72h、3B 24h NOT_RUN |
| 003 | `bench_inventory.py` 汇总 GNSS、CRSF、MAVLink、Remote ID。授权来源、共享目录、重复串口、运行和 SQLite 独立判定 | UART、BLE、USB NOT_RUN |
| 004 | 利用既有 boot-report，核对配置、同一 boot 的启动、首次有效同步证据及可见首次登录 | 无登录启动和真实重启 NOT_RUN |
| 005 | 保留现有持久化、原始分卷、重建和保留保护。独立采集器补充已同步水位、超过 5 秒计数和索引完整性 | 真实断电、SD/SSD 写量与持续 5 秒窗口 NOT_RUN |
| 006 | 中心现有 API 和界面显示中心到达年龄、源端未验证年龄、同会话缺口、历史待确认。保留历史与当前状态隔离 | 三节点现场中心/边缘链路 NOT_RUN |
| 007 | 复用现有 MediaMTX/WHEP/Viewer OSD，并提供物理科目流程 | 摄像头、验证过的时间锚点、媒体跨主机中断 NOT_RUN |
| 008 | 保留旧 ZIP 与报告，新增选填 Schema 1、SHA-256 成员清单及已有 Hardware Acceptance 页面摘要 | 实机报告导入及三节点现场汇总 NOT_RUN |
| 009 | TLS 版本下限、既有独立身份和 ACL、只读公钥元数据。测试与缺口见安全矩阵 | 实机无线/介质与生产吊销 BLOCKED 或 NOT_RUN |
| 010 | 仿真快照受限更新、序列缺口、过期处理、中心最老队列年龄、独立确认 | 实际 LAN 中断恢复 NOT_RUN |

## SEC 和 NET

| 科目 | 软件验证与范围 |
|---|---|
| SEC-01 | `test_bench_tls.py` 私有回环证书、合法 TLS 1.2+、证书链/CN/指纹检查 |
| SEC-02 | 同一回归拒绝未知 CA、过期客户端证书、主机名不符、匿名与 TLS 1.1 |
| SEC-03 | 保留端到端 Broker ACL 验证 `scripts/edge_history_lab.py` 和业务消息主体校验 `test_ingestion.py` |
| SEC-04 | `test_ingestion.py` 检验乱序、错误主题身份、跨源、过期、世代和回放隔离 |
| SEC-05 | 私有测试检查 CRL 后的新握手与替换凭据。生产 Broker 的即时撤销保持 BLOCKED，涵盖已连接会话的处置需单独验收 |
| SEC-06 | 独立 MQTT 历史恢复实验及 Python 历史测试覆盖本地队列和应用确认。物理中断资格 NOT_RUN |
| SEC-07 | 使用现有浏览器、中心认证和媒体读路径回归。物理媒体路径及跨主机 HTTPS 配置 NOT_RUN |
| SEC-08 | ZIP 白名单、摘要校验、拒绝篡改、队列边界与证书脱敏。实机接入模式 NOT_RUN |
| NET-01 | 4096 条同等合成输入，中心等待容量 512，八个来源均保留最新序号 |
| NET-02 | 现有通信故障回归与新增陈旧快照拒绝。现场网络的延迟、丢包和首条恢复证据 NOT_RUN |
| NET-03 | 新旧及错会话、错误主题、跨源和过期反例。数据库继续判断世代/会话/序列 |
| NET-04 | `test_confirmation_is_handled_before_backlogged_telemetry` 及独立历史待确认机制。无无限共享资源保证 |
| NET-05 | 串口解析错误与原始字节恢复的现有回归，中心 Schema 和 TLS 验证拒绝无效输入。原件不填补缺失字节 |
| NET-06 | 现有归档完整性、隔离断网恢复、幂等确认和历史/实时隔离。物理本地采集 NOT_RUN |
| NET-07 | 八个来源的同负载软件队列对照。共享服务仍可能有资源竞争 |
| NET-08 | 保留 TLS、ACL、认证与证据白名单。真实网络条件单独取证 |

## 软件测量

`make test` 基线 361 通过。候选本地一轮 367 通过，62.08 秒。两轮均有一个既有 Starlette 测试客户端弃用警告。[合成压力原始记录](../benchmarks/phase-08-5/queue-pressure.json)可用 `uv run --locked --all-packages python scripts/benchmark_phase85_queue.py` 重复。

在同一进程中暂停消费者，交替提交八个来源的 4096 个快照，之后统一出队。旧 FIFO 拒绝 3584 个，所有来源最终出队序号都是 64。候选替换 3584 个，各来源到达最终序号 512，容量仍为 512。该轮旧/新入队及出队分别约 7.2 和 123.5 ms，RSS 高水位分别 59060 和 59316 KiB 包含解释器、依赖及输入。候选只扫描同一来源的待处理快照。满队列保护和限定来源计数仍有 CPU 成本。样本范围只包括本机数据结构，跨节点 AoI、网络延迟、Broker 吞吐、实际丢包、共享数据库压力和长期存储写入均不能由这一轮推出。

在 AMD64 隔离环境中，GNSS、CRSF、MAVLink 三条合成 PTY 负载并行约 6 秒，三路原始字节全部一致。原始读取至同步的最大值分别约 457、479、470 ms，每路 15 次水位采样。进程 SIGKILL 后，三路原始前缀和 SQLite 完整性均通过检查，仍分别缺失 760、3960、945 字节。恢复耗时分别约 0.32、0.60、0.38 秒。24 次 localhost TLS 1.3 双证书握手和小消息读取均成功，单次总耗时 2.55–12.36 ms，进程累计 CPU 0.112 秒。[正常原始测量](../benchmarks/phase-08-5/loopback-and-pty.json) · [异常退出测量](../benchmarks/phase-08-5/pty-sigkill.json)

[一次云端并行 SIGKILL 回归](https://github.com/darkblue/OpenFieldNet/actions/runs/50820427154/job/156841638239)记录 CRSF 发送 273000 字节、恢复 261240 字节，且原始前缀不匹配。该次结果保持 FAIL。对应修订确保测试 PTY 的短写完整送入，限制调度暂停后的补发突发，并输出首次字节不一致偏移。另在真实只读采集路径把非阻塞暂时无读数据与串口独占失败区分开，保留当前连接世代。既有负载字节数、前缀完整性与五秒阈值保持。一次失败的精确字节丢失位置和触发原因仍需原始记录复核。

台架采集器的长期证据采用起止快照，需结合原始分卷和日志排查中间缺口。真实断电没有测量。原始持久化目标仍为 5 秒，任何报告发现超限独立失败。各台物理状态均为 NOT_RUN。

## 候选与现场

候选的原生 CI 及 SHA-256 由本 PR 的 Native Edge 工作流生成，以该 run 的 commit、Run Attempt 和摘要为准。候选制品为 UNSIGNED。现场依[中文手册](../deployment/phase-08-5-hardware-acceptance.zh-CN.md)下载并作独立校验。待三台设备分别签收实际证据后再汇总，不覆盖先前失败。Phase 8.6 可基于实机证据复核 PKI 吊销运营、视频源端元数据关联和存储介质写入。
