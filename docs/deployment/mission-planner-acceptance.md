# Mission Planner 人工兼容性验收

状态 · 有自动化 MAVProxy 参考结果。Mission Planner Windows 图形客户端待验收。

1. 准备隔离的 Windows 测试机，记录 Mission Planner 版本、Windows 版本、后端版本和试验 ID。使用没有真实设备、外部网络转发、遥测对地端口映射和串口透传的环境。
2. 获取同一次仿真实验产生的 MAVProxy `.tlog`，记录 SHA-256。在 Mission Planner 的 Flight Data / Telemetry Logs 中加载该文件，查看可用的设备识别、姿态、位置与历史播放。逐项记录显示与缺失情况。分别对 PX4 和 ArduCopter 检查。
3. 仅在 Windows GCS 可访问同一个隔离软件回环网络时检查实时 UDP。PX4 网关默认发往该命名空间的 `127.0.0.1:14651`，ArduCopter 发往 `127.0.0.1:14652`。Mission Planner 选择 UDP 监听相应端口。现有 Linux Compose 不向 Windows 主机映射这些端口。没有同机回环路径时，将实时连接留为未验证。
4. 与 OpenFieldNet Inspector 同时观察，留存两侧的查看时间、来源、发现时间、可显示字段、回放及任何连接错误。保留日志和版本证据。
5. 记录双向握手或参数请求造成的阻塞。当前 GCS 网关没有入站命令转发，也不应通过修改防火墙或开放宿主端口来达到验收。

| 后端 | QGroundControl 5.1.5 | Mission Planner | MAVProxy 1.8.75 |
| --- | --- | --- | --- |
| PX4 SIH 1.16.0 | 实际发现设备 | Windows 未验收 | 同次捕获原始报文 |
| ArduCopter 4.6.3 | 实际发现设备 | Windows 未验收 | 同次捕获原始报文 |

QGroundControl 发现由该客户端的运行日志确认。姿态和位置的 MQTT 接收由中心记录。完整图形页目视检查、Windows Mission Planner、参数、任务和图形客户端播放功能另行验收。

[PX4 实验](https://github.com/darkblue/OpenFieldNet/actions/runs/48519459698) · [ArduCopter 实验](https://github.com/darkblue/OpenFieldNet/actions/runs/48519459824)

## Windows 记录模板

执行前将状态设为 `MANUAL_TEST_REQUIRED`。同一次验收分别记录 Windows 版本、Mission Planner 安装版本、SITL 后端和版本、网关传输方式、试验编号、开始与结束 UTC、TLog 摘要和脱敏后的证据位置。

| 客户端 | 后端 | 设备发现 | 状态、姿态与位置 | TLog 记录／回放 | 版本及限制 |
| --- | --- | --- | --- | --- | --- |
| Mission Planner GUI | PX4 SIH | MANUAL_TEST_REQUIRED | MANUAL_TEST_REQUIRED | MANUAL_TEST_REQUIRED | 填写实际版本与证据 |
| Mission Planner GUI | ArduCopter | MANUAL_TEST_REQUIRED | MANUAL_TEST_REQUIRED | MANUAL_TEST_REQUIRED | 填写实际版本与证据 |
| MAVProxy 命令行 | 各自记录 | 独立参考 | 独立参考 | 同次捕获 | 保留命令与工具版本 |
| QGroundControl | 各自记录 | 独立参考 | 逐项看实际证据 | 单列 | 保留日志与工具版本 |

## Phase 7.3 离线交叉复核

在隔离 Windows 测试机用指定 Mission Planner 版本打开同一次 ArduCopter SITL 作业产生的 flight.bin 和 MAVProxy 原始 TLog。记录文件 SHA-256、程序版本、可见主题、相应时间和轨迹。再把同一文件导入 Log Review，并在 Flight Review 选择对应日志。若需要比较两份文件，在有明确共同事件后再设置锚点并保存不确定度。仓库内的 px4-reclocked.tlog 使用人工接收时标，适合检查能否读取报文，无法作为双端时钟对齐依据。Windows 实际结果沿用 MANUAL_TEST_REQUIRED，直到收到 GUI 观察记录。
