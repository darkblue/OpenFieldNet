# Linux AMD64 与 ARM64 验收

Phase 06 使用 GitHub 原生 x86_64 与 aarch64 runner 构建 OCI 镜像并运行 wheel。机器人容器在禁网模式执行模拟采样，站点镜像加载共享核心、pymavlink 与 SQLite。既有 Phase 05/5.2 测试已在原生 ARM64 运行 Zenoh mTLS。通用 wheel 的最小采集核心没有必装第三方依赖。

Paho 以 Python 形式提供，SQLite 来自 Python 标准库，pymavlink 及其 ARM64 wheel 安装见矩阵。当前使用 sysfs 与文件描述符。pyserial、psutil、pyudev 尚为可选适配方向。默认镜像不安装视频工具。CI 未使用 QEMU 交叉仿真，也未连接物理 ARM 设备。板卡驱动、功耗、断电及硬件编解码继续台架验证。

[边缘矩阵](https://github.com/darkblue/OpenFieldNet/actions/runs/48541274953) · [先前 ARM64 验收](arm64-readiness.md)

Raspberry Pi 3B 和 4B 使用同一套原生 ARM64 wheelhouse。Lite、Standard 和 Extended 由配置选择，角色与板型独立。整机连续运行与内存目标单独采集实机结果。[参考设备](raspberry-pi.md)
