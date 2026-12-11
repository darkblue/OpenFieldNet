# Phase 7.2 台架结果

| 参考设备 | 负载 | Level 0–3 | Level 4 | 待提供 |
| --- | --- | --- | --- | --- |
| Raspberry Pi 3 Model B 1 GB | Lite 本地 Runtime 与用户服务 | NOT_RUN | NOT_RUN | 24 h、150 MB Agent RSS 及 350 MB cgroup 合计目标的实机证据 |
| Raspberry Pi 4 Model B 8 GB | Standard 本地 Runtime 与用户服务 | NOT_RUN | NOT_RUN | 300 s、72 h、资源增长与服务状态 |
| Raspberry Pi 4 Model B 8 GB | 可选外设、SSD、独立媒体 | NOT_RUN | NOT_RUN | 各外设结果、实际媒体负载及独立长跑 |

本次云端没有物理参考板。云端采样和工具反例可验证报告格式与判定，结果始终标为 NOT_RUN。后续按每轮候选包、配置摘要、板型、工作负载和开关服务分别记录证据。本目录不存储原始凭据或未经脱敏的台架系统日志。

[命令与导入格式](../../deployment/phase-07-hardware-bench.md)

## 原生云端资源样本

第一次原生矩阵在 Ubuntu 24.04 runner 上分别用 40 次 MOCK 采样、0.1 s 周期执行机器人和通用站点配置。采样从进程启动开始，无实际树莓派、摄像头或 GNSS。镜像字节数由 Docker inspect 报告，站点镜像另含 MAVLink 依赖。

| 架构／角色 | 首次看到 SQLite | CPU 平均，占一核 | RSS 峰值 |
| --- | ---: | ---: | ---: |
| AMD64 Robot | 0.1013 s | 1.36% | 28,614,656 B |
| AMD64 Station profile | 0.1013 s | 1.36% | 28,798,976 B |
| ARM64 Robot | 0.1013 s | 1.46% | 27,607,040 B |
| ARM64 Station profile | 0.1013 s | 1.35% | 27,590,656 B |

原生矩阵还从完整离线候选启动进程，以约 2 s 的 Level 3 云端短试生成 JSONL、Markdown 和重新判定的导入摘要。SQLite 完整性和包来源证明为 PASS，物理总体为 NOT_RUN。未形成 300 s 的板卡基线，也未测量板卡功耗、媒体吞吐或长时写入。

[初轮原生矩阵及资源产物](https://github.com/darkblue/OpenFieldNet/actions/runs/48680592933)
