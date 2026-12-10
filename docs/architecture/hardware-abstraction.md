# 只读硬件抽象层

HardwareProvider 定义启动、采样和关闭，返回逐能力状态、原始值及来源。Linux 使用标准 sysfs、procfs、设备枚举与查询套接字。Mock 可通过 JSON 测试设备热插拔、接口变化、CPU 资源压力和传感器数据。模拟结果标记为 MOCK，Linux 进程资源另标 LINUX_PROCESS。

| 能力 | 当前路径 |
| --- | --- |
| 串口和 USB | 枚举 USB VID/PID 和 tty。显式选择 Linux tty 才启用 O_RDONLY、非阻塞字节读取。串口参数由台架外部配置。PTY 自动化验证只读。 |
| 网络 | 读取载波、接口类型推断、IPv4/IPv6 和计数器。HTTPS 仅访问配置健康 URL，MQTT 报告实际客户端连接。类型分类来自 Linux 诊断启发式。 |
| GNSS | 读取带时区原始归档 JSON，保留 fix、卫星、精度、位置、高程基准、有效性和原始观测。可选完整性扩展复用原有被动检测，回放时钟不视为实时。 |
| Camera 与 Media | Linux 枚举 video 设备。Mock 拥有合成元数据。录制文件与显式 RTSP URL 可用 FFprobe 或 GStreamer 发现。摄像、编码与播放走独立媒体。 |
| Storage、Thermal、Power、SystemResource | 磁盘容量、进程 CPU/RSS、系统运行时长、内存、sysfs 温度与电源。无法读取时显式给出未知或 NOT_AVAILABLE。 |

Linux Provider 不执行串口参数设置、USB 权限变更、相机编码、网络配置或设备控制。需要访问设备时由台架管理员分配最小读取权限。无可靠媒体捕获时钟时，捕获时间保持未知。
