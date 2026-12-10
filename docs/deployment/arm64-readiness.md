# ARM64 就绪度

默认堆栈的 Python 运行时在 GitHub Actions 原生 ARM64 构建并导入 FastAPI、pymavlink 依赖路径和站点运行时。阶段 05 在原生 ARM64 执行器安装官方 abi3 manylinux aarch64 Zenoh wheel，实际运行回环 mTLS 原始帧、结构化消息、多站接收、查询和拒绝写测试。MediaMTX 与带 FFmpeg 的两款锁定镜像均发布了 arm64 清单，浏览器与播放性能验证在 AMD64 执行。

边缘实机的功耗、断电恢复、驱动支持、网络抖动、RTC 精度与物理资源上限仍需现场型硬件试验。建议下一阶段先打包只读遥测接收、证书注入与有限持久化确认，再测真实 ARM Linux 机器上的 VPN、只读输入与视频编码。同架构 CI 证据不代表嵌入式设备性能。

[Zenoh ARM64](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966379) · [核心 ARM64](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966419)
