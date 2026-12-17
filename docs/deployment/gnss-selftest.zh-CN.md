# GNSS 测试与报告

使用独立台架。以下示例为 Pi 4B，3B 改用 pi3。Level 1 检查校验与分块，2 用隔离 PTY，4 强制结束自建测试子进程并两次恢复。Level 3 和 5 直接采集，先在维护窗口停止后台采集及其他读者。不得中断已有测试。

```bash
ofn-gnss self-test --profile pi4 --level 1
ofn-gnss self-test --profile pi4
ofn-gnss benchmark --seconds 30
ofn-gnss self-test --profile pi4 --level 4
ofn-gnss self-test --profile pi4 --level 3
ofn-gnss self-test --profile pi4 --level 5 --confirm-long
```

Level 3 运行 300 秒。Level 5 为 3B 24 小时、4B 72 小时，不替代开机自启验证。长测需保持供电与前台进程，可使用已有 tmux 会话。首轮要检查驱动、权限、波特率、剩余空间和写入速率。无参考板为 NOT_RUN。未定位时 position 单独标记 NOT_AVAILABLE。报告在 ~/ofn-results 下，默认不含原始轨迹。先解压并在报告目录执行 sha256sum -c SHA256SUMS。CPU 百分比为进程 CPU 秒除以单调时钟秒乘百。模拟 115200 8N1 每秒目标 11520 字节，PTY 无硬件传输抖动。内存用进程峰值 RSS。电源测试见[恢复手册](gnss-recovery.zh-CN.md)。

软件报告的 result 判定字节、帧及数据库一致性，另看 deadline_1s 判定读取至同步及提交是否超过一秒。板卡 Level 3/5 还要求头尾和中间有效帧间隙均不超过十秒，且资源、持久化和时间指标满足要求。长时间无有效报文不能通过。默认包只有脱敏统计、运行结果和持久化摘要。原始字节必须单独按[移交步骤](gnss-recovery.zh-CN.md)显式导出，不能将脱敏报告视为含原始证据。

在 Ground Test Monitor → Edge Device Management 载入对应节点的 inventory 快照，再用“载入维护 JSON”选择已校验报告目录内的 report.json。仅在设备 ID 和安装清单摘要相同、报告启动与安装身份一致时展示 Level 3/5 本地结论。不同构建、裸 wheel、无身份旧报告和软件自检不能证明实机通过。原件仅本机保存，界面不做独立实机认证。
