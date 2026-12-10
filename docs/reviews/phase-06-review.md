# Phase 06 验收报告

## 运行结果

在云端 Linux 使用真实 Mosquitto 进行 MQTT 5 mTLS 试验。停止 broker 后采集的 8 条历史记录在恢复后均原样提交、确认，且未进入实时设备投影。两个越权主题写入均收到 PUBACK 135。动态站点使用独立 station 镜像复测 ArduCopter SITL 的注册、回传断开、本地读取和恢复。原生 AMD64 与 ARM64 runner 构建了边缘镜像，执行了离线 wheel、升级至候选版本、回退和保留数据的卸载检查。

| 试验 | 验收范围 |
| --- | --- |
| EDGE-01、02、03 | 两种云端原生架构的 wheel 与镜像。QEMU 未使用，物理 ARM 未接入。 |
| EDGE-04、05、06 | Mock 热插拔、网口状态变化及实际 Linux PTY，只读串口标志与增量 MAVLink 验证。 |
| EDGE-07、08、09 | 真实回环 MQTT 断开和重连、原始时间、SQLite 重启恢复、幂等确认。 |
| EDGE-10 | 实际 ArduCopter SITL 加入、退出及停机恢复。 |
| EDGE-11、12、13 | TOML 校验、磁盘保留水位、SIGKILL 后重开 WAL 并换会话。 |
| EDGE-14 | 媒体缺失不阻断边缘观测。FFprobe 实际读到 120×80 的 H.264 测试片和 15 fps。既有 WebRTC/RTSP/SRT 证据保留，当前云端没有 GStreamer 发现器。 |
| EDGE-15 | 诊断未授权拒绝，MQTT 活动主题与非本站主题被拒。 |
| EDGE-16 | 摘要错误拒绝，原生 runner 安装、候选升级、实际回滚以及卸载保留数据。systemd 已提供单元，实际系统服务运行留台架。 |
| EDGE-17 | PX4 和 ArduCopter 既有仿真回归；可选 Gazebo 继续在后续范围。 |
| EDGE-18 | 云端实测两个角色的 CPU、RSS、日志、SQLite 和镜像大小。板卡持续负载由参考实验检测。 |

Raspberry Pi OS Lite 64-bit 的 3B Lite、4B Standard/Extended 通过同一 ARM64 wheelhouse 和配置生成工具交付。两台参考板的真实数据、功耗、UVC 摄像头、SSD、系统权限、温度及 24／72 小时运行尚待台架执行。Zenoh 的实际证据为既有隔离传输与存在实验，Phase 06 通用历史同步使用 MQTT。Mission Planner 的 Windows 人工验收仍单列。

[独立矩阵](https://github.com/darkblue/OpenFieldNet/actions/runs/48578065324) · [独立站点 SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48578065359) · [PX4 回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48541274625) · [资源](../benchmarks/phase-06/README.md) · [参考板](../deployment/raspberry-pi.md)

最终参考包回归包含 67 项 Python 测试、15 种预设与角色配置本地校验。ARM64 离线包通过所有 wheel 的 SHA-256 校验，未借助网络索引完成安装。采样器短试跑在云端明确标记为非实机。

[最终云端矩阵](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815) · [ARM64 安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815/artifacts/16421665813) · [AMD64 安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48579308815/artifacts/16421402260)
