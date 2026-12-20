# Phase 8.4 验收

基线和协议依据见[审计](phase-08-4-baseline.md)。[ADR](../adr/0027-passive-remote-id.md)记录只读 HCI 边界和最小原始证据定义。版本为 0.8.4，阶段为 8.4。

| 验收 | 实现及边界 |
| --- | --- |
| RID-002–004 | 被动 monitor，合成 Legacy 和完整 Extended 帧解析，字节分块、未知版本、无效位置、Message Pack 验证；硬件能力依据有效接收证据。Wi-Fi、扫描配置、分片重组不属已支持接口。 |
| RID-005–006 | 位置与自身设备投影独立，十分钟本地别名，捕获时报文秒数与接收 UTC 独立。中心默认只有状态，授权摘要基于短时窗口显示。 |
| RID-007 | 合成接近实验使用本地米制、固定速度和有界 30 秒窗口。缺失时间、高程基准或质量证据时输出 INSUFFICIENT_DATA。纯函数可在授权离线分析中使用。 |
| RID-008–009 | 继承原片段时间索引、分卷、回放、归档、保留与独立恢复。具备授权的完整归档仍仅含保留的航空器观测。 |
| RID-010–011 | 独立 CLI、设备检测、自检、配置、已批准用户级服务及维护保护。术语中“采集”指已有 Linux 控制器被动接收可见的台架信号。 |
| RID-012–013 | 精确提交的 CI 验证、原生制品和校验信息随 PR 发布。 |

树莓派 3B/4B Legacy、Extended、Coded PHY、无 SSH 自启、共存联网、持续运行和实际断电均为 NOT_RUN。没有板型推断。Wi-Fi Beacon/NAN 人工实验亦保持 NOT_RUN，当前 provider 为 UNSUPPORTED。

## 云端性能测量

Linux x86_64，Python 3.12，使用 `ofn-remoteid benchmark` 的合成 Location 输入。4096/4096 条索引通过，测试记录写入约 0.389 秒，原始证据 159,744 字节，恢复后目录文件总计 19,737,525 字节，进程峰值 RSS 27,648 KiB。最大应用原始同步延迟 85.70 ms（2 个批次样本），索引提交延迟 379.40 ms（1 个批次样本）。这是短时应用样本，文件总量含 SQLite 及恢复痕迹；比例不能外推到 SD 卡磨损或长测吞吐。[原始报告](../benchmarks/phase-08-4/remoteid-synthetic-batch.json)

[数据路径与证据格式](../architecture/remoteid-observation.md)。合成 HCI 检测验证 Linux monitor 地址、广告筛选和 OpenDroneID 边界。应用 SIGKILL 试验核对最近留存的单调时间与可重建索引；真实断电保持 NOT_RUN。
