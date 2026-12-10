# Phase 06 实测资源记录

## 云端试验

以下值来自 Linux 型 AMD64 Cloud 执行器上的一次 30 样本试验。每 0.1 秒采样，机器人与固定站使用独立 wheel 的 MOCK 配置。未配置 MQTT 或媒体，数据库与日志放在 tmpfs。来源标记表示模拟观测；实际 CPU、内存和启动时间由云端运行进程产生。

| 指标 | Robot | Fixed Station |
| --- | ---: | ---: |
| 首次观测到 SQLite 文件 | 0.1184 s | 0.1016 s |
| CPU 平均，占一个逻辑核 | 1.82% | 2.37% |
| CPU 单采样峰值 | 74.07% | 79.09% |
| 平均 RSS | 25,373,713 B | 25,419,037 B |
| 峰值 RSS | 25,747,456 B | 25,616,384 B |
| SQLite 关闭后大小 | 49,152 B | 49,152 B |
| 最终日志大小 | 67 B | 71 B |

进程的最后一次采样 write_bytes 为 0；实验使用 tmpfs，无法代表真实存储写入。两个角色各写入 33 条运行期记录。峰值 CPU 包括启动且受 50 ms 采样窗和时钟粒度影响。网络流量在该试验未测；另有独立真实 MQTT 回传验收。

同一提交的原生 runner 上，镜像 inspect 大小如下。它们是 Docker 的本地镜像字节数。

| 架构 | Robot OCI | Station OCI |
| --- | ---: | ---: |
| AMD64 | 123,748,224 B | 193,814,673 B |
| ARM64 | 149,478,228 B | 219,524,216 B |

最新矩阵产物包含安装包、两类 profile 的资源 JSON、镜像清单和 MQTT 实验记录。[原生资源 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48578065324)

## 硬件报告

Raspberry Pi 3B 的 24 小时运行与 150 MB／350 MB 指标、Raspberry Pi 4B 的 72 小时分服务运行尚未在实际板卡执行。默认不填性能数值。台架使用 scripts/edge_pi_bench.py 获取 RSS、CPU、cgroup 内存、I/O、温度与存储时间序列。[参考机与采样](../../deployment/raspberry-pi.md)
