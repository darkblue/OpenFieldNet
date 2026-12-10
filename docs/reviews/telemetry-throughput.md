# 100 节点遥测写入优化

原实现逐条提交遥测；每条写入还分开查询上一条观测和上一条风险签名。中心的单工作线程在同步突发下填满了 128 条遥测队列。详见 [ADR 0007](../adr/0007-bounded-telemetry-batches.md)。

现在中心在没有等待计时器的情况下每次取最多 32 条，使用 PostgreSQL/SQLite 的批量 INSERT 和 UPSERT，在同一事务处理遥测历史、最新状态和风险事件。遇到同设备或消息 ID 时按到达顺序分组，使重复去重和迟到事件规则保持一致。遥测队列允许最多 512 条待处理消息，按 8 KiB 的单条上限约 4 MiB 原始负载。满队列计数保留。操作回执继续使用独立优先队列，站点观测使用批量写入。

## 同机 MQTT 复测

使用真实 Mosquitto、每节点独立 mTLS 连接和实际中心写入器。数据库为 SQLite，发包采用同步轮次，每个来源发送一个重复副本并故意延后一个原始包。基线使用提交 `c00b61a` 的中心代码，并挂载等价的提交计时。优化版使用 `df9fd2e`。中心收件至提交只统计已持久化原始包。吞吐按发包窗口计算。

| 100 节点负载 | 原始包入库 | 入库吞吐 | 队列丢弃（含副本） | 中心收件至提交 P50 / P95 / P99 |
|---|---:|---:|---:|---:|
| 优化前，2 Hz × 5 秒 | 918 / 1,000 | 183.6 条/s | 114 | 151.4 / 307.4 / 361.5 ms |
| 优化后，2 Hz × 5 秒 | 1,000 / 1,000 | 200.0 条/s | 0 | 21.1 / 70.1 / 79.4 ms |
| 优化后，5 Hz × 15 秒 | 7,500 / 7,500 | 500.0 条/s | 0 | 18.3 / 48.1 / 85.4 ms |
| 优化后，5 Hz × 45 秒 | 22,500 / 22,500 | 500.0 条/s | 0 | 21.3 / 38.0 / 64.1 ms |

配对样本中，采集至中心收件 P95 为 523.6 → 570.0 ms，包含刻意延后投递的样本。改善集中于中心入库阶段。优化版三组分别验证 100 条重复被去重、100 条乱序原始包仍入库，重新打开数据库后当前投影一致。

在开发 PostgreSQL 的会话临时表验证了 100 台设备、400 条唯一事件的批量落库，确认重复被拒绝、迟到事件进入历史而当前状态和风险事件没有回退。临时表用时 0.202 秒，该检查用于 SQL 方言和一致性，不能推算生产持久化吞吐。PostgreSQL 持久化负载、长时间压测和浏览器高并发仍需分别采样。

```sh
uv run --locked --all-packages python scripts/benchmark_matrix.py --nodes 100 --rate 5 --seconds 15 --output /tmp/openfieldnet-throughput.json
docker compose exec -T api python - < scripts/check_postgres_batches.py
```

[原始配对基线](../results/telemetry-throughput-before.json) · [优化后同负载](../results/telemetry-throughput-after.json) · [更高频负载](../results/telemetry-throughput-stress.json) · [45 秒复测](../results/telemetry-throughput-extended.json) · [Compose 和 ARM64 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48450929904)

提交 `df9fd2e` 的完整 Compose CI 通过。验收包括 47 项 Python 测试、7 项端到端测试、PostgreSQL 批量写入、Broker 与中心重启，以及原生 ARM64 构建。
