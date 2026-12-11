# Phase 7.1 验收记录

基线是 main 的 `d62a1b0`，交付候选为 `7d717d42ff72c8a80793a2a1b1dfab33cde45851cd3fcbdccea73aedcfa32e00`。本地及原生 AMD64、ARM64 跑过 75 项 Python 测试。Ruff 检查与格式校验、mypy 的 70 个 Python 源文件也通过，保留已有 Starlette 测试客户端弃用提示。项目人在草稿 PR 审查后可决定是否合并。

| 试验 | 实际执行和结论 |
| --- | --- |
| HW01、02、03 | 参考配置与环境预检通过云端流程，错误配置拒绝。原生 ARM64 使用 0.1.0 wheelhouse 离线安装，并导入 SQLite、Paho、Zenoh 和 pymavlink。AMD64 和 ARM64 均安装、执行和构建独立镜像。 |
| HW04、06 | Linux PTY/记录测试验证 O_RDONLY、分段数据、无数据与移除、GGA 校验、无定位、卫星、高程和原始记录。物理 USB 和静态接收待硬件测试。 |
| HW05、07 | 阻塞硬件、HTTPS 和媒体的同时仍产生本地记录。媒体不可用保持独立；FFprobe 在云端读取合成录制片 H.264、160×90、12 fps。V4L2 使用真实只读描述符和查询替身。 |
| HW08、09、10、11 | 真实 SQLite 写锁、重开、优先保留待确认记录、下调配额、容量阈值与本地／传输大小边界均回归。有效提交后恢复，磁盘不充足时记录拒绝原因。 |
| HW12、13 | 实际回环 MQTT 5 mTLS。停止 broker 后 8 条记录补传并全部确认，原始时间和内容保留。两次越权写入的 PUBACK 为 135。中心独立存储 MOCK/LINUX 和嵌套 REPLAY，实时投影保持独立。 |
| HW14、15、16 | 摘要损坏拒绝，离线升级与回滚，卸载保留数据。Level 0–4 工具生成 JSONL 和 Markdown 且云端短试保持 NOT_RUN。 |
| HW17 | 软件注入磁盘水位与写锁，对进程资源进行有界采样。真实 CPU 热或磁盘故障待板卡。 |
| HW18 | ArduCopter 与独立站的组网、观察恢复、浏览器审阅；PX4 SIH 与双源中心回归。 |

初轮原生矩阵发现测试对默认 umask 的依赖和 SHA-256 Git 仓库对象 ID 长度问题，两者均修复并在候选跑通。PostgreSQL 重启验证现使用当前转发端口和严格的管道错误检查。工作流保存数据库重启前后的结构化结果。

ARM64 产物大小为 26,821,303 B，GitHub 报告整个产物 SHA-256 为 `471885a852f9899959e72b97655345e2c774c47739d9cd8f2fa018da0653db06`。安装器在禁用包索引时按包清单校验每个 wheel。候选的签名状态为 UNSIGNED。

尚待实机执行 Raspberry Pi 3B／4B 上的安装、台架串口／GNSS／UVC、USB SSD、systemd／Docker 和媒体性能，以及 24 小时和 72 小时持续运行。Mission Planner Windows GUI 状态为 MANUAL_TEST_REQUIRED。完整 PostgreSQL 饱和曲线、持久化资源趋势及签名发布保留后续任务。

[PR #12](https://github.com/darkblue/OpenFieldNet/pull/12) · [ARM64 包](https://github.com/darkblue/OpenFieldNet/actions/runs/48675808859/artifacts/16468134245) · [原生 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48675808859) · [ArduCopter](https://github.com/darkblue/OpenFieldNet/actions/runs/48675699762) · [PX4](https://github.com/darkblue/OpenFieldNet/actions/runs/48675260004) · [云端数据](../benchmarks/phase-07-1/README.md) · [Phase 7.2](../deployment/phase-07-hardware-bench.md)
