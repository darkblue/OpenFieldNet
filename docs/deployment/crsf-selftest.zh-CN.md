# CRSF 分级自检

```bash
ofn-crsf self-test --level 1
ofn-crsf self-test --level 2 --seconds 5
ofn-crsf self-test --level 4 --seconds 3
ofn-crsf benchmark --parallel-gnss --seconds 10
```

Level 1 独立解析，Level 2 隔离 PTY，Level 4 SIGKILL 恢复。软件结果不代替下列实体科目。

```bash
ofn-crsf self-test --level 0 --profile pi4
ofn-crsf self-test --level 3 --profile pi4 --approve crsf-rx
ofn-crsf self-test --level 5 --profile pi4 --approve crsf-rx --confirm-long
```

用实际 receiver.id 替换 crsf-rx。Pi 3B 选择 pi3，Level 5 为 24 小时，Pi 4B 为 72 小时。Level 0 检查设备、驱动和权限，Level 3 默认为 300 秒。这两级及 Level 5 需独占端口。保存 ~/ofn-results 下的同一报告目录，执行 sha256sum -c SHA256SUMS 后提交 report.json、summary.md、junit.xml 和 SHA256SUMS。确认版本、计数、存储、时延采样和异常。报告默认不包含位置、串口序列号或遥控样本。缺少实体设备或授权时结果为 NOT_RUN 或 NOT_AVAILABLE。附现场枚举、无登录重启及拔插证据时先脱敏。
