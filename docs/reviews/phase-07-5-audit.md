# Phase 7.5 基线审计

审计对象为 main bfead5421309a224cb374d77f886c173de82286e01bca155a502a494148a4a03。开始时没有开放 PR。Phase 7.4 经 PR #16 合并；PR #17 更新了 GitHub Actions 的 Node.js 运行时。已阅读 AGENTS、CHANGELOG、KNOWN_ISSUES，以及台架、通信、事务、回放和边缘安装相关源码。

| 面向 | 现有实现及差距 |
| --- | --- |
| 零接触审计 | 云端工作区底层磁盘已满。使用 GitHub 源码和 Actions 检查，保留原有树莓派报告和运行环境。 |
| LAN CLI | MQTT/可选 Zenoh、mTLS、实验 UUID、两种接收身份、256 条接收队列、逐条 SQLite 事务、重放/保留过滤。实际单向时延与 RTT 为空。接收数量没有对应的发布序号集合，中心也没有原始报告导入。 |
| 通信工作台 | Communication Quality、Coverage、事务、延迟工作台和 Flight Review 读取 Phase 7.4 的合成 JSON；尚无台架报告列表、接收节点筛选或分节点资源证据。 |
| 计数器可靠性 | SQLite 内登记幂等请求、写入普通计数器与持久化回执。No-wait 测试分别记录返回及后台完成。持久化请求身份仍随数量增长，保留策略必须与重放风险共同评估。 |
| 基准 | Phase 7.4 100×2 Hz、60 秒记录 12000/12000，收件至提交 P50/P95/P99 为 26.624/147.903/256.859 ms。现有工作流上传原始结果并检查命令完成，缺少独立的性能门槛判定。 |
| 边缘与媒体 | 原生 AMD64/ARM64 离线候选包、Phase 7.2 安装收据和回滚路径可直接复用。媒体服务独立；实际 UVC、24/72 小时和真实局域网证据需由设备操作者提交。 |
| SITL 与 GCS | 基线 ArduCopter 工作流成功。PX4 初次运行在 Chromium 依赖安装中遇到第三方软件源 HTTP 403。重跑后，原生 SIH、容器 Chromium 遥测及双 SITL 中心检查均通过。 |
| GitHub CI | Cloud telemetry、Scale、ArduCopter、QGC RTSP、Edge、Media、Transport 基线运行通过。 |

基线证据 [CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48871636799) · [PX4](https://github.com/darkblue/OpenFieldNet/actions/runs/48871636823) · [原始 100 节点产物](https://github.com/darkblue/OpenFieldNet/actions/runs/48863910330/artifacts/16564237050)。
