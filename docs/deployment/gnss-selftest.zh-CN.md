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
