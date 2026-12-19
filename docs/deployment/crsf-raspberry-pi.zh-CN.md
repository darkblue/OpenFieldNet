# Raspberry Pi CRSF 独立台架

使用 Raspberry Pi OS Lite 64-bit。下载同一原生 CI 运行的 ARM64 安装套件，按[统一安装指南](edge-install-quickstart.zh-CN.md)核对套件和索引摘要。首次安装选 2，维护窗口内升级选 3。停机并备份现有配置及整个 GNSS、CRSF 状态目录。预览版 0.8.0 的历史安装包不带 CRSF。

从已核验套件目录执行以下命令。安装仅写入用户配置、命令链接和服务定义。

```bash
export PATH="$HOME/.local/bin:$PATH"
ofn-edge --build-info
bash install.sh crsf install --approve ofn-crsf.service
ofn-crsf --build-info
ofn-crsf devices
ls -l /dev/serial/by-id /dev/serial/by-path
```

预期版本 0.8.1、阶段 8.1，功能清单包含 crsf_passive、crsf_raw、crsf_auto_record、crsf_recovery、crsf_selftest。查看 devices 内对应条目的 driver、vid、pid、serial 和 port。兼容性依接收机固件、Linux 驱动、电平与现场验证。USB CDC ACM、CH340/CH341、CP210x、FTDI 及板载 UART 均需核验实际枚举。使用板载 UART 前确认该口未用于 Linux 登录控制台。串口访问权限按实际设备组由管理员配置，现有 GNSS 使用另一物理串口。

台架断开飞控与执行机构。依硬件厂家的电平和供电说明，将接收机的串口输出接主机 RX 并共地，主机 TX 不连接。优先绑定 by-id 或 by-path，并核对设备特征。确认接收机配置速率，在 `~/.config/openfieldnet/crsf.toml` 设置 receiver.device 和 receiver.baudrate。模板示例为 420000，也支持明确配置 416666、400000 或 115200。UNSUPPORTED_BAUDRATE 表示驱动无法设置或读回目标主机速率。主机读回相符仍需要真实接收机闭环验证。

```bash
ofn-crsf validate
ofn-crsf probe
ofn-crsf record --seconds 30
ofn-crsf status --json
ofn-crsf sessions
ofn-crsf check-store
```

probe 与 record 分开执行，等待串口所有者退出后再打开。CONNECTED 需要近期有效观测。NO_VALID_FRAMES、STALE、WAITING_DEVICE、DEVICE_BUSY 等状态用来诊断本机串口和采集。连通状态不能用作无线链路安全判定。射频芯片型号不改变 CRSF 串口格式，SX1280、LR1121 和 LR2021 的实机兼容性按报告确认。

执行[分级自检](crsf-selftest.zh-CN.md)，按[开机记录](crsf-auto-recording.zh-CN.md)维护服务，按[恢复与导出](crsf-recovery.zh-CN.md)处理离线数据。
