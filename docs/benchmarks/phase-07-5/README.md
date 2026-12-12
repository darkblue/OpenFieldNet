# Phase 7.5 性能证据

MQTT 100 源短测在 GitHub Actions 上保留 mqtt-100.json 和 mqtt-100-acceptance.json。目标消息频率为每源 2 Hz。检查原始样本存储缺口 ≤1%、中心接收至提交 P95 ≤1000 ms 和 SQLite 重开后的投影一致性。门限是一轮隔离 CI 的回归预算。

| 软件负载 | 数据持久化或确认 | P50 / P95 / P99 | 恢复 |
| --- | ---: | --- | --- |
| MQTT → SQLite，100 源 × 2 Hz，60 秒 | 12,000 / 12,000 | 24.699 / 179.333 / 220.262 ms | SQLite 重开后投影一致 |
| MQTT → SQLite，100 源 × 2 Hz，600 秒 | 120,000 / 120,000 | 23.606 / 36.686 / 44.669 ms | SQLite 重开后投影一致 |
| 独立 PostgreSQL 17.12 历史归档，32 条/秒，600.048 秒 | 19,200 / 19,200 | 21.053 / 38.914 / 42.144 ms | 重启后 19,200 条仍可查询 |

MQTT 行使用中心接收至提交的同机测量。PostgreSQL 行使用合成输入进入归档队列至持久化确认的单调时钟，应用层回执在同机采样。该次 PostgreSQL 队列高水位 32/128，归档关系增长 21,176,320 字节，采集进程最后观测峰值 RSS 77,922,304 字节。机器可读工件包含原始资源样本。

[MQTT 60 秒工件](https://github.com/darkblue/OpenFieldNet/actions/runs/48875212114/artifacts/16569622121) · [MQTT 600 秒工件](https://github.com/darkblue/OpenFieldNet/actions/runs/48875212114/artifacts/16569203775) · [PostgreSQL 工件](https://github.com/darkblue/OpenFieldNet/actions/runs/48876412633/artifacts/16568769800)

软件计数器实验使用独立 SQLite。云端工作区运行了 2,048 个普通计数器事务，2,048 个事务提交。固定读快照时，WAL 7,101 页中 0 页可检查点。释放读快照后全部完成检查点。整理后保留 2,048 个请求身份、0 条详细回执，早期重复请求保持幂等。WAL 高水位约 27.9 MiB，数据来自单次软件实验。脚本另行记录响应耗时与提交耗时。 [独立跑次的 CI 证据](https://github.com/darkblue/OpenFieldNet/actions/runs/48913460625/artifacts/16589832746)

~~~sh
uv run --locked --all-packages python scripts/check_phase75_counter.py --output .local/phase75-counter.json
~~~

一小时合成负载和 24／72 小时板卡负载尚无本阶段结果。100 源的一小时实验可按每源 0.5 Hz 运行，以符合每个身份至多 1,800 条的实验配置。该配置生成独立原始报告。

~~~sh
uv run --locked --all-packages python scripts/benchmark_matrix.py --nodes 100 --rate 0.5 --seconds 3600 --output .local/phase75-mqtt-hour.json
~~~

发布/接收端原始台架报告由项目负责人实际执行后导入 Review。同一物理运行的原始证据应保存在受控位置，报告索引记录软件来源、范围和运行结果。24/72 小时、外设、Xbox 和实际无线环境指标需要独立证据。
